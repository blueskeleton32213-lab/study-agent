"""iClass 공지에서 시험 날짜·범위·유형을 뽑아 캘린더(계획표)와 시험 스타일에 반영한다.

흐름 (캘린더를 열 때 앱이 check()를 부른다. 몇 시간에 한 번만 실제로 확인):
  1. `iclass.py notices`로 과목별 공지사항 게시판의 새 글만 data/notices/<과목>.json에 받는다
  2. 아직 안 본 글 중 시험 관련 글만 AI(가벼운 모델, 과목당 한 번)로 시험 정보를 뽑아 글마다 exams로 저장한다
     (시험 단어가 없는 글은 AI 없이 exams=[]. AI가 실패한 글은 다음 확인 때 다시)
  3. 과목마다 시험별(같은 시험은 나중 공지가 이긴다) 앞으로 볼 시험 정보를
     - data/styles/<과목>.notice.txt  → 시험 스타일 퀴즈·기출 유형 분석이 '공지에서 나온 시험 정보'로 읽는다
     - data/notices/<과목>.md         → 튜터가 Grep으로 찾는 공지 원문 (시험 범위·일정 질문의 출처)
  4. 계획표가 있으면 그 계획의 시험(날짜가 가장 가까운 중간·기말)이 공지와 다르면 시험 날짜를 바꾸고 다시 나눈 뒤 알린다
  5. 강의계획서+공지로 파일별 주차·시험 범위·자료 비중을 맞추고(scope), 계획이 없는 과목은 그 날짜·범위로 계획을 자동으로 만든다
     (auto_plan, 같은 시험은 한 번만 — 지우면 다시 안 만듦). iClass 자료 받기가 끝난 뒤에도 앱이 한 번 부른다

    python tools/notices.py check [--force]   # 위 1~4 (보통은 앱이 부름)
    python tools/notices.py show <과목>        # 과목의 시험 정보 (공지에서 뽑은 것)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import engines  # noqa: E402
import plan  # noqa: E402
from srv_core import NO_WINDOW, PYTHON  # noqa: E402  앱과 같은 파이썬 (pythonw면 python으로)

NOTICES = ROOT / "data" / "notices"
MATERIALS = ROOT / "materials"
STYLES = ROOT / "data" / "styles"
CHECKED = ROOT / "local" / "notices_checked.json"  # 마지막으로 확인한 시각 (컴퓨터마다 따로)
EVERY = 3 * 3600  # 캘린더를 열어도 이 간격 안이면 다시 확인하지 않는다
NEED_LOGIN = 3
EXAM_RE = re.compile(r"시험|고사|중간|기말|퀴즈|quiz|exam|midterm|final|평가|범위", re.I)
KINDS = ("중간", "기말", "퀴즈", "기타")
KIND_NAME = {"중간": "중간고사", "기말": "기말고사", "퀴즈": "퀴즈", "기타": "시험"}
MOVE_LIMIT = 21  # 계획의 시험 날짜와 이보다 멀리 떨어진 공지 시험은 다른 시험으로 보고 날짜를 옮기지 않는다

EXAM_FIELDS = ("kind", "name", "date", "time", "place", "range", "format", "notes")
SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"},
    "exams": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "name": {"type": "string"}, "date": {"type": "string"}, "time": {"type": "string"}, "place": {"type": "string"},
        "range": {"type": "string"}, "format": {"type": "string"}, "notes": {"type": "string"}},
        "required": list(EXAM_FIELDS)}}},
    "required": ["id", "exams"]}}}, "required": ["items"]}

PROMPT = """아래는 대학 강의 「{subject}」의 iClass 공지사항이다. 글마다 **이 글이 알리는 시험**의 정보를 뽑는다.

