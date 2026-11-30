"""인하대 iClass(learn.inha.ac.kr)에서 강의자료를 받아 materials/<과목>/에 넣는다. (브라우저 없이 requests로)

로그인 (비밀번호는 저장하지 않음, 쿠키만 local/iclass_state.json에 저장 — 컴퓨터마다 따로):
  python tools/iclass.py login      → 아이디·비밀번호를 물어봄 (비밀번호는 화면에 안 보임)
                                       앱에서 부를 때는 표준입력으로 "아이디\\n비밀번호\\n"을 넘긴다
  python tools/iclass.py courses    → 이번 학기 수강 과목 목록
  python tools/iclass.py sync [--dry] [과목 이름 일부 ...]  → 새 자료(PDF·PPTX·DOCX)만 materials/<과목>/에 받기
                                       (--dry: 받지 않고 목록만. 과목을 안 적으면 전부)
  python tools/iclass.py notices [과목 이름 일부 ...] → 과목별 '공지사항 게시판' 첫 쪽의 새 글만 data/notices/<과목>.json에 받기
                                       (시험 날짜·유형을 뽑아 계획표에 반영하는 건 tools/notices.py)
  python tools/iclass.py syllabus [과목 이름 일부 ...] → 강의계획서를 data/syllabus/<과목>.md로 (notices도 7일 지난 것은 같이 받음)
  python tools/iclass.py keepalive  → 로그인이 살아 있는지 확인만 (앱이 켜져 있는 동안 가끔 불러 세션이 안 끊기게)
  python tools/iclass.py explore <과목 이름 일부>   → (개발용) 과목 페이지의 링크 구조 출력
로그인이 풀려 있으면 종료 코드 3과 함께 '로그인 필요'를 출력한다.

로그인 흐름 (확인한 것):
  login.php → 학교 SSO(idp.inha.ac.kr) 확인 → 자동 POST 폼(redirectPostForm)으로 iClass에 되돌아옴
  → 아이디·비밀번호를 /login/index.php로 POST (암호화 없음). 틀리면 login.php?errorcode=3
"""
from __future__ import annotations

import getpass
import json
import re
import sys
import time
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "local" / "iclass_state.json"  # local/: 이 컴퓨터에만 두는 것 (동기화 안 함)
MATERIALS = ROOT / "materials"
BASE = "https://learn.inha.ac.kr"
NEED_LOGIN = 3
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

sys.stdout.reconfigure(encoding="utf-8")


def new_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    if STATE_FILE.exists():
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):  # 예전 Playwright 형식 {"cookies": [...], "origins": [...]}
            data = data.get("cookies", [])
        for c in data:
            s.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
    return s


def save_state(s: requests.Session) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    cookies = [{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path} for c in s.cookies]
    STATE_FILE.write_text(json.dumps(cookies, ensure_ascii=False), encoding="utf-8")


def follow(s: requests.Session, r: requests.Response) -> requests.Response:
    """SSO가 주는 자동 POST 폼(브라우저라면 JS가 바로 제출)을 대신 제출한다."""
    for _ in range(10):
        html = r.text
        m = re.search(r"<form[^>]*id=['\"]redirectPostForm['\"][^>]*action=['\"]([^'\"]+)['\"][\s\S]*?</form>", html)
        if not m:
            return r
        data = {unescape(n): unescape(v) for n, v in
                re.findall(r"<input[^>]*name=['\"]([^'\"]+)['\"][^>]*value=['\"]([^'\"]*)['\"]", m.group(0))}
        r = s.post(unescape(m.group(1)), data=data, timeout=30)
    return r


def get(s: requests.Session, url: str) -> requests.Response:
    return follow(s, s.get(url, timeout=30))


def is_main(r: requests.Response) -> bool:
    return r.url.startswith(BASE) and "/login" not in r.url and "logout.php" in r.text


