"""스튜디오: 정리 자료 종류·프롬프트·저장.

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import re
import time
from pathlib import Path

from srv_core import ROOT
from srv_quiz import pool_text, style_info

# ───────────────────────── 스튜디오 (정리 자료 만들기) ─────────────────────────
STUDIO = ROOT / "studio"
DOC_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "markdown": {"type": "string"}},
    "required": ["title", "markdown"],
}
STUDIO_TYPES = {
    "summary": ("시험대비 요약", """시험 직전에 보는 **요약 노트**를 만든다.
- 강의(파일) 순서대로 `## 강의/주차 제목` 섹션을 만들고, 각 섹션에 핵심 개념 3~7개를 bullet로. 개념마다 1~2문장 설명.
- 꼭 외워야 할 것은 ⭐, 학생들이 자주 틀리거나 헷갈리는 포인트는 ⚠ 로 표시.
- 비교가 필요한 개념(A vs B)은 작은 표로.
- 마지막에 `## 시험 전 체크리스트`: "□ ~를 설명할 수 있다" 형식으로 10~20개."""),
    "formulas": ("핵심 공식표", """**공식 정리표**를 만든다.
- 주제별 `## 소제목` 아래에 표: `| 공식 | 의미 · 언제 쓰나 | 조건 · 주의 | 출처 |`
- 공식은 LaTeX `$...$`. `(🖼 ...)` 표시가 있는 쪽의 수식은 반드시 render.py로 원본을 보고 옮긴다. 확인 못 한 수식은 넣지 않는다.
- 공식 사이의 관계(예: A에서 B 유도)가 중요하면 표 아래에 한두 줄로.
- 마지막에 `## 헷갈리기 쉬운 공식` (비슷하게 생긴 공식 비교)."""),
    "patterns": ("기출 유형 분석", """**출제 유형 분석**을 만든다.
- 근거 자료: 파일명에 solution·해설·답안·모의고사·문제지·기출·퀴즈가 있는 파일. 이 시험 자료는 문제 형식이 중요하니 요약본 대신 원문을 읽는다 (강의자료 쪽은 요약본으로 충분).
- `## 유형별 정리` 표: `| 유형 | 나온 횟수 | 대표 문제(요약) | 관련 강의 | 출처 |`
- `## 자주 나오는 함정`: 오답을 유도하는 포인트와 피하는 법.
- `## 배점·난이도 경향` (자료에 있을 때만).
- `## 대비 전략`: 유형별로 무엇을 연습해야 하는지, 우선순위 순서로.
- 이런 파일이 없으면 그 사실을 맨 위에 밝히고, 강의에서 강조된 부분(반복, '중요', 예제) 기준으로 예상 포인트를 정리한다."""),
    "glossary": ("용어집", """**용어집**을 만든다.
- 강의 순서대로 `## 강의 제목` 섹션, 각 섹션에 표: `| 용어 | 영어 | 한 줄 정의 | 출처 |`
- 영어 강의면 한국어 번역 용어를, 한국어 강의면 영어 원어를 함께.
- 마지막에 `## 헷갈리는 용어 비교`: 비슷한 용어 쌍을 표로 (차이점 한 줄)."""),
    "intro": ("입문 가이드", """이 과목을 **처음 듣는 사람**을 위한 입문 가이드를 만든다. 시험 요약이 아니라 "처음 읽어도 흐름이 잡히는" 설명서다.
- 맨 앞 `## 이 과목은 무엇을 배우나`: 과목 전체가 풀려는 질문을 3~5줄로, 강의들이 어떤 순서로 이어지는지 한 문단으로. 강의 간 연결은 mermaid 흐름도로 한 장.
- `## 미리 알고 가면 좋은 것`: 자료가 당연하게 쓰는 선수 개념(수학·용어 등)을 짧게. 자료에 설명이 없으면 "(강의자료 외 보충)" 표시.
- 강의(파일) 순서대로 `## 강의 제목` 섹션. 각 섹션은 이 순서로:
  1. **이 강의의 질문**: 왜 이걸 배우는지, 앞 강의에서 무엇이 부족해서 나왔는지 1~2문장.
  2. **핵심 개념**: 3~6개, 개념마다 `### 개념 이름` 소제목. 각 개념은
     - 소제목 바로 아래 `> **한 줄 요약:** …` (그 개념을 한 문장으로. 이것만 읽어도 뜻이 잡히게)
     - ① 쉬운 말로 직관 → ② 강의자료의 정확한 정의·수식 → ③ 자료에 있는 예제로 한 번 따라가기. 순서를 지킨다.
  3. 새 용어는 처음 나올 때 **굵게** + 영어 병기 + 한 줄 뜻. 한 번 설명한 용어는 다시 풀지 않는다.
  4. 수식은 각 기호가 무엇인지 식 바로 아래에 풀어 쓰고, 식이 말하는 바를 한 문장으로.
  5. **처음 배울 때 흔한 오해** ⚠: 1~2개 (자료에서 강조·주의한 부분 위주).
  6. **스스로 확인**: 질문 2~3개 (답은 문서 맨 끝 `## 확인 질문 답`에 모은다). 공통 규칙의 "확인 질문 쓰지 않기"는 학생에게 되묻는 말을 뜻하니, 문서 내용인 이 질문은 넣는다.