규칙:
- 시험 = 중간고사·기말고사·퀴즈(쪽지시험 포함)·그 밖의 평가 시험. 과제·발표·세미나·휴강은 시험이 아니다.
- 점수·성적 공개, 시험지 확인, 이의신청처럼 이미 본 시험의 뒷정리 글은 exams를 빈 배열로.
- 한 글에 시험이 여럿이면(군 이러닝/일반 학생 일정이 따로 있는 것 포함) 일반 재학생 대면 시험만, 시험마다 하나씩.
- kind: 중간 / 기말 / 퀴즈 / 기타. name: 공지에 쓰인 이름 그대로 짧게 (예: "기말고사", "2회차 퀴즈").
- date: YYYY-MM-DD. 연도가 없으면 작성일 기준으로 가장 가까운 앞날로 정한다. 날짜가 바뀌었다는 글이면 바뀐 날짜.
  기간이면 첫날. 공지에 날짜가 없으면 "" (추측하지 않는다). 주차만 있으면 ""로 두고 notes에 "15주차 목요일"처럼.
- time·place: 공지 그대로 (없으면 ""). range: 시험 범위 (예: "9~14주차 수업"). format: 문제 유형·형식
  (예: "OX퀴즈, 주관식 및 서술형", "객관식 20문항, 온라인"). notes: 오픈북 여부·준비물·계산기 같은 그 밖의 시험 조건 한 줄.
- 공지에 없는 내용은 ""로 둔다. 모든 글의 id를 빠짐없이 돌려준다.