def cmd_login() -> None:
    if sys.stdin.isatty():
        user = input("iClass 아이디(학번): ").strip()
        pw = getpass.getpass("비밀번호 (화면에 안 보여요): ")
    else:  # 앱에서 호출
        user, pw = (sys.stdin.readline().strip(), sys.stdin.readline().rstrip("\r\n"))
    s = requests.Session()
    s.headers["User-Agent"] = UA
    get(s, BASE + "/login.php")  # SSO 확인을 한 바퀴 돌려 로그인 칸까지 온다
    r = follow(s, s.post(BASE + "/login/index.php", data={"username": user, "password": pw}, timeout=30))
    del pw
    if "errorcode=3" in r.url or "errorcode%3D3" in r.url:
        print("로그인 실패: 아이디나 비밀번호가 맞지 않아요."); sys.exit(NEED_LOGIN)
    r = get(s, BASE + "/")
    if not is_main(r):
        print(f"로그인 확인 실패 (마지막 주소: {r.url[:120]})"); sys.exit(NEED_LOGIN)
    save_state(s)
    print("로그인 완료.")


def course_links(html: str) -> list[dict]:
    """대시보드에 보이는 강좌 링크 (course/view.php?id=N)."""
    seen, out = set(), []
    for href, inner in re.findall(r"<a[^>]*href=['\"]([^'\"]*/course/view\.php\?id=\d+)[^'\"]*['\"][^>]*>([\s\S]*?)</a>", html):
        cid = re.search(r"id=(\d+)", href).group(1)
        name = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if cid not in seen and name:
            seen.add(cid)
            out.append({"id": cid, "name": name, "url": f"{BASE}/course/view.php?id={cid}"})
    return out


def logged_in_session() -> tuple[requests.Session, requests.Response]:
    s = new_session()
    r = get(s, BASE + "/")
    if not is_main(r):
        print("로그인 필요"); sys.exit(NEED_LOGIN)
    save_state(s)
    return s, r


def cmd_courses() -> None:
    _, r = logged_in_session()
    print(json.dumps(course_links(r.text), ensure_ascii=False, indent=1))


def cmd_explore(args: list[str]) -> None:
    s, r = logged_in_session()
    courses = course_links(r.text)
    targets = [c for c in courses if any(a in c["name"] for a in args)] if args else courses[:1]
    for c in targets:
        page = get(s, c["url"])
        print(f"\n=== {c['name']} {page.url}")
        for href, inner in re.findall(r"<a[^>]*href=['\"]([^'\"]*/mod/[^'\"]*)['\"][^>]*>([\s\S]*?)</a>", page.text):
            print(f"{unescape(href)}\t{re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', inner))).strip()[:80]}")


KNOWN_FILE = ROOT / "data" / "iclass_files.json"  # iClass 파일 id → 파일 이름 (폴더에 있는지 볼 때 서버에 안 묻게)
KEEP = {".pdf", ".pptx", ".docx"}  # extract.py가 읽을 수 있는 것만 받는다


def load_known() -> dict[str, str]:
    try:
        data = json.loads(KNOWN_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_known(known: dict[str, str]) -> None:
    KNOWN_FILE.parent.mkdir(parents=True, exist_ok=True)
    KNOWN_FILE.write_text(json.dumps(known, ensure_ascii=False, indent=0), encoding="utf-8")


def subject_name(course: str) -> str | None:
    """'오프라인 학부 자연어처리[202602-AIE3004-001] 김도국' → '자연어처리'. 정규 강좌가 아니면 None."""
    m = re.match(r"^(?:오프라인|이러닝|온라인|블렌디드)?\s*(?:학부|대학원)?\s*(.+?)\s*\[\d{6}-[A-Z0-9]+-\d+\]", course)
    if not m:
        return None
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|]', " ", m.group(1))).strip()


def file_links(html: str) -> list[dict]:
    out, seen = [], set()
    for mid, inner in re.findall(r"<a[^>]*href=['\"][^'\"]*/mod/ubfile/view\.php\?id=(\d+)[^'\"]*['\"][^>]*>([\s\S]*?)</a>", html):
        if mid in seen:
            continue
        seen.add(mid)
        title = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        out.append({"id": mid, "title": re.sub(r"\s*파일$", "", title)})
    return out


