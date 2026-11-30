"""개인 자료 폴더(materials·texts·studio·data·cache·notes)를 OneDrive의 "학습 튜터 자료"와 맞춘다.

앱은 항상 이 컴퓨터(로컬) 폴더를 읽고 쓴다. 이 스크립트는 앱을 켤 때(다른 컴퓨터의 변경 받기)와
끌 때(이 컴퓨터의 변경 올리기) launch.pyw가 부른다. 터미널에서 직접 돌려도 된다:
    python tools/onedrive_sync.py

- 마지막으로 맞춘 상태(local/onedrive_sync.json)와 비교해서 어느 쪽에서 바뀌었는지 판단한다 (3방향).
  한쪽만 바뀌었으면 그쪽을 다른 쪽에 반영(새 파일·수정·삭제 모두).
- 양쪽 다 바뀌었으면 수정 시각이 늦은 쪽을 남기고, 진 쪽은 local/sync_backup/<시각>/ 에 보관한다.
  시험 계획표(data/plans/*.json)는 앱을 켤 때마다 다시 나눠 저장돼서 늘 양쪽이 바뀌므로,
  남긴 쪽에 진 쪽에서 체크한 칸을 합친다 (plan.merge_done).
- 다른 컴퓨터에서 지워져서 이 컴퓨터에서 지우는 파일도 local/sync_backup/ 으로 옮겨 둔다.
- 예전 방식(폴더가 OneDrive로 가는 정션)이면 정션을 풀고 OneDrive 내용을 로컬로 복사한다 (OneDrive 쪽은 그대로).
- cache/hd, cache/pages (원본 쪽 이미지), cache/clips (영역 질문 그림)는 다시 만들 수 있어서 동기화하지 않는다.
- OneDrive에 "학습 튜터 자료" 폴더가 없으면(처음 쓰는 사람) 로컬 폴더만 만들고 넘어간다.
  그 폴더를 OneDrive에 만들어 두면 다음 동기화 때 이 컴퓨터 자료가 전부 올라간다.
- 동기화 켜기/끄기는 컴퓨터마다 따로 (local/sync_settings.json, 앱 사이드바의 「OneDrive 동기화」).
  꺼져 있으면 아무것도 주고받지 않는다.
  켜져 있으면 컴퓨터의 OneDrive 프로그램이 꺼져 있을 때 같이 켠다 (그래야 클라우드와 실제로 주고받음).
  OneDrive가 막 켜졌으면(앱이 켰거나, 켜진 지 CLIENT_FRESH=300초 안) 다른 컴퓨터 변경을 클라우드에서 받을 때까지 기다린 뒤 맞춘다 (wait_for_remote). 아직 고른 적이 없으면 OneDrive 폴더가 있을 때 켜진 것으로 본다.
    python tools/onedrive_sync.py on | off | status
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive") / "학습 튜터 자료"
FOLDERS = ("materials", "texts", "studio", "data", "cache", "notes")
SKIP_DIRS = {"cache/hd", "cache/pages", "cache/clips"}
STATE = ROOT / "local" / "onedrive_sync.json"
BACKUP = ROOT / "local" / "sync_backup"
LOG = ROOT / "local" / "onedrive_sync.log"
SETTINGS = ROOT / "local" / "sync_settings.json"
DIR = (-1, 0)  # 폴더는 '있다/없다'만 본다
TMP_PREFIX = ".~sync-"

Stat = tuple[int, int]  # (크기, 수정 시각 초)
last_message = ""  # 마지막 로그 한 줄 (앱이 결과를 보여 줄 때 쓴다)
client_note = ""  # 이번에 OneDrive 프로그램을 켰거나 못 켰을 때 한 줄 (앱 토스트 앞에 붙인다)
CLIENT_FRESH = 300  # OneDrive가 켜진 지 이 초 안이면 '막 켜짐'으로 보고 받을 때까지 기다린다
_waited_at = float("-inf")  # 마지막으로 wait_for_remote를 끝낸 때 (time.monotonic)


_received_cache: tuple[float, dict[str, Stat]] = (-1.0, {})


def received_files() -> dict[str, Stat]:
    """OneDrive에서 받아 온 뒤 이 컴퓨터에서 바뀌지 않은 파일들 {상대경로: (크기, 수정 시각)}.
    받아 오면 파일을 만든 시각(ctime)이 지금으로 바뀌어서, 앱이 '탐색기로 새로 넣은 자료'로 착각하지 않게 쓴다."""
    global _received_cache
    try:
        mtime = STATE.stat().st_mtime
        if mtime != _received_cache[0]:
            data = json.loads(STATE.read_text(encoding="utf-8")).get("received", {})
            _received_cache = (mtime, {k: tuple(v) for k, v in data.items()})
        return _received_cache[1]
    except Exception:
        return {}


def enabled() -> bool:
    """이 컴퓨터에서 OneDrive 동기화를 켰는지. 고른 적이 없으면 OneDrive 폴더가 있을 때 켜짐."""
    try:
        return bool(json.loads(SETTINGS.read_text(encoding="utf-8"))["enabled"])
    except Exception:
        return REMOTE.is_dir()


def set_enabled(on: bool) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"enabled": bool(on)}), encoding="utf-8")


def client_exe() -> Path | None:
    """이 컴퓨터에 설치된 OneDrive 프로그램 (사용자 설치 → 전체 설치 순)."""
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not base:
            continue
        for sub in (r"Microsoft\OneDrive\OneDrive.exe", r"Microsoft OneDrive\OneDrive.exe"):
            p = Path(base) / sub
            if p.is_file():
                return p
    return None


def client_pids() -> list[int] | None:
    """돌고 있는 OneDrive 프로그램의 PID들. 확인을 못 하면 None."""
    import csv
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OneDrive.exe", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return None
    return [int(row[1]) for row in csv.reader(out.splitlines())
            if len(row) > 1 and row[0].lower() == "onedrive.exe" and row[1].isdigit()]


def client_running() -> bool:
    pids = client_pids()
    return pids is None or bool(pids)  # 확인을 못 하면 괜히 또 띄우지 않는다


def client_started_at() -> float | None:
    """OneDrive 프로그램이 켜진 시각 (epoch 초). 여러 개면 가장 먼저 켜진 것. 모르면 None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    times = []
    for pid in client_pids() or []:
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            ft = [wintypes.FILETIME() for _ in range(4)]  # 만든 시각·끝난 시각·커널·사용자
            if k32.GetProcessTimes(wintypes.HANDLE(h), *[ctypes.byref(f) for f in ft]):
                ticks = (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime  # 1601년부터 100ns 단위
                times.append(ticks / 1e7 - 11644473600)
        finally:
            k32.CloseHandle(h)
    return min(times) if times else None


def should_wait(started: bool) -> bool:
    """OneDrive가 막 켜졌으면(앱이 켰든, 컴퓨터를 켤 때 저절로 켜졌든) 클라우드에서 받을 때까지 기다려야 한다.
    컴퓨터를 켜자마자 앱을 열면 OneDrive는 이미 켜져 있어도 아직 받는 중이라, 안 기다리면 '바뀐 것 없음'으로 끝난다.
    방금 기다렸으면(사이드바 스위치: wake → main) 또 기다리지 않는다."""
    if time.monotonic() - _waited_at < CLIENT_FRESH:
        return False
    if started:
        return True
    at = client_started_at()
    return at is not None and time.time() - at < CLIENT_FRESH


def ensure_client(log) -> bool:
    """동기화가 켜져 있으면 컴퓨터의 OneDrive 프로그램도 켜 둔다. 이번에 켰으면 True.
    이 스크립트는 'OneDrive 폴더'와 맞출 뿐이라, 프로그램이 꺼져 있으면 클라우드(다른 컴퓨터)와 실제로 주고받지 않는다."""
    global client_note
    client_note = ""
    if sys.platform != "win32" or client_running():
        return False
    exe = client_exe()
    if not exe:
        client_note = "이 컴퓨터에 OneDrive 프로그램이 없어서 켜지 못했어요 (OneDrive 폴더와만 맞춰요)"
        log(client_note)
        return False
    import subprocess
    try:
        subprocess.Popen([str(exe), "/background"], close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        client_note = "꺼져 있던 OneDrive 프로그램을 켰어요"
        log(client_note)
        return True
    except OSError as exc:
        client_note = f"OneDrive 프로그램을 켜지 못했어요: {exc}"
        log(client_note)
        return False


def wait_for_remote(log, least: float = 15, quiet: float = 6, most: float = 60) -> None:
    """막 켠 OneDrive가 다른 컴퓨터의 변경을 클라우드에서 받을 시간을 준다.
    안 기다리면 받기 전의 OneDrive 폴더와 맞춰서 '받을 것 없음'으로 끝나고, 그 사이 앱이 고친 파일과 나중에 충돌한다.
    받는 동안은 폴더가 계속 바뀌므로 최소 least초 뒤 quiet초 동안 그대로면(길어도 most초) 넘어간다."""
    global _waited_at
    start = still = time.monotonic()
    last = scan(REMOTE)
    while True:
        time.sleep(2)
        now = time.monotonic()
        cur = scan(REMOTE)
        if cur != last:
            last, still = cur, now
        if now - start >= most or (now - start >= least and now - still >= quiet):
            break
    _waited_at = time.monotonic()
    log(f"막 켜진 OneDrive가 클라우드에서 받을 때까지 {round(now - start)}초 기다렸어요")


def skip_file(name: str) -> bool:
    low = name.lower()
    return name.startswith(("~$", TMP_PREFIX)) or low.endswith(".tmp") or low == "desktop.ini"


def scan(base: Path) -> dict[str, Stat]:
    out: dict[str, Stat] = {}
    for top in FOLDERS:
        start = base / top
        if not start.is_dir():
            continue
        out[top] = DIR
        for dirpath, dirnames, filenames in os.walk(start):
            d = Path(dirpath)
            reld = d.relative_to(base).as_posix()
            dirnames[:] = [n for n in dirnames if f"{reld}/{n}" not in SKIP_DIRS and n != "__pycache__"]
            for n in dirnames:
                out[f"{reld}/{n}"] = DIR
            for n in filenames:
                if skip_file(n):
                    continue
                try:
                    st = (d / n).stat()
                except OSError:
                    continue
                out[f"{reld}/{n}"] = (st.st_size, int(st.st_mtime))
    return out


def same(a: Stat | None, b: Stat | None) -> bool:
    if a is None or b is None:
        return a is b
    if a == DIR or b == DIR:
        return a == b
    return a[0] == b[0] and abs(a[1] - b[1]) <= 2  # OneDrive를 거치면 시각이 1~2초 어긋날 수 있다


def stat_of(p: Path) -> Stat:
    if p.is_dir():
        return DIR
    st = p.stat()
    return (st.st_size, int(st.st_mtime))


def copy(src: Path, dst: Path) -> Stat:
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        return DIR
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(TMP_PREFIX + dst.name)
    shutil.copy2(src, tmp)  # 수정 시각도 그대로
    os.replace(tmp, dst)    # 중간에 끊겨도 반쯤 쓴 파일이 남지 않게
    return stat_of(dst)


class Sync:
    def __init__(self, log) -> None:
        self.log = log
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.received: dict[str, Stat] = {}  # OneDrive에서 받은 파일 (앱이 '새로 넣은 자료'로 보고 다시 추출하지 않게)
        self.counts = {"올림": 0, "받음": 0, "지움(OneDrive)": 0, "지움(이 컴퓨터)": 0, "충돌": 0, "실패": 0}

    def receive(self, rel: str) -> Stat:
        st = copy(REMOTE / rel, ROOT / rel)
        if st != DIR:
            self.received[rel] = st
        return st

    def backup(self, rel: str, src: Path, move: bool) -> None:
        dst = BACKUP / self.stamp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(src, dst)
        else:
            shutil.copy2(src, dst)

    def remove(self, side: Path, rel: str, dirs: list[tuple[Path, str]]) -> None:
        p = side / rel
        if p.is_dir():
            dirs.append((p, rel))  # 폴더는 안의 파일을 다 정리한 뒤에 (비었을 때만) 지운다
        elif p.exists():
            if side == ROOT:
                self.backup(rel, p, move=True)
            else:
                p.unlink()  # OneDrive에서 지운 파일은 OneDrive 휴지통에서 되살릴 수 있다

    def conflict(self, rel: str, l: Stat, r: Stat) -> Stat:
        """양쪽 다 고친 파일: 늦게 고친 쪽을 남기고 진 쪽은 보관 (계획표는 진 쪽 체크를 합침)"""
        self.counts["충돌"] += 1
        if l[1] >= r[1]:
            self.backup(rel, REMOTE / rel, move=False)
            res = copy(ROOT / rel, REMOTE / rel)
            self.log(f"[충돌] {rel}: 이 컴퓨터 것을 남김 (OneDrive 것은 sync_backup/{self.stamp})")
        else:
            self.backup(rel, ROOT / rel, move=False)
            res = self.receive(rel)
            self.log(f"[충돌] {rel}: OneDrive 것을 남김 (이 컴퓨터 것은 sync_backup/{self.stamp})")
        return self.merge_plan(rel) or res

    def merge_plan(self, rel: str) -> Stat | None:
        """충돌한 계획표: 남긴 쪽(이제 양쪽이 같음)에 진 쪽(백업)에서 체크한 칸을 합쳐 양쪽에 다시 쓴다.
        합친 게 없거나 계획표가 아니면 None."""
        if not (rel.startswith("data/plans/") and rel.endswith(".json")):
            return None
        import plan
        try:
            keep = json.loads((ROOT / rel).read_text(encoding="utf-8"))
            lost = json.loads((BACKUP / self.stamp / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            n = plan.merge_done(keep, lost)
        except (KeyError, TypeError, AttributeError) as exc:  # 모양이 다른 계획 파일 → 합치지 않고 늦은 쪽만 남김
            self.log(f"[합침 못 함] {rel}: {exc!r}")
            return None
        if not n:
            return None
        tmp = (ROOT / rel).with_name(TMP_PREFIX + Path(rel).name)
        tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, ROOT / rel)
        self.log(f"[합침] {rel}: 다른 쪽에서 체크한 {n}칸을 합쳤어요")
        return copy(ROOT / rel, REMOTE / rel)

    def run(self) -> int:
        try:
            saved = json.loads(STATE.read_text(encoding="utf-8"))
            base: dict[str, Stat] = {k: tuple(v) for k, v in saved["files"].items()}
            received_before = {k: tuple(v) for k, v in saved.get("received", {}).items()}
        except Exception:
            base, received_before = {}, {}
        local, remote = scan(ROOT), scan(REMOTE)
        new: dict[str, Stat] = {}
        dirs_local: list[tuple[Path, str]] = []
        dirs_remote: list[tuple[Path, str]] = []
        for rel in sorted(set(local) | set(remote) | set(base), key=lambda p: (p.count("/"), p)):
            l, r, b = local.get(rel), remote.get(rel), base.get(rel)
            cl, cr = not same(l, b), not same(r, b)
            try:
                if not cl and not cr:
                    res = l
                elif cl and not cr:  # 이 컴퓨터에서만 바뀜 → OneDrive에 반영
                    if l is None:
                        self.remove(REMOTE, rel, dirs_remote); res = None
                        self.counts["지움(OneDrive)"] += r != DIR
                    else:
                        res = copy(ROOT / rel, REMOTE / rel); self.counts["올림"] += l != DIR
                elif cr and not cl:  # 다른 컴퓨터(OneDrive)에서만 바뀜 → 이 컴퓨터에 반영
                    if r is None:
                        self.remove(ROOT, rel, dirs_local); res = None
                        self.counts["지움(이 컴퓨터)"] += l != DIR
                    else:
                        res = self.receive(rel); self.counts["받음"] += r != DIR
                elif same(l, r):
                    res = l
                elif l is None:
                    res = self.receive(rel); self.counts["받음"] += 1
                elif r is None:
                    res = copy(ROOT / rel, REMOTE / rel); self.counts["올림"] += 1
                elif DIR in (l, r):
                    self.log(f"[건너뜀] 한쪽은 폴더, 한쪽은 파일: {rel}"); res = b
                else:  # 양쪽 다 고침
                    res = self.conflict(rel, l, r)
            except OSError as exc:  # 열려 있거나 OneDrive가 잡고 있는 파일 → 다음에 다시
                self.counts["실패"] += 1
                self.log(f"[실패] {rel}: {exc}")
                res = b
            if res is not None:
                new[rel] = res
        for dirs in (dirs_local, dirs_remote):
            for p, rel in sorted(dirs, key=lambda x: -x[1].count("/")):
                try:
                    p.rmdir()
                except OSError:  # 안에 새 파일이 생긴 폴더는 남긴다
                    if p.is_dir() and (ROOT / rel).is_dir() and (REMOTE / rel).is_dir():
                        new[rel] = DIR
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        # 받은 파일 기록: 그 뒤로 이 컴퓨터에서 바뀌지 않은 것만 남긴다
        received = {k: v for k, v in received_before.items() if k in new and same(new[k], v)} | self.received
        tmp.write_text(json.dumps({"when": self.stamp, "files": new, "received": received}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, STATE)
        done = ", ".join(f"{k} {v}" for k, v in self.counts.items() if v)
        self.log(f"동기화 끝: {done or '바뀐 것 없음'}")
        return 1 if self.counts["실패"] else 0


def migrate(log) -> None:
    """예전 방식(OneDrive로 가는 정션)이면 정션을 풀고 OneDrive 내용을 로컬 폴더로 복사한다."""
    for top in FOLDERS:
        here = ROOT / top
        if not os.path.isjunction(here):
            continue
        os.rmdir(here)  # 정션(바로가기)만 지운다. OneDrive 쪽 파일은 그대로
        src = REMOTE / top
        if src.is_dir():
            shutil.copytree(src, here, ignore=lambda d, names: [
                n for n in names if skip_file(n) or n == "__pycache__"
                or f"{Path(d, n).relative_to(REMOTE).as_posix()}" in SKIP_DIRS])
        else:
            here.mkdir()
        log(f"{top}: OneDrive 정션 → 로컬 폴더로 바꿈")


def log(msg: str) -> None:
    global last_message
    last_message = msg
    LOG.parent.mkdir(parents=True, exist_ok=True)
    out = sys.stdout
    if out:
        try:
            out.reconfigure(encoding="utf-8")
            print(msg, file=out)
        except Exception:
            pass
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def wake() -> str:
    """동기화가 켜져 있으면 OneDrive 프로그램을 켜고, 막 켰으면 클라우드에서 받을 때까지 기다린다.
    앱 사이드바 스위치는 이걸 잠금(복습 카드 저장) 밖에서 먼저 불러, 기다리는 동안 카드 저장이 막히지 않게 한다.
    돌려주는 값: 켰거나 못 켰을 때 한 줄 (없으면 빈 문자열)"""
    if enabled():
        started = ensure_client(log)
        if REMOTE.is_dir() and should_wait(started):
            wait_for_remote(log)
    return client_note


def main() -> int:
    started = enabled() and ensure_client(log)  # 스위치를 켤 때·앱을 켜고 끌 때마다: OneDrive 프로그램도 켜져 있게
    if not REMOTE.is_dir():
        # 처음 쓰는 사람·OneDrive를 안 쓰는 컴퓨터: 이 컴퓨터에만 저장하고 그대로 쓴다.
        # 나중에 OneDrive에 '학습 튜터 자료' 폴더를 만들면 다음 동기화부터 거기로 올라간다.
        for top in FOLDERS:
            if not os.path.isjunction(ROOT / top):
                (ROOT / top).mkdir(exist_ok=True)
        log(f"OneDrive에 '학습 튜터 자료' 폴더가 없어서 이 컴퓨터에만 저장해요 (동기화 안 함): {REMOTE}")
        return 0
    migrate(log)  # 켜짐·꺼짐과 상관없이: 정션이면 앱이 OneDrive에 바로 쓰게 되므로 로컬 폴더로 바꾼다
    if not enabled():
        log("OneDrive 동기화가 꺼져 있어서 이 컴퓨터에만 저장해요 (앱 사이드바 「OneDrive 동기화」로 켜기)")
        return 0
    if should_wait(started):
        wait_for_remote(log)
    return Sync(log).run()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("on", "off"):
        set_enabled(cmd == "on")
        print(f"OneDrive 동기화를 {'켰어요' if cmd == 'on' else '껐어요'}")
        if cmd == "off":
            sys.exit(0)
    elif cmd == "status":
        print(f"OneDrive 동기화: {'켜짐' if enabled() else '꺼짐'} ({REMOTE}{'' if REMOTE.is_dir() else ' 없음'})")
        sys.exit(0)
    sys.exit(main())
