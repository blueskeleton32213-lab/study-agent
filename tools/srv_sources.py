"""출처 보기: 자료 파일 찾기·텍스트 구간·쪽 이미지.

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import re
from pathlib import Path

from srv_core import ALLOWED_EXT, MATERIALS, ROOT, TEXTS, run_tool

# ───────────────────────── 출처 보기 ─────────────────────────
CACHE_HD = ROOT / "cache" / "hd"
CLIPS = ROOT / "cache" / "clips"  # 원본 보기에서 영역을 잡아 질문한 부분 그림 (질문 창 AI가 Read로 본다)


def material_path(rel: str) -> Path:
    """materials/ 안의 파일만 허용.
    materials/가 정션·링크일 수도 있어서 resolve()하면 실제 경로가 달라지므로,
    검사는 실제 경로끼리 하고 돌려줄 땐 MATERIALS 기준 경로로 되돌린다 (relative_to(MATERIALS)가 깨지지 않게)."""
    real = MATERIALS.resolve()
    p = (MATERIALS / rel).resolve()
    if not p.is_relative_to(real) or not p.is_file() or p.suffix.lower() not in ALLOWED_EXT:
        raise ValueError(f"자료를 찾을 수 없어요: {rel}")
    return MATERIALS / p.relative_to(real)


def norm(s: str) -> str:
    return re.sub(r"[\s_\-]+", "", s).lower()


def find_source(name: str, subject: str | None) -> Path | None:
    """답변에 적힌 파일명(확장자가 .md여도 됨)을 실제 자료 파일로 찾는다. 같은 이름이면 현재 과목 우선."""
    stem = norm(Path(name).stem if Path(name).suffix.lower() in ALLOWED_EXT | {".md"} else name)
    hits = [f for f in MATERIALS.rglob("*") if f.suffix.lower() in ALLOWED_EXT and norm(f.stem) == stem]
    hits.sort(key=lambda f: f.parent.name != subject)
    return hits[0] if hits else None


def text_sections(src: Path) -> list[tuple[str, str]]:
    """texts/의 추출본을 ## [..] 머리말 단위로 나눈다 → [(머리말, 본문)]"""
    md = TEXTS / src.relative_to(MATERIALS).with_suffix(".md")
    if not md.exists():
        run_tool("extract.py", src.parent.name)
    if not md.exists():
        return []
    chunks = re.split(r"^## \[(.+?)\]\s*$", md.read_text(encoding="utf-8"), flags=re.M)
    return [(chunks[i], chunks[i + 1].strip()) for i in range(1, len(chunks) - 1, 2)]


def best_section(secs: list[tuple[str, str]], hint: str) -> int:
    """번호 없이 "3장 CDF 부분"처럼 적힌 출처 → 가장 알맞은 구간 번호(1부터).
    목차처럼 모든 단어가 다 들어 있는 구간에 끌려가지 않도록, 본문 등장 횟수보다 '제목에 있는지'를 크게 본다."""
    words = [w for w in re.split(r"[\s,.·()]+", hint) if len(w) >= 2 and w not in {"부분", "내용", "같은", "참고"}]
    if not words:
        return 1

    def in_title(w: str, t: str) -> bool:
        m = re.fullmatch(r"(\d+)장", w)  # "3장" ↔ "3.3 누적분포함수"
        return w.lower() in t.lower() or bool(m and re.match(rf"{m.group(1)}\.\d", t))

    scores = []
    for title, body in secs:
        title = re.sub(r"^(?:part|slide|p\.)\s*\d+\s*·?\s*", "", title)  # "part 106 · 3.3 누적분포함수" → "3.3 누적분포함수"
        s = 10 * sum(in_title(w, title) for w in words) + sum(w.lower() in body.lower() for w in words)
        if re.search(r"목록|목차|차례|요약$", title):
            s -= 5
        scores.append(s)
    return scores.index(max(scores)) + 1 if max(scores) > 0 else 1


def source_info(name: str, subject: str | None) -> dict:
    src = find_source(name, subject)
    if src is None:
        raise ValueError(f"자료 목록에 없는 파일이에요: {name}")
    rel = src.relative_to(MATERIALS).as_posix()
    if src.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(src) as doc:
            count = len(doc)
        return {"path": rel, "name": src.name, "kind": "pdf", "count": count}
    return {"path": rel, "name": src.name, "kind": src.suffix.lower()[1:], "count": len(text_sections(src))}


def clip_region(rel: str, page: int, rect: list[float]) -> dict:
    """원본 보기 PDF 쪽에서 잡은 영역(쪽 크기 대비 0~1 비율 [x0, y0, x1, y1])의 글자와 그림.
    글자는 PDF 글자층에서(스캔본이면 비어 있음), 그림은 수식·그래프도 볼 수 있게 PNG로 저장한다.
    돌려주는 값: text(최대 1500자), image(절대 경로, AI가 Read로 봄), png(화면 미리보기용 base64),
    keep(저장용 120dpi JPG 이름 — 질문을 보내면 질문 창 기록과 함께 data/asks/img로 옮겨 다시 열어도 보이게)"""
    import base64
    import hashlib

    import pymupdf
    src = material_path(rel)
    x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in rect)
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        raise ValueError("영역이 너무 작아요")
    with pymupdf.open(src) as doc:
        if not 1 <= page <= len(doc):
            raise ValueError(f"{page}쪽이 없어요 (전체 {len(doc)}쪽)")
        p = doc[page - 1]
        r = p.rect
        clip = pymupdf.Rect(r.x0 + x0 * r.width, r.y0 + y0 * r.height, r.x0 + x1 * r.width, r.y0 + y1 * r.height)
        text = re.sub(r"[ \t]+\n", "\n", p.get_text("text", clip=clip)).strip()
        pix = p.get_pixmap(dpi=200, clip=clip)
        png = pix.tobytes("png")
        small = p.get_pixmap(dpi=120, clip=clip).tobytes("jpg", jpg_quality=75)  # 저장된 대화에 남길 그림 (작게)
    key = hashlib.sha1(f"{rel}|{page}|{x0:.4f},{y0:.4f},{x1:.4f},{y1:.4f}".encode()).hexdigest()[:12]
    out = CLIPS / f"{key}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    out.with_suffix(".jpg").write_bytes(small)
    for ext in ("*.png", "*.jpg"):  # 최근 200개만 남김 (보낸 질문의 그림은 data/asks/img에 따로 있음)
        for old in sorted(CLIPS.glob(ext), key=lambda f: f.stat().st_mtime)[:-200]:
            old.unlink(missing_ok=True)
    return {"text": text[:1500], "image": str(out), "keep": f"{key}.jpg",  # AI의 Read는 절대 경로를 받는다
            "png": base64.b64encode(png).decode(), "name": src.name, "page": page}


def render_page(rel: str, page: int) -> bytes:
    import pymupdf
    src = material_path(rel)
    out = CACHE_HD / src.relative_to(MATERIALS).parent / f"{src.stem}_p{page}@220.png"
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        with pymupdf.open(src) as doc:
            if not 1 <= page <= len(doc):
                raise ValueError(f"{page}쪽이 없어요 (전체 {len(doc)}쪽)")
            out.parent.mkdir(parents=True, exist_ok=True)
            doc[page - 1].get_pixmap(dpi=220).save(out)
    return out.read_bytes()