{items}"""


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def store_path(subject: str) -> Path:
    if not subject or "/" in subject or "\\" in subject or subject.startswith("."):
        raise ValueError("잘못된 과목이에요")
    return NOTICES / f"{subject}.json"


def save_store(store: dict) -> None:
    p = store_path(store["subject"])
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def fetch() -> dict:
    """iclass.py notices를 따로 실행 (앱 서버 안에서 requests·로그인 쿠키를 직접 다루지 않게, 자료 받기와 같은 방식)"""
    r = subprocess.run([PYTHON, str(ROOT / "tools" / "iclass.py"), "notices"], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=300,
                       creationflags=NO_WINDOW)
    if r.returncode == NEED_LOGIN:
        return {"login": True}
    if r.returncode != 0:
        return {"error": (r.stderr or r.stdout).strip()[-300:] or "공지를 받지 못했어요"}
    last = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(last)
    except json.JSONDecodeError:
        return {}


def extract(subject: str, items: list[dict]) -> dict[str, list]:
    """시험 관련 글들의 시험 정보 {글 id: [시험]} — 과목당 AI 한 번 (가벼운 모델)"""
    body = "\n\n".join(f"### id={it['id']} / 작성일 {it.get('date', '')} / 제목: {it.get('title', '')}\n{it.get('body', '')[:2500]}"
                       for it in items)
    data = engines.run_once("digest", PROMPT.format(subject=subject, items=body), schema=SCHEMA, timeout=300)
    out = {}
    for row in (data.get("structured_output") or {}).get("items") or []:
        exams = [{k: str(e.get(k) or "").strip() for k in EXAM_FIELDS} for e in row.get("exams") or []]
        for e in exams:
            if e["kind"] not in KINDS:
                e["kind"] = "기타"
            try:
                dt.date.fromisoformat(e["date"])
            except ValueError:
                e["date"] = ""
        out[str(row.get("id"))] = exams
    if not out:
        raise ValueError(str(data.get("result") or "시험 정보를 뽑지 못했어요")[-300:])
    return out


def analyze(store: dict) -> bool:
    """아직 안 본 글에 exams를 채운다. 바뀌었으면 True"""
    todo = [it for it in store.get("items", []) if "exams" not in it]
    if not todo:
        return False
    exam_like = [it for it in todo if EXAM_RE.search(f"{it.get('title', '')} {it.get('body', '')}")]
    for it in todo:
        if it not in exam_like:
            it["exams"] = []
    if exam_like:
        try:
            got = extract(store["subject"], exam_like)
        except (RuntimeError, TimeoutError, OSError, ValueError) as exc:
            print(f"[{store['subject']}] 시험 정보 뽑기 실패 (다음에 다시): {exc}", file=sys.stderr)
            return len(exam_like) < len(todo)
        for it in exam_like:
            it["exams"] = got.get(it["id"], [])
    return True


def exams_of(store: dict) -> list[dict]:
    """시험별 최신 정보. 같은 시험(종류·이름)을 여러 공지가 말하면 나중 공지가 이기고, 빈 칸만 예전 공지로 채운다."""
    merged: dict[tuple, dict] = {}
    for it in sorted(store.get("items", []), key=lambda x: (x.get("date", ""), int(x["id"]))):  # 오래된 글부터
        for e in it.get("exams") or []:
            key = (e["kind"], re.sub(r"\s+", "", e["name"]) if e["kind"] in ("퀴즈", "기타") else "")
            old = merged.get(key, {})
            merged[key] = {**old, **{k: v for k, v in e.items() if v}, "kind": e["kind"],
                           "from": it.get("title", ""), "posted": it.get("date", "")}
    return sorted(merged.values(), key=lambda e: e.get("date") or "9999")


def upcoming(exams: list[dict]) -> list[dict]:
    """앞으로 볼 시험 (날짜를 모르면 최근 두 달 안의 공지만)"""
    now = plan.today()
    soon = (now - dt.timedelta(days=60)).isoformat()
    return [e for e in exams if (e.get("date") or "") >= now.isoformat() or (not e.get("date") and e["posted"] >= soon)]


def md_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})"


def exam_line(e: dict) -> str:
    when = " ".join(x for x in (md_date(e["date"]) if e.get("date") else "", e.get("time", ""), e.get("place", "")) if x)
    parts = [f"- {e.get('name') or KIND_NAME[e['kind']]}" + (f": {when}" if when else "")]
    parts += [f"범위: {e['range']}" if e.get("range") else "", f"유형: {e['format']}" if e.get("format") else "",
              e.get("notes", "")]
    return " / ".join(p for p in parts if p) + f" (iClass 공지 「{e['from']}」 {e['posted']})"


def write_files(store: dict, exams: list[dict]) -> bool:
    """시험 스타일용 시험 정보와 튜터용 공지 원문. 시험 정보가 바뀌었으면 True"""
    subject = store["subject"]
    md = [f"# {subject} iClass 공지사항 (최신 글 먼저, 받은 때: {time.strftime('%Y-%m-%d %H:%M')})\n"]
    for it in store.get("items", []):
        md.append(f"## [{it.get('date', '')}] {it.get('title', '')}\n{it.get('body', '')}\n")
    store_path(subject).with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    p = STYLES / f"{subject}.notice.txt"
    text = "\n".join(exam_line(e) for e in upcoming(exams))
    old = p.read_text(encoding="utf-8").strip() if p.exists() else ""
    if text == old:
        return False
    if text:
        STYLES.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    elif p.exists():
        p.unlink()
    return True


def target(pl: dict, exams: list[dict]) -> dict | None:
    """계획의 시험에 해당하는 공지 시험: 날짜가 있는 앞으로의 중간·기말 중 계획 날짜와 가장 가까운 것 (MOVE_LIMIT일 안)"""
    cur = dt.date.fromisoformat(pl["exam"])
    cands = [e for e in exams if e["kind"] in ("중간", "기말") and e.get("date") and e["date"] > plan.today().isoformat()]
    best = min(cands, key=lambda e: abs((dt.date.fromisoformat(e["date"]) - cur).days), default=None)
    return best if best and abs((dt.date.fromisoformat(best["date"]) - cur).days) <= MOVE_LIMIT else None


def apply_plan(subject: str, exams: list[dict], info_changed: bool) -> str:
    """계획표에 반영하고 알릴 말을 돌려준다 (없으면 "")"""
    pl = plan.load(subject)
    if not pl or pl["exam"] < plan.today().isoformat():
        return ""
    msg = ""
    e = target(pl, exams)
    if e and e["date"] != pl["exam"]:
        before = pl["exam"]
        plan.move_exam(pl, e["date"])
        msg = f"iClass 공지 「{e['from']}」에 따라 시험 날짜를 {md_date(before)} → {md_date(e['date'])}로 바꾸고 다시 나눴어요"
    elif info_changed and upcoming(exams):
        msg = "iClass 공지에서 시험 정보(범위·유형)를 가져왔어요. 시험 스타일 퀴즈가 이걸 따라요"
    if msg:
        plan.set_notice(pl, msg)
        plan.save(pl)
    return msg


# ───────────────────────── 시험 범위·자료 비중 (강의계획서 + 공지 → 계획표 가중치) ─────────────────────────
SYLLABUS = ROOT / "data" / "syllabus"
SCOPES = NOTICES / "scope"  # <과목>.json {sig, exam, date, range, files: {파일: {week, inRange, factor, why}}}
FACTOR_MIN, FACTOR_MAX = 0.7, 1.5
WEEK_IN_NAME = re.compile(r"(\d+)\s*주차|week\s*_?(\d+)", re.I)
SCOPE_SCHEMA = {"type": "object", "properties": {
    "exam": {"type": "string"}, "date": {"type": "string"}, "range": {"type": "string"},
    "files": {"type": "array", "items": {"type": "object", "properties": {
        "file": {"type": "string"}, "week": {"type": "integer"}, "inRange": {"type": "boolean"},
        "factor": {"type": "number"}, "why": {"type": "string"}},
        "required": ["file", "week", "inRange", "factor", "why"]}}},
    "required": ["exam", "date", "range", "files"]}

SCOPE_PROMPT = """대학 강의 「{subject}」의 다음 중간·기말 시험 공부 계획을 짜려고 한다. 아래 강의계획서와 iClass 공지에서 나온 시험 정보로,
강의자료 파일마다 ① 몇 주차 자료인지 ② 이번 시험 범위에 드는지 ③ 시험 비중을 더 주거나 덜 줄지를 정한다.