def filename_of(r: requests.Response) -> str:
    cd = r.headers.get("content-disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I)
    name = unquote(m.group(1)) if m else unquote(urlparse(r.url).path.rsplit("/", 1)[-1])
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "file"


def cmd_sync(args: list[str]) -> None:
    """새 자료만 받는다. --dry 면 받지 않고 목록만. 과목 이름 일부를 주면 그 과목만."""
    dry = "--dry" in args
    names = [a for a in args if a != "--dry"]
    s, r = logged_in_session()
    # 판단 기준은 '폴더에 그 파일이 있는가'. id → 파일 이름은 기억만 해 두고(매번 서버에 묻지 않으려고),
    # 지운 파일·지운 과목은 다음 받기 때 다시 받는다
    known = load_known()
    total, skipped_types, viewer_only = 0, {}, []
    for c in course_links(r.text):
        subj = subject_name(c["name"])
        if not subj or (names and not any(n in subj for n in names)):
            continue
        folder = MATERIALS / subj
        page = get(s, c["url"])
        links = file_links(page.text)
        new = []
        for f in links:
            name = known.get(f["id"])
            if name and Path(name).suffix.lower() not in KEEP:
                ext = Path(name).suffix.lower() or "(없음)"
                skipped_types[ext] = skipped_types.get(ext, 0) + 1
            elif not (name and (folder / name).exists()):
                new.append(f)
        print(f"\n[{subj}] iClass 파일 {len(links)}개, 폴더에 없는 것 {len(new)}개", flush=True)
        for f in new:
            fr = s.get(f"{BASE}/mod/ubfile/view.php?id={f['id']}", timeout=60, stream=True)
            if "text/html" in fr.headers.get("content-type", ""):
                # 교수님이 다운로드를 막고 온라인 뷰어(열기)만 허용한 자료. 우회하지 않고 알려만 준다
                fr.close(); viewer_only.append(f"{subj}: {f['title']}")
                print(f"  ! {f['title']} (다운로드 막힘, iClass 뷰어로만 볼 수 있음)"); continue
            name = filename_of(fr)
            known[f["id"]] = name
            ext = Path(name).suffix.lower()
            if ext not in KEEP:
                fr.close(); skipped_types[ext or "(없음)"] = skipped_types.get(ext or "(없음)", 0) + 1
                print(f"  - {name} (형식 {ext or '없음'}은 안 받음)")
                continue
            dest = folder / name
            if dest.exists():
                fr.close(); print(f"  = {name} (이미 있음)")
                continue
            if dry:
                fr.close(); print(f"  + {name}"); total += 1; continue
            folder.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as out:
                for chunk in fr.iter_content(1 << 16):
                    out.write(chunk)
            tmp.replace(dest)
            total += 1
            print(f"  + {name}", flush=True)
            save_known(known)
    save_known(known)  # 파일 이름 기억은 미리보기(--dry)여도 남겨도 된다 (받은 기록이 아니라 이름표)
    if not dry:
        save_state(s)
    print(f"\n{'받을' if dry else '새로 받은'} 자료 {total}개"
          + (f" / 안 받은 형식: {', '.join(f'{k} {v}개' for k, v in skipped_types.items())}" if skipped_types else "")
          + (f" / 다운로드 막힌 자료 {len(viewer_only)}개 (직접 넣어야 함)" if viewer_only else ""))


NOTICES = ROOT / "data" / "notices"  # 과목별 공지 {board, items: [{id, title, date, body, url, (exams)}]} 최신 글 먼저


def subject_folder(subj: str) -> str:
    """iClass 과목 이름 → materials/의 폴더 이름. '인공지능확률론'과 '인공지능 확률론'처럼 띄어쓰기만 다르면 있는 폴더를 쓴다."""
    key = subj.replace(" ", "")
    if MATERIALS.exists():
        for d in MATERIALS.iterdir():
            if d.is_dir() and d.name.replace(" ", "") == key:
                return d.name
    return subj


def html_text(h: str) -> str:
    """글 본문 HTML → 줄바꿈을 살린 텍스트"""
    h = re.sub(r"<(script|style)[\s\S]*?</\1>", "", h, flags=re.I)
    h = re.sub(r"<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", h, flags=re.I)
    lines = (re.sub(r"[ \t\xa0]+", " ", unescape(re.sub(r"<[^>]+>", "", ln))).strip() for ln in h.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def div_inner(html: str, cls: str) -> str:
    """class가 cls인 첫 div의 안쪽 HTML (안에 div가 겹쳐 있어도 짝을 맞춰 끝을 찾는다)"""
    m = re.search(rf'<div[^>]*class="{cls}"[^>]*>', html)
    if not m:
        return ""
    depth, pos = 1, m.end()
    for t in re.finditer(r"<(/?)div\b", html[pos:]):
        depth += -1 if t.group(1) else 1
        if depth == 0:
            return html[pos:pos + t.start()]
    return html[pos:]


def board_rows(html: str) -> list[dict]:
    """게시판 목록의 글 줄: 글 번호(bwid)·제목·작성일"""
    out, seen = [], set()
    for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", html):
        a = re.search(r"href=['\"][^'\"]*ubboard/article\.php\?id=\d+&(?:amp;)?bwid=(\d+)[^'\"]*['\"][^>]*>([\s\S]*?)</a>", row)
        d = re.search(r"(\d{4}-\d{2}-\d{2})", row)
        if a and a.group(1) not in seen:
            seen.add(a.group(1))
            out.append({"id": a.group(1), "title": html_text(a.group(2)), "date": d.group(1) if d else ""})
    return out


SYLLABUS = ROOT / "data" / "syllabus"  # 과목별 강의계획서 markdown (평가 비율·주차별 주제·수강 유의사항)
SYLLABUS_EVERY = 7 * 86400  # 공지 받을 때 이보다 오래된 계획서만 다시 받는다 (학기 중엔 거의 안 바뀜)
WEEK_ROWS = ("강의주제", "강의내용", "시험및과제")


def syllabus_md(html: str) -> str:
    """강의계획서 페이지 → markdown. 기본 정보(제목|값 칸)는 목록, 평가 비율은 표, 강의진행계획서(주마다 3줄)는 주차 표"""
    out, weeks, header = [], [], None
    for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", html):
        # 칸 안 줄바꿈: 제목 칸(th)은 띄어쓰기로, 값 칸(td)은 " / "로 (빈 줄은 하나로)
        cs = [(t, re.sub(r"( / )+", " / ", html_text(x).replace("\n", " " if t == "th" else " / ")).strip(" /"))
              for t, x in re.findall(r"<(th|td)[^>]*>([\s\S]*?)</\1>", row)]
        if not cs:
            continue
        if len(cs) >= 3 and cs[0][0] == "th" and cs[0][1].isdigit():  # 주차 첫 줄: 번호 칸(rowspan) + 강의주제
            weeks.append({"주차": cs[0][1]})
            cs = cs[1:]
        if weeks and len(cs) >= 2 and cs[0][1] in WEEK_ROWS:
            weeks[-1][cs[0][1]] = cs[1][1]
            continue
        tags = [t for t, _ in cs]
        if all(t == "th" for t in tags):
            header = [c for _, c in cs] if len(cs) > 1 else None
            if len(cs) == 1:
                out.append("\n## " + cs[0][1])
            continue
        if header and all(t == "td" for t in tags) and len(cs) == len(header):
            out += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), "| " + " | ".join(c for _, c in cs) + " |"]
            header = None
            continue
        header = None
        for k in range(0, len(cs) - 1, 2):
            if cs[k][0] == "th" and cs[k + 1][0] == "td" and cs[k + 1][1]:
                name = re.sub(r"\s*\(\d+자 이내\)", "", cs[k][1])
                out.append(f"- **{name}**: {cs[k + 1][1]}")
    if weeks:
        if not (out and out[-1].endswith("강의진행계획서")):
            out.append("\n## 주차별 계획")
        out += ["| 주차 | 강의주제 | 강의내용 | 시험및과제 |", "|---|---|---|---|"]
        out += [f"| {w['주차']} | " + " | ".join(w.get(k, "") for k in WEEK_ROWS) + " |" for w in weeks]
    return "\n".join(out).strip()


