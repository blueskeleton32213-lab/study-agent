"""퀴즈: 출제·채점 스키마, 과목별 시험 스타일 분석, 인터넷 답 찾기.

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import engines
import plan  # 시험 대비 계획표 (data/plans, 계획 짜기·자동 체크·밀린 칸 다시 나누기는 스크립트가 한다)
from srv_core import ALLOWED_EXT, MATERIALS, ROOT

# ───────────────────────── 퀴즈 ─────────────────────────
QUIZ_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": ["mcq", "short"]},
            "question": {"type": "string"},
            "choices": {"type": "array", "items": {"type": "string"}},
            "answer_index": {"type": "integer"},
            "answer": {"type": "string"},
            "explanation": {"type": "string"},
            "source": {"type": "string"},
            "topic": {"type": "string"},
            # 답의 근거: 해설(해설·정답 파일) / 자료(강의자료에서 찾아 직접 풂) / 근거 없음(자료에서 못 찾음 → 앱이 인터넷으로 찾을지 묻는다)
            "basis": {"type": "string", "enum": ["해설", "자료", "근거 없음"]},
        },
        "required": ["type", "question", "choices", "answer_index", "answer", "explanation", "source", "topic", "basis"],
    }}},
    "required": ["questions"],
}
GRADE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["correct", "partial", "wrong"]},
        "feedback": {"type": "string"},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "feedback", "missing"],
}
LEVELS = {
    "기초": "정의·용어·기본 개념을 확인하는 문제",
    "보통": "개념 이해·비교·간단한 적용 문제",
    "시험": "실제 시험 수준: 기출·모의고사 스타일의 계산·응용·함정 문제",
}
QTYPES = {"mix": "객관식과 서술형을 반반 정도 섞어서", "mcq": "모두 객관식(4지선다)으로", "short": "모두 서술형(단답·계산 포함)으로"}


# ───────────────────────── 과목별 시험 스타일 ─────────────────────────
# 파일명으로 시험·문제 자료를 찾는다 (중간고사·기출·모의고사·퀴즈·문제지·해설·형광펜 문항·연습문제·Question 등)
# 강의 파일 속에 섞인 예제·연습문제는 파일명으로 못 찾으니, 분석할 때 AI가 본문을 검색해서 찾는다 (style_prompt)
EXAM_RE = plan.EXAM_RE  # 계획표도 같은 규칙으로 강의자료와 시험 자료를 나눈다
STYLES = ROOT / "data" / "styles"
# pool: 문제 지도 — 따로 준 문제·강의 속 예제/연습문제·시험에 뽑힌 문제의 위치와 답이 있는지 (문제 본문은 안 옮김)
POOL_ITEM = {"type": "object", "properties": {
    "source": {"type": "string"}, "page": {"type": "string"}, "label": {"type": "string"},
    "kind": {"type": "string", "enum": ["시험지", "연습문제", "예제"]}, "picked": {"type": "boolean"},
    "why": {"type": "string"}, "topic": {"type": "string"}, "answer": {"type": "string"}},
    "required": ["source", "page", "label", "kind", "picked", "why", "topic", "answer"]}
STYLE_SCHEMA = {"type": "object", "properties": {"guide": {"type": "string"}, "pool": {"type": "array", "items": POOL_ITEM}},
                "required": ["guide", "pool"]}


def exam_files(subject: str) -> list[Path]:
    folder = MATERIALS / subject
    if not folder.exists():
        return []
    import unicodedata  # iClass·Mac에서 온 파일 이름은 한글이 풀어쓴 형태(NFD)라 "퀴즈"·"문제"가 안 맞는다 → NFC로 맞춰서 찾는다
    return sorted(f for f in folder.rglob("*")
                  if f.suffix.lower() in ALLOWED_EXT and EXAM_RE.search(unicodedata.normalize("NFC", f.stem)))


def read_picks(subject: str) -> str:
    """사용자가 적은 '시험에 나오는 문제' 목록 (교수님이 찝어준 문제)"""
    p = STYLES / f"{subject}.picks.txt"
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def style_info(subject: str) -> dict:
    files = exam_files(subject)
    sig = {f.name: int(f.stat().st_mtime) for f in files}
    picks = read_picks(subject)
    if picks:  # 찝어준 문제 목록이 바뀌어도 다시 분석해야 한다
        sig["#picks"] = hashlib.sha1(picks.encode("utf-8")).hexdigest()[:12]
    path = STYLES / f"{subject}.json"
    rec = None
    if path.exists():
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            rec = None
    note_path = STYLES / f"{subject}.note.txt"  # 사용자가 직접 적은 교수님 출제 스타일 (분석과 별도로 보관)
    note = note_path.read_text(encoding="utf-8").strip() if note_path.exists() else ""
    notice_path = STYLES / f"{subject}.notice.txt"  # iClass 공지에서 뽑은 시험 날짜·범위·유형 (tools/notices.py가 씀)
    notice = notice_path.read_text(encoding="utf-8").strip() if notice_path.exists() else ""
    analyzable = bool(files) or bool(picks)  # 시험 자료가 없어도 찝어준 문제가 있으면 분석한다
    return {"subject": subject, "files": [f.name for f in files], "has_exam": bool(files), "note": note, "notice": notice,
            "picks": picks, "analyzable": analyzable,
            "analyzed": rec.get("created") if rec else None, "guide": rec.get("guide") if rec else None,
            "pool": (rec.get("pool") or []) if rec else [],
            # 시험 자료가 추가·수정·삭제되거나 찝어준 문제가 바뀌면 다시 분석해야 한다
            "stale": analyzable and (not rec or rec.get("files") != sig), "sig": sig}


def style_prompt(subject: str, files: list[str], note: str = "", picks: str = "", notice: str = "") -> str:
    names = "\n".join(f"- {n} → texts/{subject}/{Path(n).with_suffix('.md').name}" for n in files) or "- (파일명으로 찾은 시험·문제 파일 없음)"
    picks_block = f"""

