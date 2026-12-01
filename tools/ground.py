"""질문 창 「요약본 길잡이」: AI를 부르기 전에 앱이 근거 쪽을 미리 찾아 질문에 붙인다 (AI 호출 없음).

AI가 직접 Grep·Read를 하면 도구를 쓸 때마다 대화 전체(약 2만 토큰)를 다시 읽는다.
앱이 먼저 찾아 넣으면 대부분 한 번에 답한다 → 근거는 정확해지고 토큰은 조금만 는다.

순서:
1. 쪽 정하기 — 드래그한 부분의 출처(「파일.pdf p.N」)가 있으면 그 쪽. 없으면 요약본 덩어리를 키워드로 골라 그 쪽.
2. 흐름 — 요약본(cache/digests)에서 그 쪽이 든 `### p.A–B` 덩어리(+앞뒤 제목): 강의 흐름에서 어디쯤인지
3. 근거 — 원문(texts)에서 그 쪽 + 앞뒤 쪽만, 합쳐 BUDGET자 안에서
요약본이 없거나 오래된 파일은 2를 건너뛰고(키워드 찾기는 원문 쪽으로) 원문만 쓴다.
이어 묻기(새로 드래그하지 않은 질문)는 대화에 이미 붙인 쪽이 기준: 다른 주제로 넘어간 게 분명할 때만 새로 찾는다.
그림 — 질문이 그림·파형·기호를 다루면 그 쪽 원본을 PNG로 미리 그려 두고 먼저 보라고 붙인다 (보지 않은 그림을 추측하지 않게).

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
STAY_RATIO = 0.8       # 이어 묻기: 기준 쪽 점수가 가장 맞는 쪽의 이만큼은 되면 기준 쪽에 머문다
MAX_FIGS = 2           # 한 번에 미리 그려 붙이는 원본 쪽 그림 수 (이미지는 토큰이 크다)
# 그림을 봐야 답할 수 있는 질문: 그림·파형·기호(t_su 같은 아래첨자)·「p.39 보면」
FIG_Q = re.compile(r"그림|파형|도식|다이어그램|회로도|그래프|화살표|기호|타이밍|구간|figure|diagram|waveform|graph|timing"
                   r"|(?<![A-Za-z])[A-Za-z]_\{?[A-Za-z0-9]|(?:p|pp)\.?\s*\d+\s*(?:을|를|에서)?\s*보", re.I)
PAGE_ASK = re.compile(r"(?<![A-Za-z])(?:p|pp|slide|part)\.?\s*(\d+)|(\d+)\s*쪽", re.I)  # 질문에 쪽을 직접 적음
COVER = re.compile(r"표지|목차|강의\s*소개|^\s*(?:cover|outline|contents|table of contents)\s*(?:🖼|⭐)?\s*$", re.I)  # 영어는 그 말만 있는 제목
# 넓은 요청 (「베이즈 정리」·「전체 확률의 법칙」은 개념이라 걸리지 않게 「정리해」·「전체 흐름」처럼 요청 모양만)
BROAD = re.compile(r"정리\s*(?:해|좀|부탁|하자)|요약|전체\s*(?:흐름|내용|정리|범위)|흐름|목차|범위|훑어|퀴즈|문제\s*(?:내|만들)|복습")
ANSWER_FILE = re.compile(r"solution|정답|해설|해답|답안", re.I)  # 푸는 중엔 근거로 쓰지 않는다 (정답이 보이니까)

CITE = re.compile(r"^(.+?)\.(?:pdf|pptx|docx|md)\b\s*[,，]?\s*(?:(?:p|pp|slide|part)\.?\s*(\d+)|(\d+)\s*쪽)?", re.I)
PAGE_HEAD = re.compile(r"^## \[(p\.|slide |part )(\d+)\]", re.M)
CHUNK_HEAD = re.compile(r"^###\s*(?:p|pp|slide|part)\.?\s*(\d+)(?:\s*[–\-~]\s*(\d+))?\s*(.*)$", re.M)
JOSA = re.compile(r"(?<=[가-힣])(?:으로|에서|이란|이랑|하는|하면|해서|해줘|한다|했어|이야|이에요|인가|이다|로|의|은|는|이|가|을|를|에|와|과|란|도|만)$")
JOSA_END = re.compile(r"(?:하에|하는|에서|으로|의|를|을|는|은)$")  # 동의어 쌍의 한글 쪽이 문장 조각이면 버린다 (「가정하에 (a)」)
# 「D 플립플롭」(영문 한 글자 + 띄운 한글)·「z-변환」·「JK」·「카르노맵」
WORD = re.compile(r"(?<![A-Za-z])[A-Za-z]\s+[가-힣]{2,}|[A-Za-z]-?[가-힣]{2,}|[A-Za-z][A-Za-z0-9\-]{1,}|[가-힣]{2,}")
LETTER_KO = re.compile(r"([a-z])([가-힣]{2,})")  # 묶은 「d플립플롭」 → 글자 d + 한글 플립플롭
SYN_STOP = {"rad", "hz", "khz", "mhz", "db", "sec", "ms", "bit", "bits", "sample", "samples", "radsample", "단위", "예"}  # 괄호 속 단위
STOP = set("""설명 설명해줘 알려줘 알려주세요 어케 어떻게 이건 이거 이게 그럼 그러면 뭐야 뭔가 무엇 왜 그런지 예시 들어줘
쉽게 시험엔 시험에 나와 나오는 구해 구하는 부분 이부분 맞아 맞는 틀려 정확하게 그리고 그래서 하는 있는 없는 정의 의미
the and for with this that what how why is of to in on an or it be do as at by we vs""".split())
GENERIC = set("법칙 정리 공식 성질 원리 개념 조건 과정 방법 차이 관계 예제 문제 계산 종류 특징 장점 단점 이유".split())
DEFINE = re.compile(r"뭐야|뭔가요|뭐예요|무엇|란\b|이란|정의|뜻|의미|what\s+is", re.I)  # 정의를 묻는 질문
# 동의어 쌍: 「카르노 맵(K-map)」·「aliasing(에일리어싱)」·「Flip-Flop (FF)」
SYN_KO_EN = re.compile(r"([가-힣]{2,10}(?:\s[가-힣]{1,8})?)\s*\(([A-Za-z][A-Za-z\-]*(?:\s[A-Za-z\-]+){0,3})\)")
SYN_EN_KO = re.compile(r"([A-Za-z][A-Za-z\-]*(?:\s[A-Za-z\-]+){0,3})\s*\(([가-힣]{2,10}(?:\s[가-힣]{1,8})?)\)")
SYN_ABBR = re.compile(r"([A-Za-z][A-Za-z\-]*(?:\s[A-Za-z\-]+){1,3})\s*\(([A-Z]{2,5})\)")
# 자료에 「한글(영어)」로 안 적혀 있기 쉬운 흔한 외래어·교과서 줄임말 (영어 자료는 영어로만 적혀 있어서). 비교는 공백·하이픈 뺀 소문자
LOANWORDS = {
    "전체확률": {"전확률", "totalprobability"}, "전체기댓값": {"totalexpectation"}, "최대우도": {"mle", "maximumlikelihood"},
    "중심극한정리": {"clt", "centrallimittheorem"}, "큰수의법칙": {"대수의법칙", "lln", "lawoflargenumbers"},
    "그레이": {"gray"}, "드모르간": {"demorgan"}, "전가산기": {"fulladder"}, "반가산기": {"halfadder"},
    "가산기": {"adder"}, "패리티": {"parity"}, "비교기": {"comparator"}, "시프트레지스터": {"shiftregister"},
    "플립플롭": {"flipflop", "ff"}, "래치": {"latch"}, "레지스터": {"register"}, "카운터": {"counter"},
    "디코더": {"decoder"}, "인코더": {"encoder"}, "멀티플렉서": {"multiplexer", "mux"}, "디멀티플렉서": {"demultiplexer", "demux"},
    "카르노맵": {"kmap", "karnaugh"}, "클럭": {"clock"}, "게이트": {"gate"}, "필터": {"filter"}, "샘플링": {"sampling"},
    "컨볼루션": {"convolution"}, "임펄스": {"impulse"}, "스펙트럼": {"spectrum"}, "임베딩": {"embedding"},
    "해밍": {"hamming"}, "해닝": {"hanning", "hann"}, "블랙맨": {"blackman"}, "버터워스": {"butterworth"},
    "체비셰프": {"chebyshev"}, "어텐션": {"attention"}, "트랜스포머": {"transformer"}, "토큰": {"token"}, "베이즈": {"bayes"}, "가우시안": {"gaussian"},
}
_chunk_cache: dict = {}  # (요약본, 요약본 시각, 원문 시각) → 덩어리들
_syn_cache: dict = {}  # 과목 동의어표 (자료 파일 수·수정 시각이 같으면 다시 안 뽑는다)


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
    """요약본의 `### p.A–B 제목` 덩어리들. 요약본이 없거나 원문과 쪽이 안 맞으면 빈 목록.
    원문보다 오래된 요약본도 쪽 번호가 모두 원문에 있으면 쓴다: 다시 추출하거나 OneDrive가 옮기면 수정 시각만 바뀌고
    쪽 번호(PDF 쪽)는 그대로다. 요약본은 위치 찾기·흐름에만 쓰고 근거 글은 언제나 지금 원문에서 꺼낸다"""
    dg = DIGESTS / md.relative_to(TEXTS)
    if not dg.exists():
        return []
    key = (dg, dg.stat().st_mtime, md.stat().st_mtime)  # 질문마다 요약본·원문을 다시 읽지 않게
    if key not in _chunk_cache:
        _chunk_cache[key] = _read_chunks(md, dg)
    return _chunk_cache[key]


def _read_chunks(md: Path, dg: Path) -> list[dict]:
    text = dg.read_text(encoding="utf-8", errors="replace")
    heads = list(CHUNK_HEAD.finditer(text))
    out = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        a = int(h.group(1))
        out.append({"a": a, "b": int(h.group(2) or a), "title": h.group(3).strip(), "body": text[h.end():end].strip()})
    if out and dg.stat().st_mtime < md.stat().st_mtime:
        pages = _pages(md)[1]
        if any(c["a"] not in pages or c["b"] not in pages for c in out):
            return []  # 원문 쪽이 바뀜 → 이 요약본은 못 믿는다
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


def _flat(s: str) -> str:
    """덩어리 비교용: 공백·하이픈을 지우고 소문자 (「창함수」 = 「창 함수」, 「K-map」 = 「K map」)"""
    return re.sub(r"[\s\-]+", "", s).lower()


def _raw(s: str) -> str:
    """짧은 영어 약어 비교용: 소문자, 하이픈만 지움 (「J-K」 = 「jk」, 단어 경계는 남긴다)"""
    return s.lower().replace("-", "")


def _synonyms(files: list[Path]) -> dict[str, set[str]]:
    """과목 자료에서 「한글(영어)」·「영어(한글)」·「영어 이름(약어)」 쌍을 뽑은 동의어표 (자료가 바뀌면 다시)"""
    srcs = list(files)
    for md in files:  # 요약본은 _chunks가 쓰는 것만 (쪽이 원문과 맞는 것)
        dg = DIGESTS / md.relative_to(TEXTS)
        if dg.exists() and (dg.stat().st_mtime >= md.stat().st_mtime or _chunks(md)):
            srcs.append(dg)
    key = tuple(sorted(map(str, files)))  # 과목마다 따로 (과목을 번갈아 물어도 다시 안 뽑게)
    stamp = max((s.stat().st_mtime for s in srcs), default=0), len(srcs)
    hit = _syn_cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    table: dict[str, set[str]] = {k: set(v) for k, v in LOANWORDS.items()}
    for k, vs in LOANWORDS.items():
        for v in vs:
            table.setdefault(v, set()).add(k)
    for src in srcs:
        text = src.read_text(encoding="utf-8", errors="replace")
        for pat, ko_first in ((SYN_KO_EN, True), (SYN_EN_KO, False), (SYN_ABBR, True)):
            for m in pat.finditer(text):
                a, b = _flat(m.group(1)), _flat(m.group(2))
                if a == b or min(len(a), len(b)) < 2 or {a, b} & SYN_STOP or ko_first and JOSA_END.search(a):
                    continue
                table.setdefault(a, set()).add(b)
                table.setdefault(b, set()).add(a)
    _syn_cache[key] = (stamp, table)
    return table


def _words(text: str, syn: dict[str, set[str]] | None = None) -> list[str]:
    """질문의 말들 (나온 순서, 조사 떼고, 공백·하이픈 빼고, 겹침·STOP 빼고).
    떼기 전 말이 동의어표에 있으면 그대로 (「그레이」의 「이」는 조사가 아니다)"""
    out = []
    for raw in WORD.findall(text or ""):
        w = _flat(raw) if _flat(raw) in (syn or {}) else _flat(JOSA.sub("", raw))
        if len(w) >= 2 and w not in STOP and w not in out:
            out.append(w)
    return out


def _group(w: str, syn: dict[str, set[str]], grams: bool = True, weight: float = 1.0) -> dict[str, float]:
    """한 말의 묶음 {표기: 무게}: 말(1) + 자료에서 뽑은 동의어(0.8) + 한글 3자↑의 2글자 조각(0.5, 띄어쓰기 빠진 PDF용)
    「d플립플롭」처럼 글자+한글이면 글자에 한글의 동의어를 붙인 표기(dff·dflipflop)도 말과 같은 무게로.
    weight: 묶음 전체에 곱함 (구절에 든 낱말은 0.5)"""
    g = _group_forms(w, syn, grams)
    return {t: v * weight for t, v in g.items()}


def _group_forms(w: str, syn: dict[str, set[str]], grams: bool) -> dict[str, float]:
    g = {w: 1.0}
    m = LETTER_KO.fullmatch(w)
    for s in syn.get(m.group(2), ()) if m else ():
        g.setdefault(m.group(1) + s, 1.0)
    for s in syn.get(w, ()):
        g.setdefault(s, 0.8)
    if grams and re.fullmatch(r"[가-힣]{3,}", w):
        for i in range(len(w) - 1):
            if w[i:i + 2] not in STOP:
                g.setdefault(w[i:i + 2], 0.5)
    return g


def _terms(question: str, units: list[dict], syn: dict[str, set[str]] | None = None) -> list[dict[str, float]]:
    """질문 → 개념 묶음들 (덩어리마다 묶음에서 가장 잘 맞는 표기 하나만 센다).
    - 이웃한 두 말을 붙인 구절: 동의어표에 있거나 자료에 그대로 나오는 것만 (「전체 확률의 법칙」 → 전체확률 = 전확률,
      「선형 위상」 → 선형위상). 구절에 든 낱말은 배경이라 0.5배 (낱말이 따로 점수를 다 가져가면 「전체기댓값 법칙」이 이긴다)
    - 「D 플립플롭」은 글자+한글 묶음과 한글(플립플롭) 묶음 둘 다"""
    syn = syn or {}
    words = _words(question, syn)
    words += [m.group(2) for w in words if (m := LETTER_KO.fullmatch(w)) and m.group(2) not in words]
    phrases, inside = [], set()
    for a, b in zip(words, words[1:], strict=False):  # 이웃한 두 말 (길이가 하나 짧은 게 맞다)
        pair = a + b  # 본문 한 곳에 우연히 붙어 나온 말(「2의 보수 뺄셈으로」)은 구절로 안 본다
        if pair in syn or any(pair in u["ft"] for u in units) or sum(pair in u["fb"] for u in units) >= 2:
            phrases.append(_group(pair, syn, grams=False))
            inside |= {a, b}
    # 「~의 법칙」「~ 정리」처럼 개념 이름 뒤에 붙는 일반 명사도 배경 (다른 말이 있을 때)
    generic = {w for w in words if w in GENERIC} if len(words) > 1 else set()
    return phrases + [_group(w, syn, weight=0.5 if w in inside | generic else 1.0) for w in words]


def _matcher(t: str):
    """말 t가 (공백 지운 글, 하이픈 지운 글)에 있는지. 2~3글자 영어(JK·FF·ROC)는 단어 경계로 (offset 속 ff X)
    — 공백 지운 글에서도 본다 (「클럭 D FF」 → 「클럭dff」 속 dff는 앞뒤가 한글이라 경계)"""
    if re.fullmatch(r"[a-z0-9]{2,3}", t):
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])")
        return lambda flat, raw: bool(pat.search(raw) or pat.search(flat))
    return lambda flat, raw: t in flat


def _units(files: list[Path]) -> list[dict]:
    """찾을 단위: 요약본 덩어리 (표지·목차는 제목에 강의 이름이 다 있어서 뺌), 요약본이 없으면 원문 쪽"""
    out = []
    for md in files:
        got = [{"md": md, "a": c["a"], "b": c["b"], "title": c["title"], "body": c["body"]}
               for c in _chunks(md) if not COVER.search(c["title"])]
        out += got or [{"md": md, "a": k, "b": k, "title": "", "body": t[:3000]} for k, t in _pages(md)[1].items()]
    for u in out:
        u.update(ft=_flat(u["title"]), fb=_flat(u["body"]), rt=_raw(u["title"]), rb=_raw(u["body"]),
                 fs=_flat(u["md"].stem), rs=_raw(u["md"].stem))
        u["tlen"] = len(re.sub(r"[^\w가-힣]", "", u["ft"])) or 1
    return out


def _weigh(groups: list[dict[str, float]], units: list[dict], head: str = "") -> list[list[tuple[str, float, list]]]:
    """표기마다 (표기, IDF × 무게, 덩어리별 (제목에 있나, 본문에 있나)). 어디에도 없는 표기는 뺀다
    동의어·조각은 원래 말보다 점수를 못 받는다 (드문 엉터리 쌍 「FIR(계수 자체)」이 점수를 가져가지 않게).
    head: 정의 질문에서 묻는 대상 말 (「z변환 ROC가 뭐야」 → roc) — 그 묶음은 2배, 나머지(배경 말)는 0.5배"""
    n = len(units) + 1
    out = []
    if head not in {next(iter(g)) for g in groups}:
        head = ""  # 대상 말이 묶음에 없으면(STOP·한 글자) 배경 0.5배도 안 한다 (모두 작아져 아무것도 안 붙던 것)
    for g in groups:
        forms, cap = [], None
        for t, wt in g.items():  # 첫 표기가 원래 말
            has = _matcher(t)
            stem = {}  # 파일 이름은 파일마다 한 번만 본다
            hits = [(has(u["ft"], u["rt"]), has(u["fb"], u["rb"]),
                     stem.setdefault(u["md"], has(u["fs"], u["rs"]))) for u in units]
            df = sum(1 for ht, hb, _ in hits if ht or hb)
            v = math.log(n / df) * wt if df else 0.0
            if cap is None:
                cap = v or math.inf
            if df:
                focus = 1.0 if not head else 2.0 if next(iter(g)) == head else 0.5
                forms.append((t, min(v, cap) * focus, hits))
        out.append(forms)
    return out


def _unit_score(i: int, u: dict, weighed: list, cover_k: float) -> float:
    """덩어리 하나의 점수 = Σ 묶음별 최고점(IDF × 무게 × 제목 2·본문 1·파일 이름 0.5) + 제목 덮음 가산 + ⭐
    파일 이름: 「창 함수」 덩어리엔 「FIR 필터 설계」라는 말이 없어도 강의 제목(11주차 - FIR 필터 설계)엔 있다"""
    s, covered, title_best = 0.0, 0, 0.0
    for forms in weighed:
        best, best_t, in_title = 0.0, "", False
        for t, v, hits in forms:
            ht, hb, hs = hits[i]
            val = v * (2.0 if ht else 1.0) if ht or hb else v * 0.5 if hs else 0.0
            if val > best:
                best, best_t, in_title = val, t, ht
        s += best
        if in_title:
            covered += len(best_t)
            title_best = max(title_best, best / 2)
    # 제목이 질문 말로 꽉 찰수록 그 개념을 다루는 덩어리 (「ROC가 뭐야」 → 제목이 「ROC」인 덩어리)
    s += cover_k * min(1.0, covered / u["tlen"]) * title_best if s and u["ft"] else 0.0
    return s + (0.3 if "⭐" in u["body"] else 0.0)


def _define_head(before: str, units: list[dict], groups: list[dict[str, float]]) -> str:
    """정의 질문의 대상 말 = 「뭐야」 바로 앞 말 (조사 떼고). 그 앞 말과 붙인 말이 자료에 있으면 합성어로 본다
    (「선형 위상이 뭐야」 → 선형위상, 「z변환 ROC가 뭐야」 → 자료에 「z변환roc」가 없으니 roc). 합성어는 groups 맨 앞에 넣는다"""
    words = [_flat(JOSA.sub("", w)) for w in WORD.findall(before)]
    if not words:
        return ""
    if len(words) >= 2:
        pair = words[-2] + words[-1]
        if any(next(iter(g)) == pair for g in groups):  # 이미 구절 묶음으로 들어감 (_terms)
            return pair
        if any(pair in u["ft"] or pair in u["fb"] for u in units):
            groups.insert(0, {pair: 1.0})
            return pair
    return words[-1]


def _scored(question: str, files: list[Path], syn_from: list[Path] | None = None) -> list[tuple[float, Path, int, int]]:
    """덩어리마다 (점수, 파일, 시작 쪽, 끝 쪽)"""
    units = _units(files)
    define = DEFINE.search(question)
    syn = _synonyms(syn_from or files)
    groups = _terms(question, units, syn)
    head = _define_head(question[:define.start()], units, groups) if define else ""
    weighed = _weigh(groups, units, head)
    cover_k = 2.0 if define else 1.0
    return [(_unit_score(i, u, weighed, cover_k), u["md"], u["a"], u["b"]) for i, u in enumerate(units)]


def search(question: str, files: list[Path], syn_from: list[Path] | None = None) -> tuple[Path, int, int] | None:
    """출처가 없을 때: 덩어리마다 점수를 매겨 가장 맞는 (파일, 시작 쪽, 끝 쪽). 기준 미만이면 None
    syn_from: 동의어를 뽑을 자료 (보통 과목 전체 — 찾는 범위를 좁혀도 동의어는 넓게)"""
    best = max(_scored(question, files, syn_from), key=lambda r: r[0], default=None)  # 같은 점수면 앞 덩어리
    return best[1:] if best and best[0] >= MIN_SCORE else None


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
    hit = search(words, _pool(files, refs, scope), list(files.values()))
    return [hit] if hit else []


def _pool(files: dict[str, Path], refs: list, scope: str) -> list[Path]:
    """키워드로 찾을 파일: 출처 파일 → 질문 창 범위 파일 → 과목 전체. 정답이 든 자료는 빼고 강의자료에서만"""
    pool = [refs[0][0]] if refs else [p for k, p in files.items() if k in _key(scope)] or list(files.values())
    return [p for p in pool if not ANSWER_FILE.search(p.stem)]


def _anchor(have: list[str]) -> dict[str, list[int]]:
    """이 대화에 이미 붙인 쪽 = 기준 쪽 {원본 이름: [쪽, …]} (붙인 순서, 그림 키 img:는 빼고)"""
    out: dict[str, list[int]] = {}
    for k in have:
        name, _, page = k.rpartition("|")
        if name and not name.startswith("img:") and page.isdigit():
            out.setdefault(name, []).append(int(page))
    return out


def _follow(subject: str, question: str, scope: str, anchor: dict[str, list[int]]) -> tuple[Path, int, int] | None:
    """이어 묻기(새로 드래그하지 않은 질문): 대화의 기준 쪽에 머물면 None, 다른 주제로 넘어갔으면 그 덩어리.
    질문 말 한두 개가 엉뚱한 쪽 제목에 걸려 근거가 튀던 것(「위치해야겠네」→「스위치 바운스」)을 막는다:
    기준 쪽(±1쪽) 점수가 가장 맞는 덩어리의 STAY_RATIO만큼만 돼도 머문다"""
    files = _file_index(subject)
    scored = _scored(question, _pool(files, [], scope), list(files.values()))
    top = max(scored, key=lambda r: r[0], default=None)
    if not top or top[0] < MIN_SCORE:
        return None
    near = lambda r: any(r[2] - 1 <= p <= r[3] + 1 for p in anchor.get(_source_name(r[1]), ()))  # noqa: E731
    here = max((r[0] for r in scored if near(r)), default=0.0)
    return None if near(top) or here >= STAY_RATIO * top[0] else top[1:]


def _focus_file(subject: str, scope: str, anchor: dict[str, list[int]]) -> Path | None:
    """「p.39 보면」처럼 쪽만 적은 질문이 가리키는 파일: 질문 창 범위 파일, 없으면 기준 쪽이 한 파일일 때 그 파일"""
    files = _file_index(subject)
    scoped = [p for k, p in files.items() if k in _key(scope)]
    if len(scoped) == 1:
        return scoped[0]
    named = [p for p in files.values() if _source_name(p) in anchor]
    if len(named) > 1:  # 정리 자료 범위 「… 입문 가이드 (Lecture 3)」: 강의 번호가 같은 파일
        want = _lecture_no(scope)
        named = [p for p in named if want and _lecture_no(p.stem) == want]
    return named[0] if len(named) == 1 else None


def _lecture_no(s: str) -> str:
    """「Lecture 3」「Lecture03」「Week7」「Chapter_05」「6주차」「3강」 → 강의 번호 (없으면 "")"""
    m = re.search(r"(?:lecture|week|chapter)[\s_]*0*(\d+)|0*(\d+)\s*(?:주차|강)", s, re.I)
    return (m.group(1) or m.group(2)) if m else ""


def _fig_pages(md: Path, pages: list[int], seen: set[str]) -> list[int]:
    """그림(🖼)이 있는 PDF 쪽 중 아직 안 붙인 것 (순서 그대로, 겹침 없이)"""
    name = _source_name(md)
    if not name.lower().endswith(".pdf"):
        return []
    body = _pages(md)[1]
    out: list[int] = []
    for p in pages:
        if p not in out and "🖼" in body.get(p, "") and f"img:{name}|{p}" not in seen:
            out.append(p)
    return out


def _page_match(question: str, md: Path, pages: list[int], subject: str) -> list[int]:
    """머무는 이어 묻기의 그림 후보: 기준 쪽 중 질문 말이 (원문 + 그 쪽 요약) 에 나오는 쪽만, 많이 나오는 순.
    그림 표시 줄(「🖼 그림/수식 이미지」)은 빼고 본다 (「그림」이라는 말이 모든 그림 쪽에 걸리지 않게)"""
    syn = _synonyms(list(_file_index(subject).values()))
    words = _words(question, syn)
    body, chunks = _pages(md)[1], _chunks(md)
    ranked = []
    for i, p in enumerate(pages):
        text = re.sub(r"^\(🖼.*$", "", body.get(p, ""), flags=re.M)
        text += "".join("\n" + c["title"] + "\n" + c["body"] for c in chunks if c["a"] <= p <= c["b"])
        flat, raw = _flat(text), _raw(text)
        n = sum(any(_matcher(f)(flat, raw) for f in _group(w, syn, grams=False)) for w in words)
        if n:
            ranked.append((-n, i, p))
    return [p for *_, p in sorted(ranked)]


def _render(md: Path, page: int) -> str:
    """원본 PDF 쪽 → PNG (render.py와 같은 캐시). 상대 경로, 실패하면 \"\""""
    try:
        import render  # pymupdf를 쓰는 건 그림이 필요할 때만
        out = render.render_page(ROOT / "materials" / md.relative_to(TEXTS).with_suffix(".pdf"), page)
    except Exception as exc:  # noqa: BLE001  그림은 보조: 못 그리면 AI가 직접 render.py를 쓰면 된다
        print("그림 그리기 실패:", exc, file=sys.stderr)
        return ""
    return out.relative_to(ROOT).as_posix() if out else ""


