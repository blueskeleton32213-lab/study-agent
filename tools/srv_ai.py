"""AI 호출: 도구 이름 표시·스트리밍 실행·대화 맥락 붙이기·멈추기 (엔진별 실행은 engines.py).

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import engines
from srv_core import NO_WINDOW, Stopped, job_stopped, jobs, procs, state_lock


# AI 엔진(Claude Code / Codex / Antigravity)·요금제·기능별 모델은 engines.py와 data/ai.json ('AI 설정' 창).
# 앱이 띄우는 AI에는 튜터에 필요한 도구만 주고 개인 커넥터·스킬은 싣지 않는다 (토큰 절약).
# 사용량은 engines.py가 data/usage.jsonl에 기록 (요약: python tools/usage.py)
# ───────────────────────── Claude 호출 ─────────────────────────
def tool_label(name: str, inp: dict) -> str:
    if name == "WebSearch":
        return f"🌐 인터넷 검색: {inp.get('query', '')}"[:80]
    if name == "WebFetch":
        return f"🌐 웹 페이지 읽는 중: {urlparse(inp.get('url', '')).netloc}"[:80]
    if name in ("Grep", "Glob"):
        return f"자료 검색: {inp.get('pattern', '')}"[:80]
    if name == "Read":
        return f"읽는 중: {Path(inp.get('file_path', '')).name}"
    if name == "Bash":
        cmd = inp.get("command", "")
        if "srs.py add" in cmd:
            return "복습 카드 저장"
        if "srs.py grade" in cmd:
            return "채점 기록"
        if "srs.py" in cmd:
            return "학습 기록 확인"
        if "extract.py" in cmd:
            return "자료 텍스트 추출"
        if "render.py" in cmd:
            return "원본 쪽 그림으로 확인"
        if "digest.py" in cmd:
            return "요약본 읽는 중 (처음이면 만드는 중)"
        # GPT(Codex)는 검색·읽기도 셸 명령으로 한다
        if re.search(r"\b(rg|grep|Select-String|findstr)\b", cmd):
            m = re.search(r"""(?:rg|grep|Select-String(?:\s+-Pattern)?|findstr)\s+(?:-\S+\s+)*["']([^"']+)["']""", cmd)
            return f"자료 검색: {m.group(1) if m else ''}"[:80]
        if re.search(r"\b(Get-Content|cat|sed|head|tail|type)\b", cmd):
            m = re.findall(r"[\w가-힣 .\-]+\.(?:md|txt|json|py)", cmd)
            return f"읽는 중: {Path(m[-1].strip()).name}" if m else "자료 읽는 중"
        if re.search(r"\b(ls|dir|Get-ChildItem|find)\b", cmd):
            return "자료 목록 확인"
        return "명령 실행"
    if name == "Skill":
        return f"스킬 실행: {inp.get('skill', '')}"
    if name == "StructuredOutput":
        return "문제 정리 중"
    # Gemini(Antigravity) 도구 이름은 엔진마다 달라서 뜻으로 묶는다
    low = name.lower()
    vals = [v for v in inp.values() if isinstance(v, str)] if isinstance(inp, dict) else []
    first = vals[0] if vals else ""
    if any(w in low for w in ("command", "shell", "terminal")):
        return tool_label("Bash", {"command": inp.get("command") or inp.get("CommandLine") or first})
    if any(w in low for w in ("grep", "search", "find")):
        return f"자료 검색: {first}"[:80]
    if any(w in low for w in ("view", "read")):
        return f"읽는 중: {Path(first).name}" if first else "자료 읽는 중"
    if "list" in low or "dir" in low:
        return "자료 목록 확인"
    if low == "web_search":
        return "웹 검색"
    return name


def stream_claude(message: str, session_id: str | None, send, schema: dict | None = None,
                  on_result=None, slot: str = "chat", kind: str | None = None, web: bool = False) -> None:
    """설정에서 고른 AI 엔진을 실행하며 이벤트를 send로 흘려보낸다. on_result가 있으면 result 이벤트를 넘겨준다.
    schema: 답을 이 JSON 모양으로 받는다 (result의 structured_output). kind: 모델 선택·사용량 기록용 이름 (없으면 slot)
    web: 이번 실행에만 인터넷 검색을 켠다 (퀴즈의 '인터넷에서 답 찾기' — 사용자가 개수를 고른 뒤에만)"""
    if job_stopped(slot):
        raise Stopped()
    run = engines.start(kind or slot, message, session_id, schema, web=web)
    proc = run.proc
    with state_lock:
        procs[slot] = proc
    try:
        if job_stopped(slot):  # 시작하는 사이에 취소됨
            raise Stopped()
        for ev in run.events():
            t = ev["type"]
            if t == "tool":
                send({"type": "tool", "label": tool_label(ev["name"], ev.get("input") or {})})
            elif t == "result":
                if on_result:
                    on_result(ev)
                if ev.get("is_error"):
                    send({"type": "error", "message": str(ev.get("result") or ev.get("subtype"))})
                send({"type": "done", "session_id": ev.get("session_id") or session_id})
            else:
                send(ev)
    finally:
        with state_lock:
            if procs.get(slot) is proc:
                del procs[slot]
        if proc.poll() is None:
            proc.kill()



def with_context(message: str, context: list[dict]) -> str:
    """이어가기가 안 될 때, 화면에 저장돼 있던 최근 대화를 새 대화 앞에 붙인다 (메시지당 1,500자, 최근 12개)."""
    lines = []
    for m in context[-12:]:
        who = {"user": "학생", "bot": "튜터"}.get(m.get("role"))
        if who and m.get("text"):
            lines.append(f"[{who}] {str(m['text'])[:1500]}")
    if not lines:
        return message
    return ("[앞선 대화 일부 — 앱에 저장된 기록. 이 맥락을 이어서 답한다]\n" + "\n\n".join(lines)
            + "\n\n[이어지는 질문]\n" + message)


def stop_claude(slot: str | None = None) -> None:
    """slot을 주면 그 칸만, 없으면 전부 멈춘다."""
    with state_lock:
        targets = [p for k, p in procs.items() if slot in (None, k)]
        for k, job in jobs.items():
            if slot in (None, k):
                job["stopped"] = True
    for proc in targets:
        if proc.poll() is None:
            # claude가 띄운 하위 프로세스까지 함께 종료
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