- **그림을 적극적으로 쓴다** (공통 규칙의 "절당 1개" 제한보다 이 기준이 우선):
  - 강의 섹션마다 최소 1개, 많으면 2~3개. 단, 모든 개념에 넣지는 않는다. 구조·흐름·단계·비교·그래프·회로처럼 글만으로는 머릿속에 그려야 하는 개념에만 넣는다. 정의·용어 설명에는 넣지 않는다.
  - 우선순위: ① 강의자료에 그 그림이 있으면 원본 쪽 `[[원본: 파일.pdf p.N | 무엇을 볼지]]` (목차의 🖼 쪽을 먼저 살핀다) → ② 원본에 없거나 원본이 복잡하면 mermaid로 직접 그린다 (흐름도·상태도·계층도·순서도). 직접 그린 그림은 자료 내용만으로 그린다.
  - 그림 바로 아래에 "그림에서 볼 것" 한두 줄 (어디를 보고 무엇을 이해하면 되는지).
- 비유는 이해에 꼭 도움이 될 때만, 개념당 최대 하나, "(강의자료 외 보충)" 표시. 비유가 정의를 대신하지 않게 한다.
- 시험 팁·⭐ 외울 것·체크리스트는 넣지 않는다 (그건 시험대비 요약의 몫).
- 마지막 `## 전체 흐름 다시 보기`: 강의별로 한 줄씩, "A를 배워서 → B가 가능해지고 → C로 확장" 식으로 이어서."""),
}


def patterns_base(subject: str) -> str:
    """기출 유형 분석이 퀴즈 탭의 시험 스타일 분석(data/styles)과 찝어준 문제를 바탕으로 하게 한다"""
    info = style_info(subject)
    parts = []
    if info["notice"]:
        parts.append(f"""### iClass 공지에서 나온 이번 시험 정보 (교수님 공지 — 범위·문제 유형은 이걸 따른다)
{info["notice"]}
- 문서 맨 앞 `## 이번 시험`에 위 정보(날짜·범위·유형·조건)를 짧게 적고 출처는 「iClass 공지 제목」으로 단다. 유형별 정리·대비 전략은 공지의 범위와 문제 유형에 맞춘다.
- 범위가 주차로만 적혀 있으면 `data/syllabus/{subject}.md`의 주차별 계획(강의계획서)에서 그 주의 주제를 보고 강의 파일을 고른다.""")
    if info["picks"]:
        parts.append(f"""### 교수님이 찝어준 문제 (학생이 적은 것 — 이 과목은 이 문제들만 시험에 나온다)
{info["picks"]}
- 문서 전체를 이 문제들 중심으로 쓴다. `## 유형별 정리` 앞에 `## 찝어준 문제` 표를 둔다: `| 문제 | 위치 | 주제 | 풀 때 필요한 개념·공식 | 예상 변형 | 출처 |` (지정 문제 전부, 원본에서 문제와 풀이를 직접 읽고 쓴다).
- `## 대비 전략`도 지정 문제별로 쓴다. 지정 문제와 관계없는 유형은 짧게만.""")
    if info["guide"] and not info["stale"]:
        parts.append(f"""### 이미 분석된 시험 스타일 ({info["analyzed"]}, 퀴즈 탭에서 분석한 것)
{info["guide"]}

### 문제 지도 (★ = 시험에 뽑힌 문제)
{pool_text(info["pool"])}
- 위 분석을 **바탕으로** 문서를 만든다. 파일을 처음부터 다시 훑지 말고, 문제 지도의 위치로 필요한 쪽만 원본에서 읽어 확인한다. 출처는 문제 지도의 원본 파일명·쪽으로 단다 (분석 내용 자체를 출처로 쓰지 않는다).
- 원본과 분석이 다르면 원본을 따른다.""")
    elif info["analyzable"]:
        parts.append("### 시험 스타일 분석\n아직 퀴즈 탭의 시험 스타일 분석이 없거나 자료가 바뀌어 오래됐다. 위 근거 자료와 찝어준 문제로 직접 분석한다.")
    return ("\n\n## 바탕 자료\n" + "\n\n".join(parts)) if parts else ""


def studio_prompt(subject: str, kind: str, scope: str, custom: str) -> str:
    if kind == "custom":
        task = f"아래 요청대로 정리 자료를 만든다.\n요청: {custom}"
    else:
        task = STUDIO_TYPES[kind][1]
    if kind == "patterns":
        task += patterns_base(subject)
    return f"""[스튜디오 — 정리 자료 만들기, 결과는 JSON(title, markdown)으로만]