규칙:
- 이번 시험 = 공지의 시험 중 오늘({today}) 이후 가장 가까운 중간고사·기말고사 (퀴즈 말고). exam에 그 이름, date에 YYYY-MM-DD(모르면 ""),
  range에 공지·계획서에 적힌 범위 그대로(없으면 "").
- week: 파일 이름에 "N주차"·"Week N"이 있으면 **그 번호가 주차**다 (계획서 주제 순서와 달라도 이걸 따른다 — 교수님이 붙인 이름).
  없으면 파일 이름·주제를 강의계획서 주차별 계획의 주제와 맞춰 고른다 (강의 번호와 주차는 다를 수 있다. 한 주에 강의 2개도 있다). 모르면 0.
  inRange는 이 week로 판단한다.
- inRange: 범위가 주차나 주제로 적혀 있으면 그 안의 자료만 true. 범위를 모르거나 "전 범위"면 모두 true.
  번호 없는 보충 자료(교재 장 등)는 범위 안 주제를 다루면 true.
- factor: 기본 1. 공지·계획서가 **그 자료(또는 자료 종류)의 시험 비중을 직접 말한 경우에만** 바꾼다 (최소 {fmin}, 최대 {fmax}).
  예: "튜토리얼에서 50%" → 튜토리얼 파일 1.3, "퀴즈 기출에서 30%"처럼 강의자료가 아닌 출처는 factor로 바꾸지 않는다.
  추측으로 바꾸지 않는다. 바꿨으면 why에 근거를 짧게 (예: "공지: 튜토리얼 50%"). 안 바꿨으면 why는 "".
- 모든 파일을 빠짐없이, 파일 이름은 아래 목록 그대로.

## 공지에서 나온 시험 정보
{notice}

## 강의계획서
{syllabus}