## ★ 교수님이 찝어준 문제 (학생이 적은 것 — 이 분석의 중심)
{picks}
이 과목은 이 문제들(또는 그 변형)만 시험에 나온다. 그래서 아래 순서를 바꿔서 한다:
1. 목록의 문제를 **하나씩 모두** 원본에서 찾는다. "3강 연습문제 5"처럼 위치가 있으면 `cache/목차/{subject}.md`로 파일·쪽을 고르고 Grep으로 문항 번호를 찾아 그 문제와 풀이·해설만 읽는다. 표기가 애매하면 가장 그럴듯한 것을 고르고 why에 "추정: …"이라고 적는다. 못 찾으면 pool에 넣되 page는 "못 찾음", why에 이유를 적는다.
2. 이 문제들은 모두 picked=true, why="교수님 지정" (+ 해설이 있으면 짝).
3. guide는 **찝어준 문제를 기준으로** 쓴다: 1번은 "지정 문제만 출제"로 적고 문항 수, 5번은 지정 문제마다 어떻게 변형될 수 있는지(숫자·조건·소문항), 6번은 지정 문제들이 다루는 주제·필요한 공식·함정. 지정 문제를 풀려면 알아야 하는 강의 개념과 그 위치도 6번에 적는다.
4. 그 밖의 문제는 1단계 B를 줄여서, 지정 문제와 같은 주제의 예제·연습문제만 최대 10개 pool에 넣는다 (picked=false, 변형 연습용).
5. 시험 파일(A)은 문장 형식·배점·구조(2~4, 7번)를 파악하는 데만 쓴다.""" if picks else ""
    return f"""[시험 스타일 분석 — 결과는 JSON(guide, pool)으로만]
과목: {subject}
이 과목 교수님은 문제를 세 가지 방식으로 낼 수 있다: ① 문제를 파일로 따로 준다 ② 개념 설명 사이에 예제·연습문제를 넣는다 ③ 연습문제 중 몇 개만 골라 시험에 낸다.
셋을 모두 찾아 "문제 지도"(pool)를 만들고, 이 과목 시험이 어떤 형식으로 나오는지 출제자가 그대로 따라 할 수 있는 스타일 가이드(guide)를 만든다.

