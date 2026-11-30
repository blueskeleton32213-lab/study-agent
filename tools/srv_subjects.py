"""과목: 순서·화면 상태(app_state)·OneDrive 스위치·삭제(휴지통)·자료 폴더 ↔ 추출 텍스트 맞추기.

app.py에서 나눠 옮긴 모듈 (동작 그대로). API 경로는 app.py의 Handler가 부른다."""
from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import engines
import onedrive_sync  # OneDrive 동기화 켜기/끄기 (사이드바)
import srs  # 복습 카드는 Claude 없이 직접 처리
from srv_core import ALLOWED_EXT, MATERIALS, ROOT, TEXTS, run_tool, safe_name, srs_lock
from srv_quiz import STYLES
from srv_sources import CACHE_HD
from srv_studio import STUDIO

ORDER_FILE = ROOT / "data" / "subject_order.json"


def load_order() -> list[str]:
    try:
        return json.loads(ORDER_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def save_order(order: list[str]) -> None:
    ORDER_FILE.parent.mkdir(parents=True, exist_ok=True)
    ORDER_FILE.write_text(json.dumps([safe_name(n) for n in order], ensure_ascii=False), encoding="utf-8")


COLOR_FILE = ROOT / "data" / "subject_colors.json"
N_COLORS = 8  # 화면의 과목 색 --s0 ~ --s7 (css/windows.css)
color_lock = threading.Lock()


def load_colors() -> dict[str, int]:
    try:
        return {k: int(v) % N_COLORS for k, v in json.loads(COLOR_FILE.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def save_colors(colors: dict[str, int]) -> None:
    COLOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    COLOR_FILE.write_text(json.dumps(colors, ensure_ascii=False), encoding="utf-8")


def assign_colors(names: list[str]) -> dict[str, int]:
    """과목마다 색 번호(0~7)를 고정한다. 순서를 바꿔도 색은 그대로.
    처음 보는 과목은 지금 순서 자리의 색(예전엔 순서대로 칠했으니 달력 색이 그대로 남음)이 비어 있으면 그 색, 아니면 가장 덜 쓴 색."""
    with color_lock:
        colors = load_colors()
        changed = False
        for i, name in enumerate(names):
            if name in colors:
                continue
            used = [colors[n] for n in names if n in colors]
            want = i % N_COLORS
            if want in used:
                want = min(range(N_COLORS), key=lambda c: (used.count(c), c))
            colors[name] = want
            changed = True
        if changed:
            save_colors(colors)
        return colors


def set_color(name: str, color: int) -> None:
    """사이드바 과목 우클릭 → 색 고르기"""
    if not 0 <= color < N_COLORS:
        raise ValueError("잘못된 색이에요")
    with color_lock:
        colors = load_colors()
        colors[safe_name(name)] = color
        save_colors(colors)


def forget_color(name: str) -> None:
    with color_lock:
        colors = load_colors()
        if colors.pop(name, None) is not None:
            save_colors(colors)


syncing = {"on": False}


def background_sync() -> bool:
    """어긋나 있으면 백그라운드에서 맞추기 시작. 맞추는 중이면 True."""
    if syncing["on"]:
        return True
    if not materials_out_of_sync():
        return False

    def work():
        try:
            sync_materials()
        finally:
            syncing["on"] = False
    syncing["on"] = True
    threading.Thread(target=work, daemon=True).start()
    return True


def app_state() -> dict:
    MATERIALS.mkdir(exist_ok=True)
    is_syncing = background_sync()
    with srs_lock:
        stats = srs.stats()
    subjects = []
    names = {p.name for p in MATERIALS.iterdir() if p.is_dir()} | set(stats)
    order = {n: i for i, n in enumerate(load_order())}  # 사용자가 정한 순서, 새 과목은 뒤에 이름순
    ordered = sorted(names, key=lambda n: (order.get(n, len(order)), n))
    colors = assign_colors(ordered)
    for name in ordered:
        folder = MATERIALS / name
        files = sorted(f.name for f in folder.rglob("*") if f.suffix.lower() in ALLOWED_EXT) if folder.exists() else []
        s = stats.get(name, {})
        subjects.append({"name": name, "color": colors[name], "files": files, "cards": s.get("카드수", 0),
                         "due": s.get("오늘복습", 0), "weak": s.get("자주틀린주제", [])[:3]})
    return {"subjects": subjects, "due": sum(s["due"] for s in subjects), "syncing": is_syncing,
            "ai": engines.current_name(), "onedrive": onedrive_sync.enabled(), "codeSync": take_code_sync()}


CODE_SYNC_FILE = ROOT / "local" / "code_sync.json"


def take_code_sync() -> str:
    """앱을 켤 때 launch.pyw가 남긴 코드 동기화 안내 (받아옴·실패 이유). 한 번 보여 주면 지운다."""
    try:
        msg = json.loads(CODE_SYNC_FILE.read_text(encoding="utf-8")).get("message", "")
        CODE_SYNC_FILE.unlink()
        return msg
    except Exception:
        return ""


onedrive_lock = threading.Lock()


def set_onedrive(on: bool) -> dict:
    """사이드바 「OneDrive 동기화」 스위치. 켜면 바로 한 번 맞춘다 (다른 컴퓨터 변경 받기 + 이 컴퓨터 변경 올리기)."""
    onedrive_sync.set_enabled(on)
    if not on:
        return {"ok": True, "onedrive": False, "message": "동기화를 껐어요. 이제 이 컴퓨터에만 저장해요."}
    with onedrive_lock:
        note = onedrive_sync.wake()  # OneDrive를 막 켰으면 받을 때까지 기다림 (15~60초, 카드 저장은 막지 않음)
        with srs_lock:  # 맞추는 동안 복습 카드를 쓰지 않게
            code = onedrive_sync.main()
    msg = onedrive_sync.last_message
    if note and note != msg:
        msg = f"{note}. {msg}"
    if code:
        msg += " (일부 파일은 다음 동기화 때 다시 시도해요)"
    return {"ok": True, "onedrive": True, "message": msg}


# ───────────────────────── 삭제 = Windows 휴지통으로 ─────────────────────────
def recycle(paths: list[Path]) -> None:
    """파일·폴더를 Windows 휴지통으로 보낸다 (휴지통에서 '복원'하면 원래 자리로 돌아감).
    Windows 셸 API(SHFileOperationW + FOF_ALLOWUNDO)를 써서 추가 설치가 필요 없다."""
    import ctypes
    from ctypes import wintypes

    paths = [p for p in paths if p.exists()]
    if not paths:
        return

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    # 여러 경로는 \0 으로 잇고 끝은 \0\0 (API 규칙)
    buf = ctypes.create_unicode_buffer("\0".join(str(p.resolve()) for p in paths) + "\0")
    op = SHFILEOPSTRUCTW(None, FO_DELETE, ctypes.cast(buf, wintypes.LPCWSTR), None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted or any(p.exists() for p in paths):
        raise ValueError(f"휴지통으로 옮기지 못했어요 (코드 {rc}). 탐색기나 다른 프로그램에서 파일이 열려 있으면 닫고 다시 해주세요.")


def subject_dirs(name: str) -> dict[str, Path]:
    return {"materials": MATERIALS / name, "texts": TEXTS / name, "studio": STUDIO / name,
            "cache_hd": CACHE_HD / name, "cache_pages": ROOT / "cache" / "pages" / name}


def subject_summary(name: str) -> dict:
    d = subject_dirs(name)
    files = [f for f in d["materials"].rglob("*") if f.is_file()] if d["materials"].exists() else []
    docs = list(d["studio"].glob("*.md")) if d["studio"].exists() else []
    with srs_lock:
        cards = sum(1 for c in srs.load() if c["subject"] == name)
    return {"name": name, "files": len(files), "cards": cards, "docs": len(docs)}


def subject_delete(name: str) -> dict:
    """과목을 Windows 휴지통으로 보낸다: 강의자료·추출 텍스트·스튜디오 자료·시험 스타일, 그리고 복습 카드 백업.
    쪽 이미지 캐시는 언제든 다시 만들 수 있어서 바로 지운다."""
    if not (MATERIALS / name).exists() and not any(c["subject"] == name for c in srs.load()):
        raise ValueError(f"없는 과목이에요: {name}")
    d = subject_dirs(name)
    with srs_lock:
        cards = srs.load()
        gone = [c for c in cards if c["subject"] == name]
        backup = None
        if gone:  # 카드 백업을 자료 폴더 안에 두면 폴더를 복원할 때 같이 돌아온다
            d["materials"].mkdir(parents=True, exist_ok=True)
            backup = d["materials"] / f"{name} 복습카드 백업.json"
            backup.write_text(json.dumps(gone, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            recycle([d["materials"], d["texts"], d["studio"], STYLES / f"{name}.json", STYLES / f"{name}.note.txt",
                     STYLES / f"{name}.notice.txt", STYLES.parent / "notices" / f"{name}.json",
                     STYLES.parent / "notices" / f"{name}.md", STYLES.parent / "syllabus" / f"{name}.md"])
        except ValueError:
            if backup and backup.exists():
                backup.unlink()
            raise
        if gone:
            srs.save([c for c in cards if c["subject"] != name])
    for key in ("cache_hd", "cache_pages"):
        shutil.rmtree(d[key], ignore_errors=True)
    forget_color(name)  # 같은 이름으로 다시 만들면 그때 빈 색을 새로 고름
    return {"ok": True, "cards": len(gone)}

# ───────────────────────── 자료 폴더 ↔ 추출 텍스트 맞추기 ─────────────────────────
sync_lock = threading.Lock()


def materials_out_of_sync() -> bool:
    """탐색기로 직접 넣은 파일(추출 안 됨·원본이 더 새것)이나 지운 파일(추출본만 남음)이 있으면 True."""
    received = onedrive_sync.received_files()
    for src in MATERIALS.rglob("*") if MATERIALS.exists() else []:
        if src.suffix.lower() in ALLOWED_EXT:
            md = TEXTS / src.relative_to(MATERIALS).with_suffix(".md")
            # 탐색기로 복사한 파일은 수정 시각이 옛날 그대로라, 복사된 시각(ctime)도 함께 본다.
            # OneDrive에서 받아 온 자료는 예외: 받을 때 ctime이 지금으로 바뀌지만 추출본도 같이 받아 오므로 수정 시각만 본다
            st = src.stat()
            rel = "materials/" + src.relative_to(MATERIALS).as_posix()
            got = onedrive_sync.same(received.get(rel), (st.st_size, int(st.st_mtime)))
            if not md.exists() or md.stat().st_mtime < (st.st_mtime if got else max(st.st_mtime, st.st_ctime)):
                return True
    for md in TEXTS.rglob("*.md") if TEXTS.exists() else []:
        rel = md.relative_to(TEXTS)
        if not any((MATERIALS / rel).with_suffix(ext).exists() for ext in ALLOWED_EXT):
            return True
    return False


def sync_materials() -> bool:
    """자료와 추출 텍스트가 어긋나 있으면 extract.py로 맞춘다 (새 파일 추출 + 지운 파일의 추출본 정리). 바뀌었으면 True."""
    with sync_lock:
        if not materials_out_of_sync():
            return False
        run_tool("extract.py")
        return True
