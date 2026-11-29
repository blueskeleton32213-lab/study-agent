"""서버 공통: 경로·상수, AI 실행 칸(procs·jobs)·잠금, 인터넷 확인, 이름 정리·도구 실행.

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import engines

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
MATERIALS = ROOT / "materials"
TEXTS = ROOT / "texts"
STATIC = TOOLS / "static"
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2",
                ".woff": "font/woff", ".ttf": "font/ttf", ".ico": "image/x-icon", ".png": "image/png", ".svg": "image/svg+xml"}
PORT = int(os.environ.get("STUDY_APP_PORT", "8765"))
IDLE_EXIT_SECONDS = 180  # 화면 heartbeat가 이만큼 없으면 종료
ALLOWED_EXT = {".pdf", ".pptx", ".docx"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
srs_lock = threading.Lock()
PYTHON = sys.executable.replace("pythonw.exe", "python.exe")
state_lock = threading.Lock()
# Claude 실행 칸: chat(질문·설명) / quiz(퀴즈 출제·시험 스타일 분석) / studio(스튜디오 만들기).
# 칸마다 하나씩이라 퀴즈를 만드는 동안에도 질문하거나 스튜디오 자료를 만들 수 있다
procs: dict[str, subprocess.Popen] = {}
# 여러 번 AI를 부르는 작업(퀴즈 = 스타일 분석 → 출제)이 칸마다 하나. 취소하면 stopped가 켜져 다음 단계를 시작하지 않는다
jobs: dict[str, dict] = {}


class Stopped(Exception):
    """사용자가 취소함 — 다음 단계로 넘어가지 않는다"""


def job_stopped(slot: str) -> bool:
    with state_lock:
        return bool(jobs.get(slot, {}).get("stopped"))


def is_busy(slot: str | None = None) -> bool:
    with state_lock:
        return any(p.poll() is None for k, p in procs.items() if slot in (None, k))


# 인터넷이 끊기면 AI CLI가 재시도만 하며 답이 없어 화면이 무한 로딩된다 → AI를 부르기 전에 먼저 확인
OFFLINE_MSG = "인터넷에 연결되어 있지 않아요. 인터넷을 연결해서 사용해주세요."
AI_HOSTS = {"claude": "api.anthropic.com", "gpt": "chatgpt.com", "gemini": "generativelanguage.googleapis.com"}
AI_PATHS = {"/api/chat", "/api/quiz/generate", "/api/studio/generate", "/api/quiz/grade", "/api/quiz/websolve"}
_net = {"ok": True, "at": 0.0}


def online() -> bool:
    """AI 서버(없으면 1.1.1.1)에 3초 안에 붙으면 인터넷 있음. 결과는 연결되면 30초, 끊기면 바로 다시 확인"""
    import socket
    if _net["ok"] and time.time() - _net["at"] < 30:
        return True
    host = AI_HOSTS.get(engines.load().get("engine"), "api.anthropic.com")
    ok = False
    for addr in (host, "1.1.1.1"):
        try:
            socket.create_connection((addr, 443), timeout=3).close()
            ok = True
            break
        except OSError:
            pass
    _net.update(ok=ok, at=time.time())
    return ok
# ───────────────────────── 데이터 ─────────────────────────
def safe_name(name: str) -> str:
    name = name.strip()
    if not name or name in {".", ".."} or re.search(r'[\\/:*?"<>|]', name):
        raise ValueError(f"사용할 수 없는 이름: {name!r}")
    return name


def run_tool(*args: str) -> str:
    r = subprocess.run([PYTHON, str(TOOLS / args[0]), *args[1:]], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    return (r.stdout + r.stderr).strip()