## 강의자료 파일
{files}"""


def scope(subject: str, notice: str) -> bool:
    """강의계획서·공지 시험 정보·강의자료 목록이 바뀌었을 때만 AI로 다시 맞춘다. 새로 맞췄으면 True"""
    import hashlib
    syl_p = SYLLABUS / f"{subject}.md"
    syllabus = syl_p.read_text(encoding="utf-8") if syl_p.exists() else ""
    files = [f["file"] for f in plan.toc_files(subject)]
    if not files or not (syllabus or notice):
        return False
    sig = hashlib.sha1("\n".join([syllabus.split("\n", 1)[-1], notice, *files]).encode("utf-8")).hexdigest()[:16]
    path = SCOPES / f"{subject}.json"
    if read_json(path, {}).get("sig") == sig:
        return False
    fail = path.with_suffix(".fail.json")  # 같은 입력으로 실패했으면 하루는 다시 안 해 본다 (확인마다 최대 5분씩 붙잡지 않게)
    last = read_json(fail, {})
    if last.get("sig") == sig and time.time() - last.get("at", 0) < 86400:
        return False
    prompt = SCOPE_PROMPT.format(subject=subject, today=plan.today().isoformat(), fmin=FACTOR_MIN, fmax=FACTOR_MAX,
                                 notice=notice or "없음", syllabus=syllabus[:8000] or "없음", files="\n".join(f"- {f}" for f in files))
    try:
        got, data = scope_files(prompt, files)
    except (RuntimeError, TimeoutError, OSError, ValueError, TypeError):
        SCOPES.mkdir(parents=True, exist_ok=True)
        fail.write_text(json.dumps({"sig": sig, "at": time.time()}), encoding="utf-8")
        raise
    fail.unlink(missing_ok=True)
    SCOPES.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sig": sig, "exam": str(data.get("exam") or ""), "date": str(data.get("date") or ""),
                                "range": str(data.get("range") or ""), "files": got}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return True


def scope_files(prompt: str, files: list[str]) -> tuple[dict, dict]:
    """AI 한 번 → ({파일: {week, inRange, factor, why}}, 원래 결과)"""
    data = (engines.run_once("digest", prompt, schema=SCOPE_SCHEMA, timeout=300).get("structured_output") or {})
    got = {}
    for row in data.get("files") or []:
        name = plan.nfc(str(row.get("file") or ""))
        if name in files:
            factor = min(max(float(row.get("factor") or 1), FACTOR_MIN), FACTOR_MAX)
            named = WEEK_IN_NAME.search(name)  # 파일 이름의 주차가 있으면 그게 맞다 (모델이 주제 순서로 바꿔 붙이는 것 막기)
            week = int(next(g for g in named.groups() if g)) if named else int(row.get("week") or 0)
            got[name] = {"week": week, "inRange": bool(row.get("inRange", True)),
                         "factor": round(factor, 2), "why": str(row.get("why") or "").strip() if factor != 1 else ""}
    if not got:
        raise ValueError("시험 범위를 맞추지 못했어요")
    return got, data


def scope_notice(subject: str) -> str:
    """범위를 새로 맞췄을 때 계획이 있으면 알릴 말 (계획은 '다시 짜기' 때 반영 — 이미 짠 칸을 몰래 바꾸지 않는다)"""
    pl = plan.load(subject)
    sc = read_json(SCOPES / f"{subject}.json", {})
    if not pl or pl["exam"] < plan.today().isoformat() or not sc.get("files"):
        return ""
    out = [f for f in pl["files"] if not sc["files"].get(f, {}).get("inRange", True)]
    if not out and all(v.get("factor", 1) == 1 for v in sc["files"].values()):
        return ""  # 범위 밖 자료도, 비중을 바꾼 자료도 없으면 알릴 게 없다
    msg = f"강의계획서·공지로 시험 범위({sc.get('range') or '전체'})와 자료 비중을 맞췄어요"
    msg += f". 계획에 범위 밖 자료 {len(out)}개가 있어요 — '다시 짜기'로 반영하세요" if out else ". '다시 짜기'를 하면 시간 배분에 반영돼요"
    plan.set_notice(pl, msg)
    plan.save(pl)
    return msg


AUTOPLAN = SCOPES / "_autoplan.json"  # {과목: 자동으로 계획을 만들어 준 시험 날짜} — 같은 시험은 한 번만 (지웠으면 다시 안 만듦)


def auto_plan(subject: str) -> str:
    """처음 쓰는 사람이 과목마다 계획을 짜지 않아도 되게: 계획이 없거나(지난 시험 계획뿐이거나) 하면
    공지에서 나온 다음 중간·기말 날짜와 강의계획서·공지로 맞춘 범위 안 자료로 계획을 만든다. 만들었으면 알릴 말"""
    sc = plan.scope_of(subject)
    date, now = sc.get("date") or "", plan.today().isoformat()
    if not date or date <= now:
        return ""
    pl = plan.load(subject)
    if pl and pl["exam"] >= now:  # 이번 시험 계획이 이미 있으면 (직접 짠 것 포함) 건드리지 않는다
        return ""
    made = read_json(AUTOPLAN, {})
    if made.get(subject) == date:
        return ""
    files = [c["file"] for c in plan.candidates(subject) if c["inRange"]]
    if not files:
        return ""
    try:
        plan.make(subject, date, files, None, [])
    except (ValueError, OSError, KeyError) as exc:  # 공부할 날이 없는 경우 등 — 한 과목 실패로 다른 과목을 멈추지 않게
        print(f"[{subject}] 계획 자동으로 만들기 실패: {exc}", file=sys.stderr)
        return ""
    made[subject] = date
    SCOPES.mkdir(parents=True, exist_ok=True)
    AUTOPLAN.write_text(json.dumps(made, ensure_ascii=False, indent=1), encoding="utf-8")
    msg = (f"iClass 공지·강의계획서로 {sc.get('exam') or '시험'}({md_date(date)}) 계획을 자동으로 만들었어요"
           f" — 범위 {sc.get('range') or '전체'}, 자료 {len(files)}개. 다르면 '다시 짜기'로 고쳐 주세요")
    pl = plan.load(subject)
    plan.set_notice(pl, msg)
    plan.save(pl)
    return msg


_lock = threading.Lock()


def check(force: bool = False) -> dict:
    """캘린더를 열 때 부른다. {changed: 계획이 바뀐 과목들, msgs, login?, skipped?}"""
    if not _lock.acquire(blocking=False):
        return {"skipped": "busy"}
    try:
        last = read_json(CHECKED, {}).get("at", 0)
        if not force and time.time() - last < EVERY:
            return {"skipped": "recent"}
        res = fetch()
        if res.get("login") or res.get("error"):  # 시각을 남기지 않아야 로그인하고 다시 열면 바로 확인한다
            return res
        CHECKED.parent.mkdir(parents=True, exist_ok=True)
        CHECKED.write_text(json.dumps({"at": time.time(), "result": res}, ensure_ascii=False), encoding="utf-8")
        changed, msgs = [], []
        for p in sorted(NOTICES.glob("*.json")) if NOTICES.exists() else []:
            store = read_json(p, None)
            if not isinstance(store, dict) or not store.get("subject") or not (MATERIALS / store["subject"]).is_dir():
                continue  # 앱에서 지운 과목(iClass에는 아직 있음)은 시험 정보를 다시 만들지 않는다
            if analyze(store):
                save_store(store)
            exams = exams_of(store)
            subj = store["subject"]
            msg = apply_plan(subj, exams, write_files(store, exams))
            try:
                if scope(subj, "\n".join(exam_line(e) for e in upcoming(exams))):
                    msg = " · ".join(m for m in (msg, scope_notice(subj)) if m)
            except (RuntimeError, TimeoutError, OSError, ValueError) as exc:
                print(f"[{subj}] 시험 범위 맞추기 실패 (다음에 다시): {exc}", file=sys.stderr)
            msg = " · ".join(m for m in (msg, auto_plan(subj)) if m)
            if msg:
                changed.append(subj)
                msgs.append(f"{subj}: {msg}")
        return {"changed": changed, "msgs": msgs}
    finally:
        _lock.release()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 2 and sys.argv[1] == "check":
        print(json.dumps(check("--force" in sys.argv), ensure_ascii=False, indent=1))
    elif len(sys.argv) >= 3 and sys.argv[1] == "show":
        store = read_json(store_path(sys.argv[2]), {})
        print("\n".join(exam_line(e) for e in exams_of(store)) or "공지에서 찾은 시험 정보가 없어요")
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