과목: {subject} / 범위: {scope or "전체"}

{task}

공통 규칙:
- **토큰 절약 — 읽는 순서:** ① `cache/목차/{subject}.md`로 범위에 맞는 파일·쪽을 고른다 → ② 그 파일들의 요약본을 `python tools/digest.py "texts/{subject}/A.md" "texts/{subject}/B.md"`로 한 번에 받는다 (Bash timeout 600000. 처음엔 만드느라 걸리고 다음부턴 바로 나온다) → ③ 요약본으로 부족한 곳(수식 원문, 정확한 정의·표·예제)만 원문 texts를 **그 쪽만** Read(offset/limit)로 읽는다. 원문 파일을 통째로 Read하지 않는다. (digest.py 실행이 거부되면 요약본 없이 ①의 쪽만 골라 읽는다)
- 범위에 해당하는 파일은 빠짐없이 다루고, 자료 내용만으로 만든다. 자료에 없는 내용은 넣지 않는다 (꼭 필요하면 "(강의자료 외 보충)" 표시).
- 핵심 문장·표의 행마다 출처를 단다. 형식: `(Lecture05_TFIDF_Part1.pdf p.12)`, `(보고서.docx part 4)`, `(2강.pptx slide 3)`.
- 수식은 LaTeX(`$...$`, 따로 보일 식은 `$$...$$`).
- 그림: `.claude/skills/figure/SKILL.md`를 먼저 Read하고 그 기준을 따른다. 절마다 핵심 개념이 구조·흐름·그래프·회로처럼 글로는 머릿속에 그려야 하는 것일 때만 넣는다 (원본 쪽 `[[원본: 파일.pdf p.N | 설명]]` 우선, 없으면 mermaid). 문서 전체에 많아야 절당 1개.
- markdown은 바로 인쇄해도 될 완성본으로: 맨 위에 `#` 제목 없이 `##`부터 시작. 인사말, "확인할게요" 같은 진행 멘트, 확인 질문, 카드 저장 제안은 쓰지 않는다.
- title: 짧게, 예) "{subject} {STUDIO_TYPES[kind][0] if kind in STUDIO_TYPES else "정리"} ({scope or "전체"})"."""


def studio_list(subject: str | None) -> list[dict]:
    docs = []
    if not STUDIO.exists():
        return docs
    for f in STUDIO.glob("*/*.md"):
        if subject and f.parent.name != subject:
            continue
        meta = {"title": f.stem, "type": "custom", "scope": "", "created": ""}
        head = f.read_text(encoding="utf-8").split("\n---\n", 1)[0]
        for line in head.splitlines()[1:]:
            k, _, v = line.partition(": ")
            if k in meta:
                meta[k] = v
        docs.append({**meta, "subject": f.parent.name, "path": f.relative_to(STUDIO).as_posix()})
    return sorted(docs, key=lambda d: d["created"], reverse=True)


def studio_path(rel: str) -> Path:
    p = (STUDIO / rel).resolve()
    if not p.is_relative_to(STUDIO.resolve()) or p.suffix != ".md" or not p.is_file():
        raise ValueError(f"자료를 찾을 수 없어요: {rel}")
    return p


def studio_rename(rel: str, title: str) -> str:
    """정리 자료 제목만 바꾼다 (머리말 title 줄). 본문·파일 이름은 그대로"""
    p = studio_path(rel)
    title = re.sub(r"\s+", " ", title).strip()[:80]
    if not title:
        raise ValueError("제목을 적어주세요")
    text = p.read_text(encoding="utf-8")
    head, sep, body = text.partition("\n---\n")
    if not sep or not head.startswith("---"):
        raise ValueError(f"자료 머리말을 읽을 수 없어요: {rel}")
    lines = [ln for ln in head.splitlines() if not ln.startswith("title: ")]
    lines.insert(1, f"title: {title}")
    p.write_text("\n".join(lines) + sep + body, encoding="utf-8")
    return title


def studio_save(subject: str, kind: str, scope: str, title: str, markdown: str) -> str:
    folder = STUDIO / subject
    folder.mkdir(parents=True, exist_ok=True)
    now = time.localtime()
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S', now)}_{kind}.md"
    one_line = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    path.write_text(f"---\ntitle: {one_line(title)}\ntype: {kind}\nscope: {one_line(scope)}\n"
                    f"created: {time.strftime('%Y-%m-%d %H:%M', now)}\n---\n{markdown.strip()}\n", encoding="utf-8")
    return path.relative_to(STUDIO).as_posix()