def _choose(subject: str, quote: str, question: str, cites: list[str], *, scope: str, solving: bool,
            anchor: dict[str, list[int]]) -> tuple[list, list[tuple[Path, int]]]:
    """(근거로 붙일 쪽들, 그림 후보 쪽들 — 앞일수록 먼저)"""
    words = f"{quote} {question}"
    asked = [int(m.group(1) or m.group(2)) for m in PAGE_ASK.finditer(question)]
    focus = _focus_file(subject, scope, anchor) if asked and not cites else None
    if focus:  # 「p.39 보면」: 그 쪽이 근거, 그림도 그 쪽
        refs = [(focus, p, None) for p in dict.fromkeys(asked) if p in _pages(focus)[1]][:MAX_REFS]
        return refs, [(focus, page) for _, page, _ in refs]
    if anchor and not quote and not cites:  # 이어 묻기: 기준 쪽에 머물거나, 다른 주제면 그 쪽으로
        hit = _follow(subject, words, scope, anchor)
        refs = [hit] if hit else []
    else:
        refs = pick_refs(subject, words, cites, scope, solving)
    if refs:  # 붙인 근거 쪽: 중심 → 앞뒤
        return refs, [(md, p) for md, page, end in refs
                      for p in ([page, *range(page + 1, end + 1)] if end else [page, page - 1, page + 1])]
    if asked:  # 쪽을 적었는데 어느 파일인지 모름 → 엉뚱한 그림을 그리지 않는다 (AI가 직접 찾는다)
        return [], []
    # 머무는 이어 묻기: 기준 쪽 중 질문이 가리키는 쪽만 (아무 쪽이나 그리면 엉뚱한 그림에 토큰만 쓴다)
    return [], [(md, p) for md in _file_index(subject).values() if _source_name(md) in anchor
                for p in _page_match(question, md, anchor[_source_name(md)], subject)]