## 입력
- 시험·문제 파일 (파일명으로 찾음, **모두** 읽는다):
{names}
- 강의 파일 목록: cache/목차/{subject}.md
- 교수님 출제 메모 (학생이 적은 것, 가장 우선): {note or "없음"}
- iClass 공지에서 나온 이번 시험 정보 (교수님 공지 — 범위·문제 유형은 시험 파일 분석보다 이걸 따른다): {notice or "없음"}{picks_block}

## 1단계: 문제 찾기 (토큰 절약 — 강의 원문을 통째로 읽지 않는다)
A. 따로 준 문제: 위 시험·문제 파일을 읽는다. 해설·정답·solution 파일이 있으면 어느 문제의 답인지 짝짓는다.
B. 강의 속 문제: texts/{subject}/ 전체를 Grep으로 찾는다 (패턴 예: `예제|Example|Exercise|연습\\s*문제|Problem|확인\\s*문제|풀어\\s*보|Quiz|Q\\d`).
   찾은 쪽만 앞뒤 20~40줄 읽어 학생이 직접 풀어야 하는 문제인지 확인한다. 개념 설명 속 짧은 예시는 뺀다. 풀이가 같은 쪽·다음 쪽에 있으면 답이 있는 것.
C. 시험에 뽑힌 문제 (picked):
   - 메모에 "Ch3 연습문제 2·5번" 같은 지정이 있으면 그대로 표시한다.
   - 형광펜·시험대비·범위 공지 파일에 문항 번호가 있으면 표시한다.
   - 기출·모의고사 문제가 어떤 연습문제·예제와 같은 구조면(숫자만 다르거나 그대로) 그 연습문제를 표시하고 why에 짝을 적는다.
   - 근거가 없으면 picked는 false. 추측하지 않는다.

## 2단계: guide (마크다운, 1500~3000자)
1. 출제 방식: 위 ①②③ 중 이 과목은 어떤 방식인지와 비율 (예: "시험 6문제 중 4문제가 연습문제 변형")
2. 문항 구성: 한 시험(또는 한 세트)의 문항 수, 유형 비율(계산·서술·단답·객관식·OX·빈칸), 배점 표시 방식
3. 문장 형식: 실제 문제의 말투와 지시문 템플릿 3~6개 (원문 표현을 짧게 인용, 예: "~를 구하시오", "(10점)")
4. 구조: 소문항 (1)(2)/(a)(b) 사용 여부, 조건·표·그림·수식을 주는 방식
5. 연습문제 → 시험 변형 방식: 숫자만 바꿈 / 조건 추가 / 소문항 합침 / 그대로 (짧은 예 1~2개)
6. 자주 나오는 주제와 강의 범위, 난이도와 함정
7. 답안 요구 형식: 풀이 과정 요구 여부, 단위·최종 답 표기
8. 출제 체크리스트: 이 과목 스타일로 새 문제를 낼 때 지킬 것 5~8개

## pool (최대 60개, 시험에 뽑힌 것·시험지 문제 먼저)
source: 원본 파일명 그대로 / page: "p.N"·"slide N" / label: "예제 3.2", "연습문제 5", "중간 3번" / kind: 시험지·연습문제·예제
picked·why: 위 C / topic: 짧은 개념명 / answer: 답이 있으면 "해설 있음: 파일명 p.N", 없으면 "없음"

규칙: 수식은 LaTeX. `(🖼 ...)` 표시가 있는 쪽의 수식·그림이 필요하면 render.py로 원본을 본다. 문제를 통째로 옮기지 말고 형식을 요약한다 (pool에는 위치만). 인사말·진행 멘트 없이."""


def save_style(subject: str, guide: str, sig: dict, pool: list | None = None) -> None:
    STYLES.mkdir(parents=True, exist_ok=True)
    (STYLES / f"{subject}.json").write_text(json.dumps(
        {"subject": subject, "created": time.strftime("%Y-%m-%d %H:%M"), "files": sig, "guide": guide, "pool": pool or []},
        ensure_ascii=False, indent=1), encoding="utf-8")


def pool_text(pool: list) -> str:
    """퀴즈 출제에 넘길 문제 지도 (한 줄씩, 시험에 뽑힌 것 먼저)"""
    rows = sorted(pool or [], key=lambda p: not p.get("picked"))[:60]
    return "\n".join(f"- {'★ ' if p.get('picked') else ''}{p.get('label', '')} | {p.get('source', '')} {p.get('page', '')} | "
                     f"{p.get('kind', '')} | {p.get('topic', '')} | 답: {p.get('answer', '')}"
                     + (f" | {p.get('why')}" if p.get("picked") and p.get("why") else "") for p in rows)


def save_note(subject: str, note: str, kind: str = "note") -> None:
    """kind: note(교수님 출제 스타일 메모) / picks(찝어준 문제 목록)"""
    STYLES.mkdir(parents=True, exist_ok=True)
    p = STYLES / f"{subject}.{kind}.txt"
    note = (note or "").strip()[:4000]
    if note:
        p.write_text(note, encoding="utf-8")
    elif p.exists():
        p.unlink()


def quiz_prompt(subject: str, scope: str, n: int, level: str, qtype: str, *, guide: str | None = None,
                note: str = "", pool: list | None = None, picks: str = "", notice: str = "") -> str:
    style_block = ""
    if picks:
        style_block += f"""