def save_syllabus(s: requests.Session, course: dict, subj: str) -> bool:
    """강의계획서를 받아 저장. 내용이 없으면(계획서 미등록) False"""
    page = get(s, f"{BASE}/local/ubion/setting/syllabus.php?id={course['id']}")
    m = re.search(r'<div[^>]*role="main"[^>]*>', page.text)
    md = syllabus_md(page.text[m.end():] if m else page.text)
    if not md:
        return False
    SYLLABUS.mkdir(parents=True, exist_ok=True)
    head = f"# {subj} 강의계획서 (iClass, 받은 때: {time.strftime('%Y-%m-%d')})"
    (SYLLABUS / f"{subj}.md").write_text(f"{head}\n\n{md}\n", encoding="utf-8")
    return True


def cmd_syllabus(args: list[str]) -> None:
    s, r = logged_in_session()
    for c in course_links(r.text):
        subj = subject_name(c["name"])
        if subj and (not args or any(n in subj for n in args)):
            subj = subject_folder(subj)
            print(f"[{subj}] 강의계획서 {'받음' if save_syllabus(s, c, subj) else '없음'}", flush=True)
    save_state(s)


def cmd_notices(args: list[str]) -> None:
    """과목마다 공지사항 게시판 첫 쪽에서 아직 안 받은 글만 본문까지 받는다. 이미 받은 글(시험 정보 분석 결과 포함)은 그대로 둔다."""
    s, r = logged_in_session()
    got = {}
    for c in course_links(r.text):
        subj = subject_name(c["name"])
        if not subj or (args and not any(n in subj for n in args)):
            continue
        subj = subject_folder(subj)
        syl = SYLLABUS / f"{subj}.md"
        if not syl.exists() or time.time() - syl.stat().st_mtime > SYLLABUS_EVERY:
            try:  # 캘린더를 열 때 공지와 같이 (7일에 한 번). 계획서는 덤이라 실패해도 공지는 계속 받는다
                save_syllabus(s, c, subj)
            except requests.RequestException as exc:
                print(f"[{subj}] 강의계획서 받기 실패 (다음에 다시): {exc}", file=sys.stderr)
        page = get(s, c["url"])
        board = next((bid for bid, inner in re.findall(
            r"<a[^>]*href=['\"][^'\"]*ubboard/view\.php\?id=(\d+)['\"][^>]*>([\s\S]*?)</a>", page.text)
            if "공지사항 게시판" in html_text(inner)), None)  # 위쪽 메뉴의 '공지사항'(id=1)은 학교 전체 공지라 뺀다
        if not board:
            continue
        path = NOTICES / f"{subj}.json"
        try:
            store = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            store = {}
        have = {it["id"] for it in store.get("items", [])}
        new = []
        for row in board_rows(get(s, f"{BASE}/mod/ubboard/view.php?id={board}").text):
            if row["id"] in have:
                continue
            url = f"{BASE}/mod/ubboard/article.php?id={board}&bwid={row['id']}"
            new.append({**row, "body": html_text(div_inner(get(s, url).text, "text_to_html"))[:6000], "url": url})
        if new or not path.exists():
            items = sorted(new + store.get("items", []), key=lambda it: (it.get("date", ""), int(it["id"])), reverse=True)
            NOTICES.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"subject": subj, "board": board, "items": items}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        got[subj] = len(new)
        print(f"[{subj}] 새 공지 {len(new)}개" + "".join(f"\n  + {it['date']} {it['title']}" for it in new), flush=True)
    save_state(s)
    print(json.dumps({"new": got}, ensure_ascii=False))


def cmd_keepalive() -> None:
    """로그인이 살아 있는지 확인만 한다 (iClass에 한 번 접속하면 세션이 연장된다). 풀렸으면 종료 코드 3"""
    logged_in_session()
    print("로그인 유지됨")


def main() -> None:
    cmd, *args = sys.argv[1:] or ["courses"]
    cmds = {"login": lambda: cmd_login(), "courses": lambda: cmd_courses(), "sync": lambda: cmd_sync(args),
            "notices": lambda: cmd_notices(args),
            "syllabus": lambda: cmd_syllabus(args), "keepalive": cmd_keepalive, "explore": lambda: cmd_explore(args)}
    if cmd not in cmds:
        print(f"알 수 없는 명령: {cmd}"); sys.exit(2)
    cmds[cmd]()


if __name__ == "__main__":
    main()
