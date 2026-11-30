"""학습 튜터 앱 서버.

브라우저 화면(tools/static/index.html)과 Claude Code(헤드리스 `claude -p`) 사이를 이어준다.
내 PC(127.0.0.1)에서만 접속되며, 화면이 닫히고 몇 분 지나면 스스로 종료된다.

    python tools/app.py          # 직접 실행 (보통은 launch.pyw가 실행함)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ 안의 모듈 (srs·engines·srv_* …)

import engines  # noqa: E402
import notices  # noqa: E402  iClass 공지 → 시험 날짜·범위·유형 (캘린더를 열 때)
import plan  # noqa: E402  시험 대비 계획표 (data/plans, 계획 짜기·자동 체크·밀린 칸 다시 나누기는 스크립트가 한다)
import srs  # noqa: E402  복습 카드는 Claude 없이 직접 처리
from srv_ai import stop_claude, stream_claude, with_context, with_ground  # noqa: E402
from srv_core import (  # noqa: E402
    AI_PATHS,
    ALLOWED_EXT,
    IDLE_EXIT_SECONDS,
    MATERIALS,
    NO_WINDOW,
    OFFLINE_MSG,
    PORT,
    PYTHON,
    ROOT,
    STATIC,
    STATIC_TYPES,
    TOOLS,
    Stopped,
    is_busy,
    job_stopped,
    jobs,
    online,
    run_tool,
    safe_name,
    srs_lock,
    state_lock,
)
from srv_quiz import (  # noqa: E402
    QUIZ_SCHEMA,
    STYLE_SCHEMA,
    STYLES,
    WEBSOLVE_SCHEMA,
    clean_questions,
    grade_answer,
    quiz_prompt,
    save_note,
    save_style,
    style_info,
    style_prompt,
    websolve_prompt,
)
from srv_records import (  # noqa: E402
    TALKS,
    ask_img_path,
    chat_list,
    chat_path,
    chat_save,
    quiz_list,
    quiz_save,
    record_path,
    review_list,
    review_save,
    unused_ask_imgs,
    write_record,
)
from srv_sources import (  # noqa: E402
    best_section,
    clip_region,
    find_source,
    material_path,
    render_page,
    source_info,
    text_sections,
)
from srv_studio import (  # noqa: E402
    DOC_SCHEMA,
    STUDIO_TYPES,
    studio_list,
    studio_path,
    studio_prompt,
    studio_rename,
    studio_save,
)
from srv_subjects import (  # noqa: E402
    app_state,
    recycle,
    save_order,
    set_color,
    set_onedrive,
    subject_delete,
    subject_summary,
    sync_lock,
    sync_materials,
)


def code_version() -> float:
    """서버 코드(tools/*.py)의 최신 수정 시각. 실행 중에 코드가 바뀌면 launch.pyw가 서버를 교체한다."""
    return max(p.stat().st_mtime for p in TOOLS.glob("*.py"))


STARTED_VERSION = code_version()
last_seen = time.time()


# ───────────────────────── iClass 자료 받기 (tools/iclass.py) ─────────────────────────
iclass_lock = threading.Lock()
iclass_proc: subprocess.Popen | None = None


def iclass_login(user: str, password: str) -> dict:
    """비밀번호는 표준입력으로만 넘기고 저장하지 않는다. 성공하면 iclass.py가 로그인 쿠키만 data/에 저장."""
    if not user.strip() or not password:
        raise ValueError("학번과 비밀번호를 모두 넣어주세요")
    r = subprocess.run([PYTHON, str(TOOLS / "iclass.py"), "login"], cwd=ROOT, input=f"{user.strip()}\n{password}\n",
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=90)
    out = (r.stdout + r.stderr).strip().splitlines()
    return {"ok": r.returncode == 0, "message": out[-1] if out else "응답이 없어요"}


ICLASS_KEEPALIVE = 25 * 60  # iClass는 한동안 접속이 없으면 세션을 끊는다 → 앱이 켜져 있는 동안 이 간격으로 한 번씩 접속


def iclass_keepalive() -> None:
    """앱이 켜져 있는 동안 iClass 세션이 안 끊기게. 저장되는 건 iClass 세션 쿠키(MoodleSession)뿐이라
    끊기면 다시 들어갈 방법이 없다 (학교 SSO 쿠키는 이 로그인 방식에선 안 생김, 12/01 확인) → 안 끊기게 하는 게 전부.
    로그인한 적이 없거나 자료를 받는 중이면 건너뛴다. 비밀번호는 쓰지 않는다."""
    while True:
        time.sleep(ICLASS_KEEPALIVE)
        if not (ROOT / "local" / "iclass_state.json").exists() or not iclass_lock.acquire(blocking=False):
            continue
        try:
            subprocess.run([PYTHON, str(TOOLS / "iclass.py"), "keepalive"], cwd=ROOT, capture_output=True,
                           timeout=120, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            iclass_lock.release()


def after_iclass_sync(send, got: dict, blocked: list) -> None:
    """받기가 끝나면: 받은 자료를 텍스트로 추출하고 결과를 알린다.
    (그다음 공지·강의계획서로 시험 계획 맞추기는 받기 화면이 /api/notices/check를 따로 불러 진행 상황을 보여 준다)"""
    if got:
        send({"type": "line", "text": "받은 자료를 읽는 중 (텍스트 추출)…"})
        with sync_lock:
            run_tool("extract.py")
    send({"type": "result", "got": got, "blocked": blocked})


def stop_iclass() -> None:
    proc = iclass_proc
    if proc and proc.poll() is None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)


# ───────────────────────── HTTP ─────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 콘솔 로그 끔
        pass

    def _trusted(self) -> bool:
        # 다른 웹사이트가 이 서버를 몰래 호출하지 못하게: Host 확인 + 사용자 정의 헤더 요구
        host_ok = self.headers.get("Host") in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        return host_ok and (self.command == "GET" or self.headers.get("X-Study-App") == "1")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self):
        global last_seen
        if not self._trusted():
            return self._json({"error": "forbidden"}, 403)
        last_seen = time.time()
        path = urlparse(self.path).path
        if path.startswith("/static/"):
            return self._get_static(path)
        route = self.GET_ROUTES.get(path)
        if route:
            return route(self, path)
        self._json({"error": "not found"}, 404)

    def _get_index(self, path):
        """/ · /index.html"""
        body = (STATIC / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _get_static(self, path):
        """/static/ — 화면 라이브러리·글꼴 (tools/static/vendor, 인터넷 없이도 화면이 뜨게)"""
        f = (STATIC / path[len("/static/"):]).resolve()
        if not f.is_file() or not f.is_relative_to(STATIC.resolve()):
            return self._json({"error": "not found"}, 404)
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", STATIC_TYPES.get(f.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        # vendor(라이브러리·글꼴)만 하루 캐시. 앱 화면 코드(css/·js/)는 고치면 바로 보이게 매번 확인
        self.send_header("Cache-Control", "private, max-age=86400" if path.startswith("/static/vendor/") else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _get_state(self, path):
        """/api/state"""
        self._json(app_state())

    def _get_ping(self, path):
        """/api/ping"""
        self._json({"ok": True, "stale": code_version() > STARTED_VERSION})

    def _get_review(self, path):
        """/api/review"""
        q = parse_qs(urlparse(self.path).query)
        with srs_lock:
            self._json({"cards": srs.due_cards(q["subject"][0] if q.get("subject") else None)})

    def _get_style(self, path):
        """/api/style"""
        try:
            info = style_info(safe_name(parse_qs(urlparse(self.path).query)["subject"][0]))
            info.pop("sig", None)
            self._json(info)
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, 400)

    def _get_ai(self, path):
        """/api/ai — AI 설정 창: 엔진·요금제·기능별 모델·설치/로그인 상태"""
        if parse_qs(urlparse(self.path).query).get("refresh"):
            for e in engines.ENGINES:
                engines.list_models(e, refresh=True)
        self._json(engines.summary())

    def _get_chats(self, path):
        """/api/chats · /api/asks"""
        self._json({"chats": chat_list(TALKS[path.split("/")[2]])})

    def _get_weak_check(self, path):
        """/api/weak/check — 약점 분석에 쓸 기록이 있는지 (복습 카드·질문하기·질문 창)"""
        import studylog
        subj = parse_qs(urlparse(self.path).query).get("subject", [""])[0]
        self._json(studylog.counts(subj))

    def _get_weak_log(self, path):
        """/api/weak/log — /weak 요청에 붙여 보낼 공부 기록 (앱의 Claude가 스크립트를 따로 돌리지 않게)"""
        import studylog
        self._json({"log": studylog.render(parse_qs(urlparse(self.path).query).get("subject", [""])[0])})

    def _get_askimg(self, path):
        """/api/askimg — 저장된 질문 창 대화의 영역 질문 그림"""
        try:
            body = ask_img_path(parse_qs(urlparse(self.path).query).get("name", [""])[0]).read_bytes()
        except (ValueError, OSError):
            return self._json({"error": "그림을 찾을 수 없어요"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def _get_chats_get(self, path):
        """/api/chats/get · /api/asks/get"""
        try:
            p = chat_path(parse_qs(urlparse(self.path).query).get("id", [""])[0], TALKS[path.split("/")[2]])
            self._json(json.loads(p.read_text(encoding="utf-8")))
        except (ValueError, OSError) as exc:
            self._json({"error": f"대화 기록을 열지 못했어요: {exc}"}, 404)

    def _get_plan(self, path):
        """/api/plan — 계획표: 과목의 계획(자동 체크·밀린 칸 다시 나누기 포함) + 넣을 수 있는 강의자료"""
        try:
            subj = safe_name(parse_qs(urlparse(self.path).query)["subject"][0])
            sc = plan.scope_of(subj)  # 강의계획서·공지로 맞춘 시험 이름·날짜·범위 (새 계획의 기본값)
            self._json({"plan": plan.view(subj), "candidates": plan.candidates(subj), "future": plan.future_hint(subj),
                        "scope": {k: sc.get(k, "") for k in ("exam", "date", "range")}})
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, 400)

    def _get_plans_all(self, path):
        """/api/plans/all — 계획표 달력: 모든 과목의 전체 일정"""
        self._json({"plans": plan.calendar([p.name for p in MATERIALS.iterdir() if p.is_dir()] if MATERIALS.exists() else [])})

    def _get_plans(self, path):
        """/api/plans — 처음 화면 '오늘 할 일': 계획이 있는 과목마다 오늘 칸"""
        self._json({"plans": plan.summary([p.name for p in MATERIALS.iterdir() if p.is_dir()] if MATERIALS.exists() else [])})

    def _get_quizzes(self, path):
        """/api/quizzes"""
        self._json({"quizzes": quiz_list()})

    def _get_reviews(self, path):
        """/api/reviews"""
        self._json({"reviews": review_list()})

    def _get_quizzes_get(self, path):
        """/api/quizzes/get · /api/reviews/get"""
        try:
            p = record_path(path.split("/")[2], parse_qs(urlparse(self.path).query).get("id", [""])[0])
            self._json(json.loads(p.read_text(encoding="utf-8")))
        except (ValueError, OSError) as exc:
            self._json({"error": f"기록을 열지 못했어요: {exc}"}, 404)

    def _get_studio(self, path):
        """/api/studio"""
        q = parse_qs(urlparse(self.path).query)
        self._json({"docs": studio_list(q["subject"][0] if q.get("subject") else None)})

    def _get_studio_doc(self, path):
        """/api/studio/doc"""
        try:
            text = studio_path(parse_qs(urlparse(self.path).query)["path"][0]).read_text(encoding="utf-8")
            self._json({"markdown": text.split("\n---\n", 1)[-1]})
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, 404)

    def _get_source(self, path):
        """/api/source · /api/page · /api/section · /api/pageimg"""
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        try:
            if path == "/api/pageimg":  # 답변 속 [[원본: 파일.pdf p.N]] 그림: 파일명으로 찾아서 그 쪽 이미지
                src = find_source(q["name"], q.get("subject"))
                if src is None or src.suffix.lower() != ".pdf":
                    raise ValueError(f"PDF 자료가 아니에요: {q['name']}")
                q["path"] = src.relative_to(MATERIALS).as_posix()
            elif path == "/api/source":
                return self._json(source_info(q["name"], q.get("subject")))
            if path == "/api/section":
                secs = text_sections(material_path(q["path"]))
                if q.get("n"):
                    n = int(q["n"])
                else:  # 번호 없이 "3장 CDF 부분"처럼 적힌 출처 → 단어가 가장 많이 겹치는 구간
                    n = best_section(secs, q.get("q", ""))
                if not 1 <= n <= len(secs):
                    raise ValueError(f"{n}번 구간이 없어요 (전체 {len(secs)}개)")
                # Word는 제목마다 잘게 나뉘어 한 구간이 몇 줄뿐이라, 뒤 구간을 이어 붙여 맥락을 보여준다
                more, size, i = [], len(secs[n - 1][1]), n
                while i < len(secs) and size < 1800 and len(more) < 8:
                    more.append({"title": secs[i][0], "text": secs[i][1]})
                    size += len(secs[i][1])
                    i += 1
                return self._json({"title": secs[n - 1][0], "text": secs[n - 1][1], "more": more, "count": len(secs)})
            body = render_page(q["path"], int(q["page"]))
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(body)
        except (ValueError, KeyError) as exc:
            self._json({"error": str(exc)}, 404)

    def do_POST(self):
        global last_seen
        if not self._trusted():
            return self._json({"error": "forbidden"}, 403)
        last_seen = time.time()
        url = urlparse(self.path)
        if url.path in AI_PATHS and not online():
            self._body()  # 보낸 내용은 읽고 버린다 (안 읽으면 연결이 끊긴 것처럼 보일 수 있음)
            return self._json({"error": OFFLINE_MSG, "offline": True}, 503)
        try:
            route = self.POST_ROUTES.get(url.path)
            if route:
                return route(self, url)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            return self._json({"error": str(exc)}, 400)
        self._json({"error": "not found"}, 404)

    def _post_chat(self, url):
        """/api/chat"""
        return self._chat()

    def _post_shutdown(self, url):
        """/api/shutdown — launch.pyw가 코드가 바뀐 예전 서버를 내릴 때"""
        stop_claude()
        self._json({"ok": True})
        threading.Thread(target=self.server.shutdown, daemon=True).start()
        return

    def _post_stop(self, url):
        """/api/stop — kind: chat(질문 답변 + iClass 받기) / ask(질문 창) / quiz / studio / 없으면 전부"""
        kind = (json.loads(self._body() or b"{}") or {}).get("kind")
        stop_claude(kind)
        if kind in (None, "chat"):
            stop_iclass()
        return self._json({"ok": True})

    def _post_iclass_login(self, url):
        """/api/iclass/login"""
        data = json.loads(self._body())
        r = iclass_login(str(data.get("user", "")), str(data.get("password", "")))
        data.clear()  # 비밀번호를 메모리에 오래 두지 않는다
        return self._json(r, 200 if r["ok"] else 401)

    def _post_notices_check(self, url):
        """/api/notices/check — iClass 공지·강의계획서로 시험 날짜·범위·유형을 계획표·시험 스타일에 반영하고 계획이 없는 과목은 만든다.
        캘린더를 열 때는 몇 시간에 한 번만, iClass 자료 받기가 끝난 뒤엔 force로 바로"""
        return self._json(notices.check(bool(json.loads(self._body() or b"{}").get("force"))))

    def _post_iclass_sync(self, url):
        """/api/iclass/sync"""
        return self._iclass_sync()

    def _post_ai(self, url):
        """/api/ai — AI 설정 저장"""
        data = json.loads(self._body())
        engines.save(data)
        data.clear()  # API 키를 메모리에 오래 두지 않는다
        return self._json({"ok": True, "ai": engines.current_name()})

    def _post_onedrive(self, url):
        """/api/onedrive — OneDrive 동기화 켜기/끄기"""
        return self._json(set_onedrive(bool(json.loads(self._body() or b"{}").get("enabled"))))

    def _post_ai_login(self, url):
        """/api/ai/login — 로그인 창(새 콘솔) 띄우기"""
        engine = json.loads(self._body()).get("engine")
        if engine not in engines.ENGINES:
            raise ValueError(f"알 수 없는 엔진: {engine}")
        engines.open_login(engine)
        return self._json({"ok": True})

    def _post_grade(self, url):
        """/api/grade"""
        data = json.loads(self._body())
        if data["button"] not in srs.BUTTONS:
            raise ValueError(f"알 수 없는 버튼: {data['button']}")
        with srs_lock:
            card = srs.grade(int(data["id"]), srs.BUTTONS[data["button"]])
        return self._json({"ok": True, "due": card["due"], "interval": card["interval"]})

    def _post_quiz_websolve(self, url):
        """/api/quiz/websolve — 근거 없는 문제를 학생이 고른 개수만큼 인터넷으로"""
        return self._quiz_websolve()

    def _post_quiz_generate(self, url):
        """/api/quiz/generate"""
        return self._quiz_generate()

    def _post_studio_generate(self, url):
        """/api/studio/generate"""
        return self._studio_generate()

    def _post_studio_delete(self, url):
        """/api/studio/delete"""
        recycle([studio_path(json.loads(self._body())["path"])])
        return self._json({"ok": True})

    def _post_studio_rename(self, url):
        """/api/studio/rename"""
        data = json.loads(self._body())
        return self._json({"ok": True, "title": studio_rename(data["path"], str(data["title"]))})

    def _post_quiz_grade(self, url):
        """/api/quiz/grade"""
        data = json.loads(self._body())
        try:
            return self._json(grade_answer(data["question"], data["user_answer"]))
        except ValueError as exc:
            return self._json({"error": f"채점 실패: {exc}"}, 502)

    def _post_quiz_save(self, url):
        """/api/quiz/save"""
        data = json.loads(self._body())
        items = [{**it, "subject": data["subject"], "lapses": 1} for it in data["items"]]
        with srs_lock:
            ids = srs.add_cards(items)
        return self._json({"ok": True, "ids": ids})

    def _post_card_delete(self, url):
        """/api/card/delete"""
        with srs_lock:
            srs.delete(int(json.loads(self._body())["id"]))
        return self._json({"ok": True})

    def _post_plan_make(self, url):
        """/api/plan/make"""
        d = json.loads(self._body())
        return self._json({"plan": plan.make(safe_name(d["subject"]), d["exam"], d.get("files") or [],
                                             None, [int(x) for x in d.get("off") or []],
                                             d.get("future"))})

    def _post_plan_toggle(self, url):
        """/api/plan/toggle"""
        d = json.loads(self._body())
        return self._json({"plan": plan.toggle(safe_name(d["subject"]), int(d["id"]), bool(d.get("done")))})

    def _post_plan_delete(self, url):
        """/api/plan/delete"""
        plan.delete(safe_name(json.loads(self._body())["subject"]))
        return self._json({"ok": True})

    def _post_subject(self, url):
        """/api/subject"""
        name = safe_name(json.loads(self._body())["name"])
        (MATERIALS / name).mkdir(parents=True, exist_ok=True)
        return self._json({"ok": True})

    def _post_style_note(self, url):
        """/api/style/note — 교수님 출제 스타일 메모 저장 (빈 글이면 삭제)"""
        data = json.loads(self._body())
        for kind in ("note", "picks"):  # 보낸 것만 저장 (picks = 찝어준 문제 목록)
            if kind in data:
                save_note(safe_name(data["subject"]), data.get(kind) or "", kind)
        return self._json({"ok": True})

    def _post_style_reset(self, url):
        """/api/style/reset — 다음 시험 스타일 퀴즈 때 다시 분석"""
        p = STYLES / f"{safe_name(json.loads(self._body())['subject'])}.json"
        if p.exists():
            p.unlink()
        return self._json({"ok": True})

    def _post_talk_save(self, url):
        """/api/chats/save · /api/asks/save"""
        talk = url.path.split("/")[2]  # chats(질문하기) 또는 asks(질문 창)
        return self._json(chat_save(json.loads(self._body()), TALKS[talk]))

    def _post_talk_rename(self, url):
        """/api/chats/rename · /api/asks/rename"""
        talk = url.path.split("/")[2]  # chats(질문하기) 또는 asks(질문 창)
        data = json.loads(self._body())
        p = chat_path(data["id"], TALKS[talk])
        rec = json.loads(p.read_text(encoding="utf-8"))
        rec["title"] = re.sub(r"\s+", " ", str(data["title"])).strip()[:80] or rec["title"]
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        return self._json({"ok": True, "title": rec["title"]})

    def _post_talk_delete(self, url):
        """/api/chats/delete · /api/asks/delete"""
        talk = url.path.split("/")[2]  # chats(질문하기) 또는 asks(질문 창)
        p = chat_path(json.loads(self._body())["id"], TALKS[talk])
        recycle([p, *(unused_ask_imgs(p) if talk == "asks" else [])])  # 질문 창: 그 대화만 쓰던 영역 질문 그림도
        return self._json({"ok": True})

    def _post_quizzes_save(self, url):
        """/api/quizzes/save"""
        return self._json(quiz_save(json.loads(self._body())))

    def _post_reviews_save(self, url):
        """/api/reviews/save"""
        return self._json(review_save(json.loads(self._body())))

    def _post_quizzes_rename(self, url):
        """/api/quizzes/rename · /api/reviews/rename"""
        data = json.loads(self._body())
        p = record_path(url.path.split("/")[2], data["id"])
        rec = json.loads(p.read_text(encoding="utf-8"))
        rec["title"] = re.sub(r"\s+", " ", str(data["title"])).strip()[:80] or rec["title"]
        write_record(p, rec)
        return self._json({"ok": True, "title": rec["title"]})

    def _post_quizzes_delete(self, url):
        """/api/quizzes/delete · /api/reviews/delete"""
        recycle([record_path(url.path.split("/")[2], json.loads(self._body())["id"])])
        return self._json({"ok": True})

    def _post_subject_order(self, url):
        """/api/subject/order"""
        save_order(json.loads(self._body())["order"])
        return self._json({"ok": True})

    def _post_subject_color(self, url):
        """/api/subject/color — 과목 색 바꾸기 (사이드바 과목 우클릭)"""
        data = json.loads(self._body())
        try:
            set_color(data["name"], int(data["color"]))
        except (KeyError, TypeError, ValueError):
            return self._json({"error": "잘못된 색이에요"}, 400)
        return self._json({"ok": True})

    def _post_subject_summary(self, url):
        """/api/subject/summary"""
        return self._json(subject_summary(safe_name(json.loads(self._body())["name"])))

    def _post_subject_delete(self, url):
        """/api/subject/delete"""
        if is_busy():
            return self._json({"error": "다른 작업이 진행 중이에요. 끝난 뒤에 지워주세요."}, 409)
        return self._json(subject_delete(safe_name(json.loads(self._body())["name"])))

    def _post_clip(self, url):
        """/api/clip — 원본 보기에서 잡은 영역의 글자·그림 (질문 창으로 물어보기)"""
        d = json.loads(self._body())
        return self._json(clip_region(d["path"], int(d["page"]), d["rect"]))

    def _post_open_file(self, url):
        """/api/open-file"""
        os.startfile(material_path(parse_qs(url.query)["path"][0]))
        return self._json({"ok": True})

    def _post_open(self, url):
        """/api/open"""
        q = parse_qs(url.query)
        target = MATERIALS / safe_name(q["subject"][0]) if q.get("subject") else MATERIALS
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(target)
        return self._json({"ok": True})

    def _post_upload(self, url):
        """/api/upload"""
        q = parse_qs(url.query)
        subject = safe_name(q["subject"][0])
        fname = safe_name(Path(unquote(q["name"][0])).name)
        if Path(fname).suffix.lower() not in ALLOWED_EXT:
            return self._json({"error": f"{fname}: PDF·PPTX·DOCX만 넣을 수 있어요 (.ppt/.hwp는 PDF로 저장해서 넣어주세요)"}, 400)
        dest = MATERIALS / subject / fname
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self._body())
        with sync_lock:  # 백그라운드 맞추기와 동시에 같은 파일을 추출하지 않게
            log = run_tool("extract.py", subject)
        return self._json({"ok": True, "log": log})

    def _stream_start(self, slot: str) -> bool:
        if is_busy(slot):
            what = "퀴즈를" if slot == "quiz" else "스튜디오 자료를"
            self._json({"error": f"{what} 만드는 중이에요. 끝난 뒤에 다시 해주세요."}, 409)
            return False
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        return True

    def _sender(self, slot: str):
        state = {"alive": True}

        def send(obj):
            global last_seen
            last_seen = time.time()
            if not state["alive"]:
                return
            try:
                self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
            except OSError:  # 화면이 닫힘 → 진행 중인 작업도 중단
                state["alive"] = False
                stop_claude(slot)
        return send

    def _iclass_sync(self):
        """iclass.py sync를 돌리며 한 줄씩 보낸다. 끝나면 받은 자료를 텍스트로 추출.
        이벤트: line(진행) / need_login(로그인 필요) / result(받은 결과) / error / done"""
        global iclass_proc
        subjects = [safe_name(s) for s in json.loads(self._body() or b"{}").get("subjects", [])]
        if not iclass_lock.acquire(blocking=False):
            return self._json({"error": "iClass에서 이미 받는 중이에요"}, 409)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            send = self._sender("iclass")  # 화면이 닫혀도 Claude 작업은 건드리지 않음
            got, subj, blocked = {}, None, []
            try:
                iclass_proc = subprocess.Popen([PYTHON, str(TOOLS / "iclass.py"), "sync", *subjects], cwd=ROOT,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                               encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
                for raw in iclass_proc.stdout:
                    line = raw.rstrip()
                    if not line:
                        continue
                    if m := re.match(r"^\[(.+?)\] ", line):
                        subj = m.group(1)
                    elif line.startswith("  + ") and subj:
                        got.setdefault(subj, []).append(line[4:])
                    elif line.startswith("  ! ") and subj:
                        blocked.append(f"{subj}: {line[4:].split(' (')[0]}")
                    send({"type": "line", "text": line})
                code = iclass_proc.wait()
                if code == 3:
                    send({"type": "need_login"})
                elif code != 0:
                    send({"type": "error", "message": "iClass에서 받다가 문제가 생겼어요 (위 기록 참고)"})
                else:
                    after_iclass_sync(send, got, blocked)
            except Exception as exc:
                send({"type": "error", "message": f"iClass 받기 실패: {exc}"})
            finally:
                iclass_proc = None
            send({"type": "done"})
        finally:
            iclass_lock.release()
        self.close_connection = True

    def _quiz_generate(self):
        data = json.loads(self._body())
        subject = safe_name(data["subject"])
        n = max(1, min(int(data.get("n", 10)), 20))
        if not self._stream_start("quiz"):
            return
        job = {"stopped": False}
        with state_lock:
            jobs["quiz"] = job
        sync_materials()
        send = self._sender("quiz")
        result = {}

        def forward(ev):  # 출제 중에는 진행 상황(도구 사용)만 보여주고 중간 글은 숨긴다
            if ev["type"] not in ("text", "done", "session"):
                send(ev)
        try:
            guide, note, pool, picks, notice = None, "", [], "", ""
            if data.get("style", "exam") == "exam":
                info = style_info(subject)
                note, picks, notice = info["note"], info["picks"], info["notice"]
                guide = info["guide"] if info["analyzable"] else None  # 시험 자료를 지웠으면 예전 분석은 쓰지 않는다
                pool = info["pool"] if info["analyzable"] else []
                if info["analyzable"] and (info["stale"] or not guide):
                    # 처음이거나 시험 자료·찝어준 문제가 바뀌었으면 스타일부터 분석해서 저장 (강의 속 예제·연습문제도 찾아 문제 지도로)
                    what = f"시험·문제 파일 {len(info['files'])}개" + (" + 찝어준 문제" if picks else " + 강의 속 예제")
                    send({"type": "tool", "label": f"시험 스타일·문제 지도 분석 중 ({what}, 처음 한 번)"})
                    sres = {}
                    stream_claude(style_prompt(subject, info["files"], note, picks, notice), None, forward,
                                  STYLE_SCHEMA, on_result=sres.update, slot="quiz", kind="style")
                    so = sres.get("structured_output") or {}
                    if so.get("guide"):
                        guide, pool = so["guide"], so.get("pool") or []
                        save_style(subject, guide, info["sig"], pool)
                        picked = sum(1 for p in pool if p.get("picked"))
                        send({"type": "tool", "label": f"시험 스타일 저장함 (문제 지도 {len(pool)}개, 시험에 뽑힌 문제 {picked}개) → 문제 만드는 중"})
                send({"type": "style", "used": bool(guide or note or notice), "files": len(info["files"]), "note": bool(note)})
            prompt = quiz_prompt(subject, (data.get("scope") or "").strip(), n, data.get("level", "보통"),
                                 data.get("qtype", "mix"), guide=guide, note=note, pool=pool, picks=picks, notice=notice)
            stream_claude(prompt, None, forward, QUIZ_SCHEMA, on_result=result.update, slot="quiz")
            qs = clean_questions((result.get("structured_output") or {}).get("questions") or [])
            if job_stopped("quiz"):
                raise Stopped()
            if qs:
                # 화면을 닫거나 다른 퀴즈를 보고 있어도 남도록 서버에서 바로 기록한다
                cfg = {k: data.get(k) for k in ("subject", "scope", "n", "level", "qtype", "style")}
                qs = [{**q, "user": None, "verdict": None} for q in qs]
                saved = quiz_save({"cfg": cfg, "qs": qs, "idx": 0, "phase": "answer", "styleUsed": bool(guide or note)})
                send({"type": "quiz", "questions": qs, "id": saved["id"], "title": saved["title"]})
            elif not result.get("is_error"):
                send({"type": "error", "message": "문제를 만들지 못했어요. 범위를 바꿔서 다시 해보세요."})
        except Stopped:  # 취소: 분석 중이었어도 출제로 넘어가지 않고, 만든 문제도 저장하지 않는다
            send({"type": "error", "message": "출제를 취소했어요."})
            send({"type": "done"})
        except Exception as exc:
            send({"type": "error", "message": f"출제 실패: {exc}"})
            send({"type": "done"})
        finally:
            with state_lock:
                if jobs.get("quiz") is job:
                    del jobs["quiz"]
        self.close_connection = True

    def _quiz_websolve(self):
        """퀴즈에서 '근거 없음' 문제 중 학생이 고른 것만 인터넷 검색을 켜고 다시 푼다. 결과는 퀴즈 기록에도 반영"""
        data = json.loads(self._body())
        path = record_path("quizzes", str(data.get("id", "")))
        rec = json.loads(path.read_text(encoding="utf-8"))
        qs = rec.get("qs") or []
        idxs = sorted({int(i) for i in data.get("idxs", []) if 0 <= int(i) < len(qs)})[:10]
        if not idxs:
            return self._json({"error": "찾을 문제가 없어요"}, 400)
        subject = safe_name((rec.get("cfg") or {}).get("subject", ""))
        if not self._stream_start("quiz"):
            return
        send = self._sender("quiz")
        result = {}

        def forward(ev):
            if ev["type"] not in ("text", "done", "session"):
                send(ev)
        try:
            stream_claude(websolve_prompt(subject, [(i, qs[i]) for i in idxs]), None, forward, WEBSOLVE_SCHEMA,
                          on_result=result.update, slot="quiz", kind="websolve", web=True)
            got = (result.get("structured_output") or {}).get("items") or []
            rec = json.loads(path.read_text(encoding="utf-8"))  # 그동안 푼 진행 상황이 저장됐을 수 있어 다시 읽는다
            updated = {}
            for it in got:
                i = it.get("i")
                if i not in idxs or i >= len(rec.get("qs", [])):
                    continue
                q = rec["qs"][i]
                q["answer"], q["explanation"] = str(it.get("answer", q.get("answer", ""))), str(it.get("explanation", ""))
                q["basis"] = it.get("basis") if it.get("basis") in ("자료", "인터넷") else "인터넷"
                q["sources"] = [u for u in (it.get("sources") or []) if str(u).startswith(("http://", "https://"))][:5]
                q["unsure"] = not it.get("confident", True)
                if q.get("type") == "mcq" and 0 <= int(it.get("answer_index", -1)) <= 3:
                    q["answer_index"] = int(it["answer_index"])
                updated[i] = {k: q.get(k) for k in ("answer", "answer_index", "explanation", "basis", "sources", "unsure")}
            if updated:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(path)
            send({"type": "websolve", "updated": updated})
            if not updated and not result.get("is_error"):
                send({"type": "error", "message": "답을 찾지 못했어요. 나중에 다시 해보세요."})
        except Exception as exc:
            send({"type": "error", "message": f"인터넷 찾기 실패: {exc}"})
        self.close_connection = True

    def _studio_generate(self):
        data = json.loads(self._body())
        subject = safe_name(data["subject"])
        kind = data.get("kind", "summary")
        if kind not in STUDIO_TYPES and kind != "custom":
            raise ValueError(f"알 수 없는 종류: {kind}")
        custom = (data.get("custom") or "").strip()
        if kind == "custom" and not custom:
            raise ValueError("만들 내용을 적어주세요")
        scope = (data.get("scope") or "").strip()
        if not self._stream_start("studio"):
            return
        sync_materials()
        send = self._sender("studio")
        result = {}

        def forward(ev):  # 진행 상황만 보여주고 중간 글은 숨긴다
            if ev["type"] != "text":
                send(ev)
        try:
            stream_claude(studio_prompt(subject, kind, scope, custom), None, forward,
                          DOC_SCHEMA, on_result=result.update, slot="studio")
            doc = result.get("structured_output") or {}
            if doc.get("markdown"):
                title = doc.get("title") or STUDIO_TYPES.get(kind, ("직접 요청",))[0]
                send({"type": "saved", "path": studio_save(subject, kind, scope or custom[:40], title, doc["markdown"]),
                      "title": title})
            elif not result.get("is_error"):
                send({"type": "error", "message": "자료를 만들지 못했어요. 범위를 좁혀서 다시 해보세요."})
        except Exception as exc:
            send({"type": "error", "message": f"만들기 실패: {exc}"})
            send({"type": "done"})
        self.close_connection = True

    def _chat(self):
        data = json.loads(self._body())
        message = (data.get("message") or "").strip()
        if not message:
            return self._json({"error": "빈 메시지"}, 400)
        # slot: chat(질문하기 화면) / ask(퀴즈·정리 자료에서 드래그해 여는 질문 창) — 서로 기다리지 않게 칸을 나눈다
        slot = "ask" if data.get("slot") == "ask" else "chat"
        if is_busy(slot):
            return self._json({"error": "이전 답변이 아직 진행 중이에요"}, 409)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        alive = True

        def send(obj):
            nonlocal alive
            global last_seen
            last_seen = time.time()
            if not alive:
                return
            try:
                self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
            except OSError:  # 화면이 닫힘 → 진행 중인 작업도 중단
                alive = False
                stop_claude(slot)

        sync_materials()  # 탐색기로 넣거나 지운 자료를 먼저 반영
        # 질문 창·질문하기(직접 입력한 질문): 앱이 근거 쪽을 미리 찾아 붙인다 (AI가 도구로 찾는 것보다 토큰이 적다)
        message = with_ground(message, data.get("ground"), send)
        session_id = data.get("session_id")
        engine = engines.load()["engine"]
        try:
            if session_id and engines.session_engine(session_id) != engine:
                # 다른 AI로 하던 대화: 이어갈 수 없으니 화면에 저장된 최근 대화를 붙여서 새로 시작
                send({"type": "tool", "label": f"{engines.current_name()}로 이어서 답해요 (최근 대화를 붙여 새로 시작)"})
                stream_claude(with_context(message, data.get("context") or []), None, send, slot=slot)
            elif not session_id:
                stream_claude(message, None, send, slot=slot)
            else:
                # 이어가기: 폴더를 옮겼거나 AI 쪽 대화가 사라졌으면 이어가기가 실패한다.
                # 실패를 바로 보여주지 않고, 화면에 저장된 최근 대화를 붙여서 새 대화로 다시 시작한다.
                held, got_text, result = [], {"v": False}, {}

                def guard(ev):
                    if ev["type"] == "text":
                        got_text["v"] = True
                    if not got_text["v"] and ev["type"] in ("error", "done"):
                        held.append(ev)
                        return
                    send(ev)
                stream_claude(message, session_id, guard, on_result=result.update, slot=slot)
                err = str(result.get("errors") or result.get("result") or "")
                # Claude는 "No conversation found"로 알 수 있고, 다른 엔진은 글 없이 실패하면 이어가기 실패로 본다
                # (로그인·한도 문제는 다시 해도 같은 오류가 나서 그대로 보인다)
                failed = not got_text["v"] and result.get("is_error") and (
                    "No conversation found" in err if engine == "claude"
                    else not re.search(r"login|auth|limit|quota|한도|로그인", err, re.I))
                if failed:
                    send({"type": "tool", "label": "이전 대화를 이어갈 수 없어서 최근 내용을 붙여 새로 시작해요"})
                    stream_claude(with_context(message, data.get("context") or []), None, send, slot=slot)
                else:
                    for ev in held:
                        send(ev)
        except Exception as exc:
            send({"type": "error", "message": f"AI 실행 실패: {exc}"})
            send({"type": "done", "session_id": session_id})
        self.close_connection = True

    # ── 경로 표: 주소 → 처리 메서드 (여러 주소가 한 메서드를 쓰면 path·url로 구분). /static/ 은 do_GET이 먼저 본다 ──
    GET_ROUTES = {
        "/": _get_index,
        "/index.html": _get_index,
        "/api/state": _get_state,
        "/api/ping": _get_ping,
        "/api/review": _get_review,
        "/api/style": _get_style,
        "/api/ai": _get_ai,
        "/api/chats": _get_chats,
        "/api/asks": _get_chats,
        "/api/weak/check": _get_weak_check,
        "/api/weak/log": _get_weak_log,
        "/api/chats/get": _get_chats_get,
        "/api/asks/get": _get_chats_get,
        "/api/askimg": _get_askimg,
        "/api/plan": _get_plan,
        "/api/plans/all": _get_plans_all,
        "/api/plans": _get_plans,
        "/api/quizzes": _get_quizzes,
        "/api/reviews": _get_reviews,
        "/api/quizzes/get": _get_quizzes_get,
        "/api/reviews/get": _get_quizzes_get,
        "/api/studio": _get_studio,
        "/api/studio/doc": _get_studio_doc,
        "/api/source": _get_source,
        "/api/page": _get_source,
        "/api/section": _get_source,
        "/api/pageimg": _get_source,
    }

    # POST: 없는 주소는 404, 처리 중 ValueError·KeyError·JSON 오류는 400
    POST_ROUTES = {
        "/api/chat": _post_chat,
        "/api/clip": _post_clip,
        "/api/shutdown": _post_shutdown,
        "/api/stop": _post_stop,
        "/api/iclass/login": _post_iclass_login,
        "/api/iclass/sync": _post_iclass_sync,
        "/api/notices/check": _post_notices_check,
        "/api/ai": _post_ai,
        "/api/onedrive": _post_onedrive,
        "/api/ai/login": _post_ai_login,
        "/api/grade": _post_grade,
        "/api/quiz/websolve": _post_quiz_websolve,
        "/api/quiz/generate": _post_quiz_generate,
        "/api/studio/generate": _post_studio_generate,
        "/api/studio/delete": _post_studio_delete,
        "/api/studio/rename": _post_studio_rename,
        "/api/quiz/grade": _post_quiz_grade,
        "/api/quiz/save": _post_quiz_save,
        "/api/card/delete": _post_card_delete,
        "/api/plan/make": _post_plan_make,
        "/api/plan/toggle": _post_plan_toggle,
        "/api/plan/delete": _post_plan_delete,
        "/api/subject": _post_subject,
        "/api/style/note": _post_style_note,
        "/api/style/reset": _post_style_reset,
        "/api/chats/save": _post_talk_save,
        "/api/asks/save": _post_talk_save,
        "/api/chats/rename": _post_talk_rename,
        "/api/asks/rename": _post_talk_rename,
        "/api/chats/delete": _post_talk_delete,
        "/api/asks/delete": _post_talk_delete,
        "/api/quizzes/save": _post_quizzes_save,
        "/api/reviews/save": _post_reviews_save,
        "/api/quizzes/rename": _post_quizzes_rename,
        "/api/reviews/rename": _post_quizzes_rename,
        "/api/quizzes/delete": _post_quizzes_delete,
        "/api/reviews/delete": _post_quizzes_delete,
        "/api/subject/order": _post_subject_order,
        "/api/subject/color": _post_subject_color,
        "/api/subject/summary": _post_subject_summary,
        "/api/subject/delete": _post_subject_delete,
        "/api/open-file": _post_open_file,
        "/api/open": _post_open,
        "/api/upload": _post_upload,
    }


def idle_watchdog(server: ThreadingHTTPServer) -> None:
    while True:
        time.sleep(15)
        if not is_busy() and time.time() - last_seen > IDLE_EXIT_SECONDS:
            server.shutdown()
            return


class ExclusiveServer(ThreadingHTTPServer):
    # Windows에서 SO_REUSEADDR이 켜져 있으면 서버 두 개가 같은 포트를 동시에 잡아서
    # 요청이 예전 서버로 갈 수 있다 → 포트를 독점하고, 이미 떠 있으면 시작하지 않는다
    allow_reuse_address = False

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main() -> None:
    MATERIALS.mkdir(exist_ok=True)
    try:
        server = ExclusiveServer(("127.0.0.1", PORT), Handler)
    except OSError:
        if sys.stdout:
            print(f"이미 다른 서버가 {PORT} 포트를 쓰고 있어요")
        return
    threading.Thread(target=idle_watchdog, args=(server,), daemon=True).start()
    threading.Thread(target=iclass_keepalive, daemon=True).start()
    if sys.stdout:  # pythonw로 실행되면 콘솔이 없음
        sys.stdout.reconfigure(encoding="utf-8")
        print(f"학습 튜터: http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    finally:
        server.server_close()  # 포트를 바로 놓아줘야 새 서버가 뜰 수 있다


if __name__ == "__main__":
    main()