## 교수님이 찝어준 문제 (이 문제들만 시험에 나온다)
{picks}"""
    if pool:
        rest = ("- 이 과목은 찝어준 문제만 시험에 나온다. **범위 안의 ★ 문제의 변형으로만** 출제한다. 문제 수가 ★보다 많으면 ★ 문제를 다른 숫자·조건·소문항으로 한 번 더 변형하거나, ★ 문제를 풀 때 쓰는 개념을 묻는다. ★과 관계없는 주제로 새로 내지 않는다.\n"
                "- 범위 안에 ★ 문제가 없으면 범위 전체의 ★ 문제에서 낸다.") if picks else \
            "- 남은 문제 수는 아래 스타일대로 강의자료에서 새로 낸다."
        style_block += f"""

## 문제 지도 (★ = 시험에 뽑힌 문제. 형식: 이름 | 위치 | 종류 | 주제 | 답 유무)
{pool_text(pool)}
- 범위 안에 ★ 문제가 있으면 그 문제들을 **먼저** 출제한다. 원문 그대로가 아니라 숫자·조건을 바꾼 변형으로 내고, 문제 끝에 "(연습문제 5 변형)"처럼 원래 문제를 밝힌다. 원래 문제는 위치를 보고 그 쪽만 읽는다.
{rest}"""
    if guide or note or notice:
        qtype_text = "이 과목 시험 스타일의 유형 비율대로" if qtype == "mix" else QTYPES.get(qtype, QTYPES["mix"])
        parts = []
        if note:
            parts.append(f"## 교수님 출제 스타일 (학생이 직접 적은 것 — 가장 우선한다)\n{note}")
        if notice:
            parts.append(f"## iClass 공지에서 나온 이번 시험 정보 (교수님 공지 — 문제 유형·범위는 아래 분석보다 이걸 따른다)\n{notice}\n"
                         "- 범위가 \"전체\"면 공지의 시험 범위 안에서만 낸다. 범위가 \"9~14주차\"처럼 주차로만 적혀 있으면 "
                         f"`data/syllabus/{subject}.md`의 주차별 계획(강의계획서)에서 그 주의 주제를 보고 강의 파일을 고른다.\n"
                         "- 공지에 OX·빈칸 같은 유형이 있으면 그 유형도 섞는다. 앱은 객관식(보기 4개)·서술형만 되니 "
                         "OX는 서술형으로 \"O/X와 그 이유\"를, 빈칸은 서술형으로 빈칸에 들어갈 말을 묻는다.")
        if guide:
            parts.append(f"## 시험 자료에서 분석한 스타일{' (위 메모와 다르면 메모를 따른다)' if note else ''}\n{guide}")
        style_block += "\n\n" + "\n\n".join(parts) + f"""

시험 스타일 출제 규칙 (반드시 따른다):
- 위 스타일의 유형 비율, 말투, 지시문, 소문항 구조, 배점 표시를 그대로 따라 **실제 시험지처럼** 만든다. 배점을 표시하는 과목이면 문제 앞에 "(10점)"처럼 붙인다.
- 유형: {qtype_text}. 시험에 객관식이 없는 과목이면 서술·계산형 위주로 낸다.
- 내용은 강의자료 범위에서 새로 만든다. 기출·모의고사 문항을 숫자만 바꿔 그대로 옮기지 않는다 (구조와 형식은 같아도 된다).
- 소문항이 있는 문제는 하나의 서술형(short)으로 만들고, answer에 소문항별 모범답안을 모두 쓴다."""
    return f"""[퀴즈 출제 — 앱 화면용, 결과는 JSON으로만]