def _figures(figs: list[tuple[Path, int]], seen: set[str], limit: int) -> list[tuple[str, str, int]]:
    """그림 후보에서 아직 안 붙인 그림 쪽을 limit장까지 그린다. [(PNG 경로, 원본 이름, 쪽)]"""
    out: list[tuple[str, str, int]] = []
    for md in dict.fromkeys(md for md, _ in figs):
        name = _source_name(md)
        for p in _fig_pages(md, [p for m, p in figs if m == md], seen)[:limit - len(out)]:
            path = _render(md, p)
            if path:
                out.append((path, name, p))
    return out


def build(subject: str, quote: str, question: str, cites: list[str], *, scope: str = "",
          solving: bool = False, have: list[str] | None = None, clip: bool = False) -> dict:
    """근거 꾸러미. {"block": 질문 앞에 붙일 글("" = 못 찾음), "keys": 넣은 「원본이름|쪽」·「img:원본이름|쪽」, "label": 화면 표시}
    have: 이 대화에서 이미 넣은 keys (같은 쪽을 다시 넣지 않고, 이어 묻기는 그 쪽에 머문다)
    clip: 학생이 출처 쪽에서 네모로 잡은 그림을 같이 보냈다 (그 쪽 그림은 이미 본 것으로)"""
    have_set = set(have or [])
    refs, figs = _choose(subject, quote, question, cites, scope=scope, solving=solving,
                         anchor=_anchor(have or []))  # 순서가 기준 쪽 순서라 set 말고 원래 목록
    blocks, keys, labels = [], [], []
    for md, page, end in refs:
        name = _source_name(md)
        if f"{name}|{page}" in have_set:
            continue
        text, used = _excerpt(md, page, BUDGET // len(refs), end)
        if not text:
            continue
        flow = _flow(md, page)
        blocks.append((f"· 흐름 (요약본):\n{flow}\n" if flow else "") + f"· 원문:\n{text}")
        keys += [f"{name}|{p}" for p in [page, *(p for p in used if p != page)]]  # 중심 쪽 먼저 (기준 쪽 순서)
        labels.append(f"{Path(name).stem[:24]} p.{used[0] if len(used) == 1 else f'{min(used)}–{max(used)}'}")
    if clip:  # 잡은 그림이 든 쪽은 그림을 이미 봤다
        keys += [f"img:{_source_name(md)}|{p}" for md, p in parse_cites(cites, _file_index(subject)) if p]
    drawn = _figures(figs, have_set | set(keys), MAX_FIGS if refs else 1) if FIG_Q.search(question) and not solving else []
    keys += [f"img:{name}|{p}" for _, name, p in drawn]  # 머무는 이어 묻기는 한 장만 (위 limit)
    parts = []
    if blocks:
        parts.append("[근거 자료 — 앱이 강의자료에서 미리 찾아 둔 부분. 이걸 근거로 답하고, 출처는 괄호 안 표기 그대로 단다. "
                     "여기 없는 내용이 필요할 때만 texts/에서 더 찾는다. 수식이 빠지거나 깨진 쪽이면 render.py로 그 쪽을 본다.]\n"
                     + "\n\n".join(blocks))
    if drawn:
        parts.append("[그림 — 질문이 그림·파형·기호를 다룬다. 앱이 원본 쪽을 그려 두었으니 답하기 전에 Read로 먼저 본다. "
                     "그림에 대한 말은 직접 본 것만 쓰고, 보지 않은 그림·자료에 없는 기준은 추측해서 단정하지 않는다 "
                     "(일반 지식으로 보충하면 그렇다고 밝히고 그 문장엔 쪽 출처를 달지 않는다).]\n"
                     + "\n".join(f"- `{path}` ({name} p.{p})" for path, name, p in drawn))
        labels.append("그림 " + ", ".join(f"p.{p}" for *_, p in drawn))
    if not parts:
        return {"block": "", "keys": keys, "label": ""}
    return {"block": "\n\n".join(parts), "keys": keys, "label": "자료 미리 찾음: " + ", ".join(labels)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    r = build(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
    print(r["label"] or "(못 찾음)", f"{len(r['block'])}자", "\n", r["block"], sep="\n")
