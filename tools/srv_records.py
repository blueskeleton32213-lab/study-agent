"""대화 기록(질문하기·질문 창)·퀴즈 기록·복습 기록 저장 (data/chats, asks, quizzes, reviews).

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import srs  # 복습 카드는 Claude 없이 직접 처리
from srv_core import ROOT

# ───────────────────────── 대화 기록 ─────────────────────────
CHATS = ROOT / "data" / "chats"
ASKS = ROOT / "data" / "asks"  # 질문 창(드래그해서 묻기) 대화는 따로 모은다. 같은 모양 + 사용자 메시지에 quote(드래그한 부분)
TALKS = {"chats": CHATS, "asks": ASKS}  # /api/chats/*, /api/asks/* 가 같은 코드를 쓴다
CHAT_ID = re.compile(r"^[0-9a-f]{32}$")
# 질문 창 영역 질문 그림: 잡을 때 cache/clips/<이름>.jpg → 질문을 저장할 때 data/asks/img/<이름>.jpg (OneDrive로 같이 넘어감)
ASK_IMG = ASKS / "img"
CLIPS = ROOT / "cache" / "clips"
IMG_NAME = re.compile(r"^[0-9a-f]{12}\.jpg$")


def ask_img_path(name: str) -> Path:
    if not IMG_NAME.match(name or ""):
        raise ValueError("잘못된 그림 이름이에요")
    return ASK_IMG / name


def keep_ask_img(name: str) -> str | None:
    """보낸 질문의 그림을 기록 쪽으로 옮겨 둔다 (이미 있으면 그대로). 그림을 못 찾으면 None"""
    try:
        dst = ask_img_path(name)
    except ValueError:
        return None
    if not dst.exists():
        src = CLIPS / name
        if not src.exists():
            return None
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
    return name


def ask_imgs(rec: dict) -> set[str]:
    return {m["quote"]["img"] for m in rec.get("messages", []) if isinstance(m.get("quote"), dict) and m["quote"].get("img")}


def unused_ask_imgs(path: Path) -> list[Path]:
    """이 질문 창 기록을 지우면 더는 아무 기록도 안 쓰는 그림들 (같은 영역을 다른 대화에서도 물었으면 남김)"""
    try:
        mine = ask_imgs(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return []
    for f in ASKS.glob("*.json"):
        if f != path and mine:
            try:
                mine -= ask_imgs(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    return [ASK_IMG / n for n in mine if (ASK_IMG / n).exists()]


def chat_path(cid: str, base: Path = CHATS) -> Path:
    if not CHAT_ID.match(cid or ""):
        raise ValueError("잘못된 대화 기록이에요")
    return base / f"{cid}.json"


def chat_list(base: Path = CHATS) -> list[dict]:
    out = []
    for f in base.glob("*.json") if base.exists() else []:
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        # 검색용으로 대화 내용을 짧게 합쳐서 같이 보낸다 (전체 내용은 열 때 받음)
        text = " ".join(m.get("text", "") for m in c.get("messages", []))
        out.append({"id": c["id"], "title": c.get("title", ""), "subject": c.get("subject"), "created": c.get("created"),
                    "updated": c.get("updated"), "count": len(c.get("messages", [])), "search": text[:4000],
                    "scope": (c.get("scope") or {}).get("label")})
    return sorted(out, key=lambda c: c.get("updated") or "", reverse=True)


def chat_save(data: dict, base: Path = CHATS) -> dict:
    import uuid

    def keep(m):
        r = {"role": m["role"], "text": str(m.get("text", ""))}
        q = m.get("quote")
        if isinstance(q, dict) and q.get("text"):  # 질문 창: 어디서 어떤 부분을 드래그해서 물었는지
            r["quote"] = {"where": str(q.get("where", ""))[:40], "text": str(q["text"])[:1500]}
            img = keep_ask_img(str(q.get("img", ""))) if base == ASKS and q.get("img") else None
            if img:  # 원본 보기 영역 질문: 잡은 그림 (다시 열어도 보이게)
                r["quote"]["img"] = img
        return r
    msgs = [keep(m) for m in data.get("messages", []) if m.get("role") in ("user", "bot", "notice")]
    if not msgs:
        raise ValueError("저장할 대화가 없어요")
    cid = data.get("id") or uuid.uuid4().hex
    path = chat_path(cid, base)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    fm = next((m for m in msgs if m["role"] == "user"), {"text": "새 대화"})
    first = fm["text"]
    if fm.get("quote"):  # 질문 창은 "쉽게 설명해줘"만으로는 구분이 안 돼서 드래그한 부분을 제목 앞에
        q = re.sub(r"\s+", " ", fm["quote"]["text"]).strip()[:24]
        first = f"「{q}」 {first}"
    title = old.get("title") or re.sub(r"\s+", " ", first).strip()[:48]
    base.mkdir(parents=True, exist_ok=True)
    sc = data.get("scope") or old.get("scope")  # 질문 창: 이 대화의 범위 (이 퀴즈·이 정리 자료 …)
    sc = {"key": str(sc.get("key", ""))[:300], "label": str(sc.get("label", ""))[:120]} if isinstance(sc, dict) else None
    rec = {"id": cid, "title": title, "subject": data.get("subject") or old.get("subject"), **({"scope": sc} if sc else {}),
           "session_id": data.get("session_id") or old.get("session_id"),
           "created": old.get("created", now), "updated": now, "messages": msgs}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return {"ok": True, "id": cid, "title": title}


# ───────────────────────── 퀴즈 기록 ─────────────────────────
# 퀴즈마다 data/quizzes/<id>.json. 문제를 만들면 바로 저장하고, 풀 때마다 진행 상황을 덮어쓴다
QUIZZES = ROOT / "data" / "quizzes"
QUIZ_KEYS = ("cfg", "qs", "idx", "phase", "retry", "styleUsed", "saved", "savedCount")
# 복습도 한 번 할 때마다 data/reviews/<id>.json (어떤 카드를 어떻게 매겼는지)
REVIEWS = ROOT / "data" / "reviews"
REVIEW_KEYS = ("scope", "total", "done", "items")
RECORDS = {"quizzes": QUIZZES, "reviews": REVIEWS}  # 제목 바꾸기·삭제·열기는 둘 다 같은 방식


def record_path(kind: str, rid: str) -> Path:
    if kind not in RECORDS or not CHAT_ID.match(rid or ""):
        raise ValueError("잘못된 기록이에요")
    return RECORDS[kind] / f"{rid}.json"


def quiz_path(qid: str) -> Path:
    return record_path("quizzes", qid)


def write_record(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def quiz_list() -> list[dict]:
    out = []
    for f in QUIZZES.glob("*.json") if QUIZZES.exists() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        qs, cfg = r.get("qs") or [], r.get("cfg") or {}
        v = [q.get("verdict") for q in qs]
        out.append({"id": r["id"], "title": r.get("title", ""), "subject": cfg.get("subject"), "level": cfg.get("level"),
                    "created": r.get("created"), "updated": r.get("updated"), "total": len(qs),
                    "answered": sum(1 for x in v if x), "correct": v.count("correct"), "partial": v.count("partial"),
                    "done": r.get("phase") == "done", "retry": bool(r.get("retry")),
                    "search": " ".join(q.get("question", "")[:200] for q in qs)[:3000]})
    return sorted(out, key=lambda r: r.get("updated") or "", reverse=True)


def quiz_save(data: dict) -> dict:
    import uuid
    if not data.get("qs"):
        raise ValueError("저장할 문제가 없어요")
    qid = data.get("id") or uuid.uuid4().hex
    path = quiz_path(qid)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = data.get("cfg") or {}
    title = old.get("title") or data.get("title") or \
        f"{'다시 풀기 · ' if data.get('retry') else ''}{cfg.get('subject', '')} · {cfg.get('scope') or '전체 범위'}"
    rec = {"id": qid, "title": title[:80], "created": old.get("created", now), "updated": now,
           **{k: data.get(k) for k in QUIZ_KEYS}}
    write_record(path, rec)
    return {"ok": True, "id": qid, "title": rec["title"]}


def review_list() -> list[dict]:
    out = []
    for f in REVIEWS.glob("*.json") if REVIEWS.exists() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items = r.get("items") or []
        counts = {b: sum(1 for it in items if it.get("button") == b) for b in srs.BUTTONS}
        subjects = sorted({it.get("subject") for it in items if it.get("subject")})
        out.append({"id": r["id"], "title": r.get("title", ""), "scope": r.get("scope"), "subjects": subjects,
                    "created": r.get("created"), "updated": r.get("updated"), "count": len(items),
                    "total": r.get("total") or len(items), "done": bool(r.get("done")), "counts": counts,
                    "search": " ".join(f"{it.get('topic', '')} {it.get('question', '')[:150]}" for it in items)[:3000]})
    return sorted(out, key=lambda r: r.get("updated") or "", reverse=True)


def review_save(data: dict) -> dict:
    import uuid
    if not data.get("items"):
        raise ValueError("저장할 복습이 없어요")
    rid = data.get("id") or uuid.uuid4().hex
    path = record_path("reviews", rid)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    title = old.get("title") or f"{data.get('scope') or '전체 과목'} 복습"
    rec = {"id": rid, "title": title[:80], "created": old.get("created", now), "updated": now,
           **{k: data.get(k) for k in REVIEW_KEYS}}
    write_record(path, rec)
    return {"ok": True, "id": rid, "title": rec["title"]}