과목: {subject} / 범위: {scope or "전체"} / 문제 수: {n} / 난이도: {level} ({LEVELS.get(level, LEVELS["보통"])}) / 유형: {"시험 스타일을 따름" if (guide or note or notice) and qtype == "mix" else QTYPES.get(qtype, QTYPES["mix"])}{style_block}

출제 규칙:
1. 범위에 해당하는 강의자료 내용에서만 출제한다. 범위가 "전체"면 강의 전반에 고르게.
   읽는 순서(토큰 절약): `cache/목차/{subject}.md`로 파일을 고르고 → `python tools/digest.py "texts/{subject}/A.md" ...`(여러 개 한 번에, Bash timeout 600000)로 요약본을 받아 출제할 개념을 정한 뒤 → 문제로 낼 부분만 원문 texts에서 그 쪽만 Read(offset/limit)로 확인한다. 원문 파일 통째로 Read 금지 (digest.py가 거부되면 목차로 고른 쪽만 읽는다).
2. `python tools/srs.py stats {subject}`의 자주틀린주제가 범위 안에 있으면 1~2문제는 그 주제로.
3. 파일명에 solution·해설·답안·모의고사·문제지가 있는 자료는 출제 스타일과 자주 나오는 유형을 참고만 하고, 문제를 그대로 베끼지 않는다.
4. 수식은 LaTeX(`$...$`). `(🖼 ...)` 표시가 있는 쪽의 수식이 필요하면 render.py로 원본을 확인한다. 추측으로 수식을 만들지 않는다.
5. 객관식(mcq): choices에 보기 정확히 4개, answer_index는 정답 위치(0~3). 오답 보기는 학생이 실제로 헷갈릴 만한 오개념으로. "모두 정답/정답 없음" 보기는 쓰지 않는다. 정답 위치는 문제마다 골고루 섞는다. answer에는 정답 보기의 내용을 쓴다.
6. 서술형(short): 2~4문장이나 계산 결과로 답할 수 있게. choices는 [], answer_index는 -1. answer는 채점 기준이 되는 모범답안(꼭 들어가야 할 핵심 키워드 포함).
7. explanation: 왜 그게 정답인지 2~4문장. 흔한 실수가 있으면 함께.
8. source: 원본 파일명 + 위치, 예) `Lecture05_TFIDF_Part1.pdf p.12`, `보고서.docx part 4`, `2강.pptx slide 3`.
9. topic: 짧고 일관된 개념명 (예: "TF-IDF-정의").
10. basis — 답의 근거 (인터넷은 쓰지 않는다):
    - "해설": 해설·정답·solution 파일이나 강의의 풀이에 답이 있어 그것을 따랐다. 내가 푼 답과 다르면 해설을 따르고 차이를 explanation에 한 줄로 적는다.
    - "자료": 답은 없지만 강의자료의 정의·공식·비슷한 예제로 직접 풀었다. explanation에 근거가 된 쪽을 출처로 단다.
    - "근거 없음": 강의자료에서 풀이 근거를 찾지 못했다. 그래도 가장 그럴듯한 답을 쓰되 explanation 앞에 "⚠ 강의자료에서 근거를 찾지 못했어요."를 붙인다. (학생이 고르면 앱이 인터넷에서 다시 찾는다)
