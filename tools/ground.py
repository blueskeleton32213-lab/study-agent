"""질문 창 「요약본 길잡이」: AI를 부르기 전에 앱이 근거 쪽을 미리 찾아 질문에 붙인다 (AI 호출 없음).

AI가 직접 Grep·Read를 하면 도구를 쓸 때마다 대화 전체(약 2만 토큰)를 다시 읽는다.
앱이 먼저 찾아 넣으면 대부분 한 번에 답한다 → 근거는 정확해지고 토큰은 조금만 는다.

순서:
1. 쪽 정하기 — 드래그한 부분의 출처(「파일.pdf p.N」)가 있으면 그 쪽. 없으면 요약본 덩어리를 키워드로 골라 그 쪽.
2. 흐름 — 요약본(cache/digests)에서 그 쪽이 든 `### p.A–B` 덩어리(+앞뒤 제목): 강의 흐름에서 어디쯤인지
3. 근거 — 원문(texts)에서 그 쪽 + 앞뒤 쪽만, 합쳐 BUDGET자 안에서
요약본이 없거나 오래된 파일은 2를 건너뛰고(키워드 찾기는 원문 쪽으로) 원문만 쓴다.

직접 실행: python tools/ground.py "과목" "드래그한 글" "질문" ["파일.pdf p.N" ...]
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "texts"
DIGESTS = ROOT / "cache" / "digests"

BUDGET = 2500          # 원문 근거 글자 수 상한 (질문 하나에 붙이는 양)
FLOW_MAX = 700         # 요약본 흐름 글자 수 상한
MAX_REFS = 2           # 출처가 여러 개여도 쪽은 2곳까지
MIN_SCORE = 3.0        # 키워드 찾기: 이보다 낮으면 붙이지 않는다 (AI가 직접 찾게)
COVER = re.compile(r"표지|목차|강의\s*소개|^\s*(?:cover|outline|contents|table of contents)\s*(?:🖼|⭐)?\s*$", re.I)  # 영어는 그 말만 있는 제목
BROAD = re.compile(r"정리|요약|전체|흐름|목차|범위|훑어|퀴즈|문제\s*(?:내|만들)|복습|비교해\s*줘.*(?:강|주차)")
ANSWER_FILE = re.compile(r"solution|정답|해설|답안", re.I)  # 푸는 중엔 근거로 쓰지 않는다 (정답이 보이니까)

CITE = re.compile(r"^(.+?)\.(?:pdf|pptx|docx|md)\b\s*[,，]?\s*(?:(?:p|pp|slide|part)\.?\s*(\d+)|(\d+)\s*쪽)?", re.I)
PAGE_HEAD = re.compile(r"^## \[(p\.|slide |part )(\d+)\]", re.M)
CHUNK_HEAD = re.compile(r"^###\s*(?:p|pp|slide|part)\.?\s*(\d+)(?:\s*[–\-~]\s*(\d+))?\s*(.*)$", re.M)
JOSA = re.compile(r"(?<=[가-힣])(?:으로|에서|이란|이랑|하는|하면|해서|해줘|한다|했어|이야|이에요|인가|이다|로|의|은|는|이|가|을|를|에|와|과|란|도|만)$")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}|[가-힣]{2,}")
STOP = set("""설명 설명해줘 알려줘 알려주세요 어케 어떻게 이건 이거 이게 그럼 그러면 뭐야 뭔가 무엇 왜 그런지 예시 들어줘
쉽게 시험엔 시험에 나와 나오는 구해 구하는 부분 이부분 맞아 맞는 틀려 정확하게 그리고 그래서 하는 있는 없는 the and for with this that""".split())


def _key(s: str) -> str:
    """파일 이름 비교용: 공백·_·- 차이와 대소문자를 무시"""
    return re.sub(r"[\s_\-]+", "", s).lower()


def _file_index(subject: str) -> dict[str, Path]:
    """과목의 추출 텍스트 {비교용 이름: 경로}. 과목에 없으면 전체 과목에서 찾을 수 있게 과목 없는 목록도 쓴다"""
    subjects = {p.name for p in TEXTS.iterdir() if p.is_dir()}  # 과목 폴더 이름과 맞을 때만 (../ 같은 경로 막기)
    base = TEXTS / subject if subject in subjects else TEXTS
    return {_key(p.stem): p for p in base.rglob("*.md")}


def _source_name(md: Path) -> str:
    """texts 경로 → materials의 원본 파일 이름 (출처 표기는 원본 이름 그대로)"""
    rel = md.relative_to(TEXTS)
    for ext in (".pdf", ".pptx", ".docx"):
        if (ROOT / "materials" / rel).with_suffix(ext).exists():
            return rel.with_suffix(ext).name
    return md.name


def _pages(md: Path) -> tuple[str, dict[int, str]]:
    """원문 → (쪽 단위 이름 p./slide /part , {쪽 번호: 본문})"""
    text = md.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    heads = list(PAGE_HEAD.finditer(text))
    unit = heads[0].group(1) if heads else "p."
    out = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out[int(h.group(2))] = text[h.end():end].strip()
    return unit, out


def _chunks(md: Path) -> list[dict]:
    """요약본의 `### p.A–B 제목` 덩어리들. 요약본이 없거나 원문보다 오래됐으면 빈 목록"""
    dg = DIGESTS / md.relative_to(TEXTS)
    if not dg.exists() or dg.stat().st_mtime < md.stat().st_mtime:
        return []
    text = dg.read_text(encoding="utf-8", errors="replace")
    heads = list(CHUNK_HEAD.finditer(text))
    out = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        a = int(h.group(1))
        out.append({"a": a, "b": int(h.group(2) or a), "title": h.group(3).strip(), "body": text[h.end():end].strip()})
    return out


def parse_cites(cites: list[str], files: dict[str, Path]) -> list[tuple[Path, int | None]]:
    """「6주차 - 샘플링.pdf p.38」 같은 출처 글 → (원문 경로, 쪽). 쪽이 없으면 None"""
    out = []
    for c in cites:
        m = CITE.match(str(c).strip())
        md = m and files.get(_key(m.group(1)))
        if md:
            page = m.group(2) or m.group(3)
            ref = (md, int(page) if page else None)
            if ref not in out:
                out.append(ref)
    return out


def _terms(text: str) -> set[str]:
    """키워드: 한글 2자↑·영어 3자↑ 단어 + 한글 단어의 2글자 조각 (띄어쓰기가 빠진 PDF도 맞게)"""
    words = {JOSA.sub("", w.lower()) for w in WORD.findall(text or "")}
    words = {w for w in words if len(w) >= 2} - STOP
    grams = {w[i:i + 2] for w in words if re.fullmatch(r"[가-힣]{3,}", w) for i in range(len(w) - 1)}
    return words | (grams - STOP)


def _flat(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def _idf(terms: set[str], units: list[tuple[str, str, int, int]]) -> dict[str, float]:
    """드문 말일수록 무겁게: 거의 모든 덩어리에 나오는 말(예: DTFT 과목의 「DTFT」)은 점수를 거의 안 준다.
    units의 제목·본문은 이미 소문자"""
    n = len(units) or 1
    out = {}
    for t in terms:
        df = sum(1 for title, body, _, _ in units if t in title or t in body)
        if df:
            out[t] = math.log((n + 1) / df) * (0.5 if len(t) == 2 and re.match(r"[가-힣]", t) else 1.0)
    return out


def search(terms: set[str], files: list[Path]) -> tuple[Path, int, int] | None:
    """출처가 없을 때: 요약본 덩어리(없으면 원문 쪽)를 키워드로 점수 매겨 가장 맞는 (파일, 시작 쪽, 끝 쪽)"""
    units, owner = [], []
    for md in files:
        chunks = _chunks(md)
        # 공백을 지우고 비교한다 (「창함수」 = 「창 함수」). 표지·목차 덩어리는 제목에 강의 이름이 다 있어서 뺀다
        got = [(_flat(c["title"]), _flat(c["body"]), c["a"], c["b"]) for c in chunks if not COVER.search(c["title"])]
        got = got or [("", _flat(t[:3000]), k, k) for k, t in _pages(md)[1].items()]  # 요약본 없으면 원문 쪽
        units += got
        owner += [md] * len(got)
    w = _idf(terms, units)
    best, where = 0.0, None
    for (lt, lb, a, b), md in zip(units, owner, strict=True):
        s = sum(v * (2.0 if t in lt else 1.0) for t, v in w.items() if t in lt or t in lb) + (0.3 if "⭐" in lb else 0.0)
        if s > best:
            best, where = s, (md, a, b)
    return where if best >= MIN_SCORE else None


def _flow(md: Path, page: int) -> str:
    """요약본에서 그 쪽이 든 덩어리 + 앞뒤 덩어리 제목"""
    chunks = _chunks(md)
    i = next((k for k, c in enumerate(chunks) if c["a"] <= page <= c["b"]), None)
    if i is None:
        return ""
    near = lambda c: f"(p.{c['a']}–{c['b']} {c['title']})"  # noqa: E731
    lines = [f"앞: {near(chunks[i - 1])}"] if i > 0 else []
    c = chunks[i]
    lines += [f"이 부분: p.{c['a']}–{c['b']} {c['title']}", c["body"]]
    if i + 1 < len(chunks):
        lines.append(f"뒤: {near(chunks[i + 1])}")
    return "\n".join(lines)[:FLOW_MAX]


def _excerpt(md: Path, page: int, budget: int, end: int | None = None) -> tuple[str, list[int]]:
    """원문 budget자 안에서: 출처 쪽이면 그 쪽(60%)+앞뒤 쪽, 찾은 덩어리(page~end)면 그 쪽들을 나눠서. (글, 넣은 쪽)"""
    unit, pages = _pages(md)
    if page not in pages:
        return "", []
    name, parts, used = _source_name(md), [], []
    span = list(range(page, min(end, page + 2) + 1)) if end and end > page else []
    plan = [(n, 1 / len(span)) for n in span] if span else [(page, 0.6), (page - 1, 0.2), (page + 1, 0.2)]
    for n, share in plan:
        body = pages.get(n)
        if not body:
            continue
        cut = int(budget * share)
        body = body if len(body) <= cut else body[:cut].rstrip() + " …(뒷부분 생략)"
        parts.append((n, f"({name} {unit}{n})\n{body}"))
        used.append(n)
    parts.sort()
    return "\n\n".join(p for _, p in parts), used


def pick_refs(subject: str, words: str, cites: list[str], scope: str, solving: bool) -> list[tuple[Path, int, int | None]]:
    """근거로 쓸 (원문, 쪽, 끝 쪽|None). 쪽까지 있는 출처가 먼저, 없으면 키워드로 (출처 파일 → 범위 파일 → 과목 전체에서)"""
    files = _file_index(subject)
    refs = parse_cites(cites, files)
    if solving:  # 푸는 중: 정답이 든 자료는 붙이지 않는다
        refs = [r for r in refs if not ANSWER_FILE.search(r[0].stem)]
    paged = [(md, p, None) for md, p in refs if p is not None][:MAX_REFS]
    if paged:
        return paged
    if not refs and BROAD.search(words):  # 「3강 정리」 같은 넓은 질문: 한 덩어리만 붙이면 답이 좁아진다 → AI가 목차부터
        return []
    pool = [refs[0][0]] if refs else [p for k, p in files.items() if k in _key(scope)] or list(files.values())
    pool = [p for p in pool if not ANSWER_FILE.search(p.stem)]  # 키워드 찾기는 강의자료에서만
    hit = search(_terms(words), pool)
    return [hit] if hit else []


def build(subject: str, quote: str, question: str, cites: list[str], *, scope: str = "",
          solving: bool = False, have: list[str] | None = None) -> dict:
    """근거 꾸러미. {"block": 질문 앞에 붙일 글("" = 못 찾음), "keys": 넣은 「원본이름|쪽」, "label": 화면 표시}
    have: 이 대화에서 이미 넣은 keys (이어 묻기엔 같은 쪽을 다시 넣지 않는다)"""
    have_set = set(have or [])
    refs = pick_refs(subject, f"{quote} {question}", cites, scope, solving)
    blocks, keys, labels = [], [], []
    for md, page, end in refs:
        key = f"{_source_name(md)}|{page}"
        if key in have_set:
            continue
        text, used = _excerpt(md, page, BUDGET // len(refs), end)
        if not text:
            continue
        flow = _flow(md, page)
        blocks.append((f"· 흐름 (요약본):\n{flow}\n" if flow else "") + f"· 원문:\n{text}")
        keys.append(key)
        labels.append(f"{Path(_source_name(md)).stem[:24]} p.{used[0] if len(used) == 1 else f'{min(used)}–{max(used)}'}")
    if not blocks:
        return {"block": "", "keys": [], "label": ""}
    head = ("[근거 자료 — 앱이 강의자료에서 미리 찾아 둔 부분. 이걸 근거로 답하고, 출처는 괄호 안 표기 그대로 단다. "
            "여기 없는 내용이 필요할 때만 texts/에서 더 찾는다. 수식이 빠지거나 깨진 쪽이면 render.py로 그 쪽을 본다.]")
    return {"block": head + "\n" + "\n\n".join(blocks), "keys": keys, "label": "자료 미리 찾음: " + ", ".join(labels)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    r = build(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
    print(r["label"] or "(못 찾음)", f"{len(r['block'])}자", "\n", r["block"], sep="\n")