11. 복습 카드 저장, 확인 질문, 인사말은 하지 않는다. 문제는 정확히 {n}개."""


# 강의자료에서 근거를 못 찾은 문제(basis "근거 없음")를 학생이 고른 개수만큼 인터넷에서 다시 풀기
WEBSOLVE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "answer": {"type": "string"}, "answer_index": {"type": "integer"},
    "explanation": {"type": "string"}, "basis": {"type": "string", "enum": ["자료", "인터넷"]},
    "sources": {"type": "array", "items": {"type": "string"}}, "confident": {"type": "boolean"}},
    "required": ["i", "answer", "answer_index", "explanation", "basis", "sources", "confident"]}}}, "required": ["items"]}


def websolve_prompt(subject: str, items: list[tuple[int, dict]]) -> str:
    blocks = []
    for i, q in items:
        ch = "\n".join(f"  {k}. {c}" for k, c in zip("ABCD", q.get("choices") or [], strict=False))  # 보기는 4개까지만
        blocks.append(f"### 문제 {i}\n{q.get('question', '')}\n" + (f"보기:\n{ch}\n" if ch else "")
                      + f"(출제 때 쓴 답: {q.get('answer', '')} / 출처: {q.get('source', '')})")
    body = "\n\n".join(blocks)
    return f"""[인터넷으로 답 찾기 — 결과는 JSON(items)으로만]
과목: {subject}
아래 문제들은 퀴즈를 만들 때 강의자료에서 답의 근거를 찾지 못한 것이다. 학생이 인터넷으로 찾아보라고 골랐다.
문제마다:
1. 먼저 texts/{subject}/에서 Grep으로 한 번 더 찾는다 (핵심 용어를 한국어·영어로). 근거가 있으면 basis "자료", explanation에 쪽 출처를 단다.
2. 없으면 WebSearch로 찾는다 (필요하면 WebFetch로 그 페이지만). 대학 강의노트·교재·표준 문서처럼 믿을 만한 곳을 쓴다. 문제마다 검색은 2번 안팎.
   basis "인터넷", sources에 실제로 참고한 URL, explanation 끝에 "🌐 인터넷 참고 — 강의자료에는 없는 내용: 사이트 이름" 한 줄.
3. 객관식은 answer_index(0~3)와 answer(정답 보기의 내용), 서술형은 answer_index -1과 채점 기준이 되는 모범답안.
4. 찾아도 확신이 낮으면 confident false로 하고 explanation 앞에 "⚠ 검토 필요:"와 이유를 쓴다.
5. i는 아래 문제 번호 그대로. 수식은 LaTeX. 인사말 없이.

{body}"""


def clean_questions(raw: list[dict]) -> list[dict]:
    out = []
    for q in raw:
        if not q.get("question"):
            continue
        if q.get("type") == "mcq" and (len(q.get("choices") or []) != 4 or not 0 <= q.get("answer_index", -1) <= 3):
            q["type"] = "short"  # 보기가 깨진 객관식은 서술형으로
        if q["type"] == "short":
            q["choices"], q["answer_index"] = [], -1
        out.append(q)
    return out


def grade_answer(q: dict, user_answer: str) -> dict:
    prompt = f"""[서술형 채점 — 결과는 JSON으로만]
문제: {q.get("question", "")}
모범답안: {q.get("answer", "")}
해설: {q.get("explanation", "")}
학생 답: {user_answer}

채점 기준:
- correct: 핵심 개념이 맞음. 표현이 달라도 의미가 같으면 정답. 계산 문제는 최종 값이 맞으면 정답.
- partial: 방향은 맞지만 핵심 키워드나 조건이 일부 빠짐, 또는 계산 과정은 맞고 실수가 있음.
- wrong: 틀렸거나 핵심이 빠짐.
feedback: 존댓말 2~3문장. 학생 답에서 맞은 점과 틀린/빠진 점을 짚는다. 수식은 LaTeX($...$).
확인 질문, 복습 카드 저장 제안, "자료를 확인하지 않았다" 같은 말은 쓰지 않는다.
missing: 학생 답에 빠진 핵심 키워드 (없으면 빈 배열)."""
    # 채점은 문제·답만 보면 되니 도구 없이, CLAUDE.md도 안 읽히게 프로젝트 밖(임시 폴더)에서 실행
    try:
        data = engines.run_once("grade", prompt, schema=GRADE_SCHEMA, timeout=180)
    except (RuntimeError, TimeoutError, OSError) as exc:
        raise ValueError(str(exc)) from exc
    res = data.get("structured_output")
    if not res or res.get("verdict") not in ("correct", "partial", "wrong"):
        raise ValueError(str(data.get("result") or "채점 결과가 비어 있어요")[-500:])
    res.setdefault("feedback", "")
    res["missing"] = res.get("missing") or []
    return res
