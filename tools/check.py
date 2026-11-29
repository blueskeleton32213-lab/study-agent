"""코드 검사기: 커밋 전에 효율·충돌/버그·가독성·안전을 기계적으로 검사한다.

    python tools/check.py           # 커밋에 담은(staged) 변경. 담은 게 없으면 작업 중인 변경 전체
    python tools/check.py --all     # 모든 코드 (기존 코드 경고까지)
    python tools/check.py --verbose # 종류별로 줄이지 않고 전부 출력
    python tools/check.py --setup   # Ruff·ESLint 설치 + git 커밋 훅 연결 (컴퓨터마다 한 번)

결과: ✘ 오류(커밋을 막음) · ⚠ 경고(알리기만) · ℹ 정보(영향 범위 등, AI 검수자 참고용)
기준값·오탐 예외는 tools/check_rules.json. 기존 코드는 기준선으로 두고 **바꾼 줄에 걸린 것만** 보고한다
(파일 전체를 봐야 하는 연결·중복 선언 검사는 항상 전체).
오류가 있으면 종료 코드 1 → .githooks/pre-commit이 커밋을 멈춘다. 급하면 git commit --no-verify.
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tokenize
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "tools" / "static"
LINT = ROOT / "tools" / "lint"
ESLINT = LINT / "node_modules" / "eslint" / "bin" / "eslint.js"
R = json.loads((ROOT / "tools" / "check_rules.json").read_text(encoding="utf-8"))
IGNORE = R.get("ignore", {})

FORBIDDEN_DIRS = ("materials/", "texts/", "studio/", "data/", "cache/", "notes/", "local/", "휴지통/")
FORBIDDEN_FILES = re.compile(r"(^|/)(\.env[^/]*|iclass_state\.json|ai\.json|cards\.json)$|__selftest|\.(orig|bak|tmp|rej)$")
SECRETS = [(re.compile(p), n) for p, n in [
    (r"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic API 키"), (r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{32,}", "OpenAI API 키"),
    (r"AIza[0-9A-Za-z_\-]{35}", "Google API 키"), (r"gh[pousr]_[A-Za-z0-9]{36,}", "GitHub 토큰"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "개인 키"),
    (r"(?i)(password|passwd|비밀번호)\s*[:=]\s*[\"'][^\"'\s]{4,}[\"']", "비밀번호 문자열")]]
CODE_EXT = {".py", ".pyw", ".js", ".mjs", ".css", ".html"}


# ── 결과 모으기 ──
class Report:
    ICON = {"error": "✘", "warn": "⚠", "info": "ℹ"}

    def __init__(self):
        self.items: list[tuple[str, str, str, str]] = []  # (등급, 분류, 위치, 내용)
        self.notes: list[str] = []
        self.verbose = False

    def add(self, level: str, cat: str, where: str, msg: str):
        self.items.append((level, cat, where, msg))

    def print(self) -> int:
        n = {k: sum(1 for i in self.items if i[0] == k) for k in self.ICON}
        print(f"✘ 오류 {n['error']}   ⚠ 경고 {n['warn']}   ℹ 정보 {n['info']}")
        for note in self.notes:
            print(f"  · {note}")
        seen: dict[tuple[str, str], int] = defaultdict(int)
        for level in ("error", "warn", "info"):
            for lv, cat, where, msg in self.items:
                if lv != level:
                    continue
                seen[(lv, cat)] += 1
                if lv != "error" and not self.verbose and seen[(lv, cat)] > R["max_reports_per_kind"] * 3:
                    continue
                print(f"{self.ICON[lv]} {cat:<4} {where}  {msg}")
        cut = {} if self.verbose else {k: v - R["max_reports_per_kind"] * 3 for k, v in seen.items() if k[0] != "error" and v > R["max_reports_per_kind"] * 3}
        for (lv, cat), extra in cut.items():
            print(f"  … {self.ICON[lv]} {cat} {extra}건 더 (--verbose 로 전체)")
        if not self.items:
            print("✔ 걸린 것 없음")
        return 1 if n["error"] else 0


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def git(*args: str) -> str:
    r = run(["git", *args])
    return r.stdout if r.returncode == 0 else ""


def rel(p: Path | str) -> str:
    p = Path(p)
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def read(path: str) -> str:
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# ── 무엇을 검사할지: 바뀐 파일과 바뀐 줄 ──
def parse_diff(text: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    cur = None
    for line in text.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            if cur:
                changed.setdefault(cur, set())
        elif line.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            start, cnt = int(m.group(1)), int(m.group(2) or 1)
            changed[cur].update(range(start, start + cnt))
    return changed


def is_code(path: str) -> bool:
    return (Path(path).suffix in CODE_EXT and not path.startswith(("tools/static/vendor/", "tools/lint/node_modules/"))
            and not path.endswith("package-lock.json"))


def collect(mode: str, rep: Report) -> tuple[dict[str, set[int] | None], list[str]]:
    """{파일: 바뀐 줄 번호(None = 전부)}, 새로 담긴 파일 이름 전체(코드 아닌 것도)."""
    if mode == "all":
        files = git("ls-files").splitlines() + git("ls-files", "--others", "--exclude-standard").splitlines()
        rep.notes.append("모든 코드 검사 (--all)")
        return {f: None for f in files if is_code(f) and (ROOT / f).exists()}, files
    staged = git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines()
    if staged:
        changed: dict[str, set[int] | None] = dict(parse_diff(git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR")))
        partly = set(staged) & set(git("diff", "--name-only").splitlines())
        rep.notes.append(f"커밋에 담은 파일 {len(staged)}개 검사")
        if partly:
            rep.notes.append("일부만 담은 파일은 작업 폴더 내용으로 검사: " + ", ".join(sorted(partly)))
        names = staged
    else:
        changed = dict(parse_diff(git("diff", "HEAD", "-U0", "--no-color", "--diff-filter=ACMR")))
        untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
        changed.update({f: None for f in untracked})
        names = list(changed)
        rep.notes.append(f"커밋에 담은 게 없어 작업 중인 변경 {len(names)}개 파일 검사")
    return {f: v for f, v in changed.items() if is_code(f) and (ROOT / f).exists()}, names


def hit(changed: dict, path: str, a: int, b: int | None = None) -> bool:
    """path의 a~b줄 중 하나라도 바뀌었는지 (None = 파일 전체가 대상)."""
    if path not in changed:
        return False
    lines = changed[path]
    return lines is None or any(x in lines for x in range(a, (b or a) + 1))


# ── 안전: 비밀·올리면 안 되는 파일·임시 파일 ──
def check_safety(names: list[str], changed: dict, mode: str, rep: Report):
    for f in names:
        if f.startswith(FORBIDDEN_DIRS):
            rep.add("error", "안전", f, "개인 자료·기록 폴더는 커밋하지 않음 (.gitignore 대상)")
        elif FORBIDDEN_FILES.search(f):
            rep.add("error", "안전", f, "비밀·임시 파일로 보임 — 커밋에서 빼기")
    targets = names if mode != "all" else list(changed)
    for f in targets:
        p = ROOT / f
        if not p.is_file() or p.stat().st_size > 2_000_000 or f.startswith("tools/static/vendor/"):
            continue
        for i, line in enumerate(read(f).splitlines(), 1):
            if f in changed and not hit(changed, f, i):
                continue
            for rx, what in SECRETS:
                if rx.search(line):
                    rep.add("error", "안전", f"{f}:{i}", f"{what}로 보이는 값 — 코드에 넣지 말고 data/ai.json 등 개인 설정으로")


# ── 문법 ──
def check_syntax(changed: dict, rep: Report):
    node = shutil.which("node")
    for f in changed:
        if f.endswith((".py", ".pyw")):
            try:
                compile(read(f), f, "exec")
            except SyntaxError as e:
                rep.add("error", "문법", f"{f}:{e.lineno}", e.msg)
        elif f.endswith((".js", ".mjs")) and node:
            r = run([node, "--check", f])
            if r.returncode:
                m = re.search(r":(\d+)\n", r.stderr)
                msg = next((x for x in r.stderr.splitlines() if "Error" in x), r.stderr.strip()[:120])
                rep.add("error", "문법", f"{f}:{m.group(1) if m else '?'}", msg)


# ── Ruff (Python) ──
RUFF_ERR = {"E999", "F821", "F822", "F823", "F704", "F706", "F701", "F702"}


def check_ruff(changed: dict, rep: Report):
    py = [f for f in changed if f.endswith((".py", ".pyw"))]
    if not py:
        return
    r = run([sys.executable, "-m", "ruff", "check", "--output-format", "json", "--no-cache", "--select", "E9,F,B,C901",
             "--config", f"lint.mccabe.max-complexity={R['complexity']}", *py])
    if "No module named ruff" in r.stderr:
        rep.notes.append("Ruff 없음 → Python 정적 검사 건너뜀 (python tools/check.py --setup)")
        return
    try:
        found = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        rep.notes.append("Ruff 결과를 읽지 못함: " + r.stderr.strip()[:120])
        return
    for m in found:
        f, a = rel(m["filename"]), m["location"]["row"]
        b = m.get("end_location", {}).get("row", a)
        code = m.get("code") or "E999"
        if code == "C901":  # 함수 머리에 붙으니 함수 전체 범위로 본다
            b = py_func_end(f, a) or b
        if not hit(changed, f, a, b):
            continue
        if code in RUFF_ERR:
            rep.add("error", "버그", f"{f}:{a}", f"{m['message']} [{code}]")
        elif code == "C901":
            rep.add("warn", "가독", f"{f}:{a}", f"{m['message']} — 함수를 나누면 읽기·테스트가 쉬움 [{code}]")
        elif code.startswith("B"):
            rep.add("warn", "버그", f"{f}:{a}", f"{m['message']} [{code}]")
        else:
            rep.add("warn", "가독", f"{f}:{a}", f"{m['message']} [{code}]")


_py_trees: dict[str, ast.Module | None] = {}


def py_tree(f: str):
    if f not in _py_trees:
        try:
            _py_trees[f] = ast.parse(read(f))
        except SyntaxError:
            _py_trees[f] = None
    return _py_trees[f]


def py_funcs(f: str):
    t = py_tree(f)
    return [n for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] if t else []


def py_func_end(f: str, line: int) -> int | None:
    return next((n.end_lineno for n in py_funcs(f) if n.lineno == line), None)


BLOCKS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.Match)


def depth(node, d=0) -> int:
    best = d
    for c in ast.iter_child_nodes(node):
        if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        best = max(best, depth(c, d + isinstance(c, BLOCKS)))
    return best


EXPENSIVE_PY = {"open", "read_text", "read_bytes", "write_text", "loads", "load", "dumps", "dump", "compile", "run", "Popen", "glob", "rglob"}


def check_python_metrics(changed: dict, rep: Report):
    for f in [f for f in changed if f.endswith((".py", ".pyw"))]:
        for fn in py_funcs(f):
            if not hit(changed, f, fn.lineno, fn.end_lineno):
                continue
            n = fn.end_lineno - fn.lineno + 1
            if n > R["func_lines"]:
                rep.add("warn", "가독", f"{f}:{fn.lineno}", f"함수 {fn.name} {n}줄 (기준 {R['func_lines']}) — 나눌 수 있는지")
            d = depth(fn)
            if d > R["max_depth"]:
                rep.add("warn", "가독", f"{f}:{fn.lineno}", f"함수 {fn.name} 중첩 {d}단 (기준 {R['max_depth']}) — 일찍 return·작은 함수로")
            # 위치로 넘기는 인자만 센다 (`*` 뒤 키워드 전용은 부르는 쪽에서 이름이 보이니 괜찮음)
            positional = len(fn.args.posonlyargs) + len(fn.args.args) - (1 if fn.args.args and fn.args.args[0].arg in ("self", "cls") else 0)
            if positional > R["max_params"]:
                rep.add("warn", "가독", f"{f}:{fn.lineno}",
                        f"함수 {fn.name} 위치 인자 {positional}개 (기준 {R['max_params']}) — 옵션은 `*` 뒤 키워드 전용으로, 또는 묶어서")
        t = py_tree(f)
        if not t:
            continue
        warned = set()
        for loop in [n for n in ast.walk(t) if isinstance(n, (ast.For, ast.While, ast.AsyncFor))]:
            for c, name in loop_invariant_calls(loop):
                if (c.lineno, name) not in warned and hit(changed, f, c.lineno):
                    warned.add((c.lineno, name))
                    rep.add("warn", "효율", f"{f}:{c.lineno}", f"반복할 때마다 같은 {name}()를 다시 함 — 반복 밖에서 한 번만")


def loop_invariant_calls(loop):
    """반복문 안의 비싼 호출 중, 인자가 반복마다 바뀌는 이름을 하나도 안 쓰는 것 (= 밖으로 뺄 수 있음)."""
    varying = {n.id for n in ast.walk(loop) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    once = {id(n) for n in ast.walk(loop.iter)} if isinstance(loop, (ast.For, ast.AsyncFor)) else set()  # for … in X 의 X는 한 번만 실행
    for c in ast.walk(loop):
        if c is loop or id(c) in once or not isinstance(c, ast.Call):
            continue
        name = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
        if name not in EXPENSIVE_PY or not (c.args or c.keywords):
            continue
        used = {n.id for a in [*c.args, *(k.value for k in c.keywords), c.func] for n in ast.walk(a) if isinstance(n, ast.Name)}
        if not used & varying:
            yield c, name


# ── ESLint (화면 JS) ──
ES_CAT = {"no-restricted-syntax": "효율", "no-await-in-loop": "효율", "complexity": "가독", "max-depth": "가독",
          "max-lines-per-function": "가독", "max-params": "가독", "max-nested-callbacks": "가독", "no-unused-vars": "가독"}
ES_RANGE = {"complexity", "max-lines-per-function", "max-params"}  # 함수 머리에 붙는 것: 함수 전체 범위로 본다


def check_eslint(changed: dict, rep: Report):
    js = [f for f in changed if f.startswith("tools/static/js/") and f.endswith(".js")]
    if not js:
        return
    node = shutil.which("node")
    if not node or not ESLINT.exists():
        rep.notes.append("ESLint 없음 → 화면 JS 정적 검사 건너뜀 (python tools/check.py --setup)")
        return
    r = run([node, str(ESLINT), "-c", str(LINT / "eslint.config.mjs"), "--format", "json", "--no-warn-ignored", *js])
    try:
        found = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        rep.notes.append("ESLint 결과를 읽지 못함: " + (r.stderr or r.stdout).strip()[:160])
        return
    # 「반복문 안 …」 규칙은 esquery가 함수 경계를 못 가려서, 실제 파서로 뽑은 반복문 안 호출 줄만 남긴다
    facts = js_facts(js, Report()) or {}
    in_loop = {(x["file"], x["line"]) for x in facts.get("loopCalls", [])}
    for res in found:
        f = rel(res["filePath"])
        for m in res["messages"]:
            a = m.get("line", 1)
            b = m.get("endLine", a) if m.get("ruleId") in ES_RANGE else a
            if not hit(changed, f, a, b):
                continue
            if m.get("ruleId") == "no-restricted-syntax" and facts and (f, a) not in in_loop:
                continue
            rule = m.get("ruleId") or "parse"
            cat = ES_CAT.get(rule, "버그")
            level = "error" if m["severity"] == 2 else "warn"
            if rule == "no-undef":
                cat, msg = "충돌", f"{m['message']} — 오타이거나 지워진/아직 안 만든 이름 [{rule}]"
            else:
                msg = f"{m['message']} [{rule}]"
            rep.add(level, cat, f"{f}:{a}", msg)


# ── 화면 전체 구조: 파일 연결·전역 이름·로드 순서·id·API 경로 ──
def script_order() -> tuple[list[str], list[str]]:
    html = read("tools/static/index.html")
    js = re.findall(r'<script src="/static/(js/[^"]+)"', html)
    css = re.findall(r'<link rel="stylesheet" href="/static/(css/[^"]+)"', html)
    return js, css


def top_decls(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, line in enumerate(text.splitlines(), 1):
        m = (re.match(r"(?:async\s+)?function\s*\*?\s*([\w$]+)", line) or re.match(r"class\s+([\w$]+)", line)
             or re.match(r"(?:const|let|var)\s+([\w$]+)", line))
        if m:
            out.setdefault(m.group(1), i)
            continue
        m = re.match(r"(?:const|let|var)\s+[{\[]([^}\]]*)[}\]]", line)
        if m:
            for p in m.group(1).split(","):
                n = p.split(":")[-1].split("=")[0].strip()
                if re.fullmatch(r"[\w$]+", n):
                    out.setdefault(n, i)
    return out


def js_facts(files: list[str], rep: Report) -> dict | None:
    """실제 JS 파서(espree)로 읽은 구조 정보 (tools/lint/js_facts.mjs). ESLint가 없으면 None."""
    node = shutil.which("node")
    if not node or not (LINT / "node_modules" / "espree").exists():
        rep.notes.append("ESLint(espree) 없음 → 로드 순서·단축키 검사 건너뜀 (python tools/check.py --setup)")
        return None
    r = run([node, str(LINT / "js_facts.mjs"), *files])
    try:
        facts = json.loads(r.stdout)
    except json.JSONDecodeError:
        rep.notes.append("JS 구조 분석 실패: " + r.stderr.strip()[:160])
        return None
    for e in facts["parseErrors"]:
        rep.add("error", "문법", f"{e['file']}:{e['line']}", e["message"])
    return facts


def check_structure(changed: dict, mode: str, rep: Report):
    """화면 전체를 봐야 하는 검사: 파일 연결 → 전역 이름·로드 순서 → id → API 경로 → 단축키·저장 키 → CSS."""
    js_order, css_order = script_order()
    check_wiring(js_order, css_order, rep)
    texts = {f: read(f"tools/static/{f}") for f in js_order if (STATIC / f).exists()}
    facts = js_facts([f"tools/static/{f}" for f in texts], rep)
    check_globals(texts, facts, js_order, changed, rep)
    html = read("tools/static/index.html")
    check_ids(html, texts, changed, rep)
    check_api(html, texts, changed, mode, rep)
    check_keys_and_store(texts, facts, changed, rep)
    check_css(css_order, changed, rep)


def check_wiring(js_order: list[str], css_order: list[str], rep: Report):
    """tools/static/js·css 파일과 index.html이 불러오는 목록이 서로 맞는지."""
    js_files = sorted(f"js/{p.name}" for p in (STATIC / "js").glob("*.js"))
    css_files = sorted(f"css/{p.name}" for p in (STATIC / "css").glob("*.css"))
    for order, files in ((js_order, js_files), (css_order, css_files)):
        for f in files:
            if f not in order:
                rep.add("error", "연결", f"tools/static/{f}", "index.html에서 불러오지 않음 — 파일이 화면에 안 들어감")
        for f in order:
            if f not in files:
                rep.add("error", "연결", "tools/static/index.html", f"없는 파일을 불러옴: {f}")
        dup = {f for f in order if order.count(f) > 1}
        for f in dup:
            rep.add("error", "연결", "tools/static/index.html", f"{f}를 두 번 불러옴")


def check_globals(texts: dict, facts: dict | None, js_order: list[str], changed: dict, rep: Report):
    """여러 파일이 같은 전역 이름을 선언하는지, 로드할 때 뒤에 불리는 파일의 이름을 바로 쓰는지."""
    if facts:
        decls = {f: facts["decls"].get(f"tools/static/{f}", {}) for f in texts}
    else:  # 파서가 없으면 맨 왼쪽 선언만 대충 본다
        decls = {f: top_decls(t) for f, t in texts.items()}
    owner: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for f, d in decls.items():
        for name, ln in d.items():
            owner[name].append((f, ln))
    for name, places in owner.items():
        if len(places) > 1:
            where = ", ".join(f"{f}:{ln}" for f, ln in places)
            rep.add("error", "충돌", f"tools/static/{places[1][0]}:{places[1][1]}",
                    f"전역 '{name}'를 여러 파일에서 선언 ({where}) — let/const면 화면이 안 뜨고, function이면 조용히 덮어씀")

    # 로드 순서: 맨 위 코드가 뒤에 불리는 파일의 이름을 바로 쓰는지
    pos = {f: i for i, f in enumerate(js_order)}
    first = {n: min(pos[f] for f, _ in p) for n, p in owner.items()}
    for ref in (facts or {}).get("loadRefs", []):
        path, ln, name = ref["file"], ref["line"], ref["name"]
        f = path.removeprefix("tools/static/")
        if name in IGNORE.get("load_order", []) or first.get(name, -1) <= pos[f] or name in decls[f] or not hit(changed, path, ln):
            continue
        src = next(g for g, _ in owner[name] if pos[g] == first[name])
        rep.add("error", "충돌", f"{path}:{ln}", f"로드할 때 바로 '{name}'를 씀 — 정의는 뒤에 불리는 {src} (ReferenceError로 화면이 멈춤)")



def check_ids(html: str, texts: dict, changed: dict, rep: Report):
    """index.html의 id 중복, 화면 코드가 찾는 #id가 실제로 있는지."""
    ids_html = re.findall(r'\bid="([\w\-]+)"', html)
    for i in sorted({x for x in ids_html if ids_html.count(x) > 1}):
        rep.add("error", "충돌", "tools/static/index.html", f"id '{i}'가 두 번 있음")
    defined = set(ids_html)
    for t in texts.values():
        defined |= set(re.findall(r'\bid=\\?["\']([\w\-]+)', t)) | set(re.findall(r'\.id\s*=\s*["\']([\w\-]+)', t))
    ref_rx = re.compile(r'(?:\$|querySelector(?:All)?|closest)\(\s*["\']#([\w\-]+)|getElementById\(\s*["\']([\w\-]+)')
    for f, t in texts.items():
        path = f"tools/static/{f}"
        for i, line in enumerate(t.splitlines(), 1):
            for m in ref_rx.finditer(line):
                name = m.group(1) or m.group(2)
                if name not in defined and name not in IGNORE.get("ids", []) and hit(changed, path, i):
                    rep.add("error", "충돌", f"{path}:{i}", f"#{name} 요소가 index.html·화면 코드 어디에도 없음 (null 오류)")



def check_api(html: str, texts: dict, changed: dict, mode: str, rep: Report):
    """화면이 부르는 /api/… 경로가 서버(app.py)에 있는지 (--all이면 아무도 안 부르는 경로도)."""
    server = set(re.findall(r'["\'](/api/[\w/\-]*)', read("tools/app.py")))
    used: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for f, t in list(texts.items()) + [("index.html", html)]:
        for i, line in enumerate(t.splitlines(), 1):
            for m in re.finditer(r'["\'`](/api/[\w/\-]*)', line):
                used[m.group(1)].append((f, i))

    def served(p: str) -> bool:
        return p in server or any(p.startswith(s) and s.endswith("/") for s in server) or (p.endswith("/") and any(s.startswith(p) for s in server))
    for p, places in used.items():
        if served(p) or p in IGNORE.get("api_paths", []):
            continue
        for f, i in places:
            path = f"tools/static/{f}"
            if hit(changed, path, i):
                rep.add("error", "충돌", f"{path}:{i}", f"서버(app.py)에 없는 API 경로 {p}")
    if mode == "all":
        for s in sorted(server):
            if not s.endswith("/") and s not in used and not any(u.endswith("/") and s.startswith(u) for u in used):
                rep.add("info", "정리", "tools/app.py", f"화면에서 안 부르는 API 경로 {s} (터미널·실행기용인지 확인)")


def check_keys_and_store(texts: dict, facts: dict | None, changed: dict, rep: Report):
    # 단축키: document/window에 건 keydown 핸들러끼리만 서로 키를 뺏는다 (입력창 하나에 건 Enter는 상관없음)
    keys = defaultdict(set)
    for k in (facts or {}).get("globalKeys", []):
        keys[k["key"]].add(k["file"])
    reported = set()
    for k in (facts or {}).get("globalKeys", []):
        other = sorted(Path(g).name for g in keys[k["key"]] - {k["file"]})
        if other and hit(changed, k["file"], k["line"]) and (k["file"], k["key"]) not in reported:
            reported.add((k["file"], k["key"]))
            rep.add("warn", "충돌", f"{k['file']}:{k['line']}",
                    f"화면 전체 단축키 '{k['key']}'를 {', '.join(other)}도 받음 — 지금 보이는 화면만 반응하게 조건이 있는지")
    store_rx = re.compile(r'(?:store\.(?:get|set)|localStorage\.(?:get|set|remove)Item)\(\s*["\']([^"\']+)["\']')
    stores = defaultdict(set)
    for f, t in texts.items():
        for k in store_rx.findall(t):
            stores[k].add(f)
    for f, t in texts.items():
        path = f"tools/static/{f}"
        for i, line in enumerate(t.splitlines(), 1):
            if not hit(changed, path, i):
                continue
            for k in set(store_rx.findall(line)):
                other = sorted(stores[k] - {f})
                if other:
                    rep.add("info", "충돌", f"{path}:{i}", f"저장 키 '{k}'를 {', '.join(other)}도 씀 — 값 모양이 같아야 함")


def css_rules(text: str):
    """(미디어 조건, 선택자, 속성, 값, 줄) — 중첩은 @media 한 단계만."""
    s = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    out, blocks = [], []  # blocks: 열린 { 앞의 머리(선택자 또는 @media …)
    for m in re.finditer(r"([^{};]+)\{|\}|([^{};]+);", s):
        if m.group(1) is not None:
            blocks.append(m.group(1).strip())
        elif m.group() == "}":
            if blocks:
                blocks.pop()
        elif m.group(2) and ":" in m.group(2) and blocks:
            decl = m.group(2)
            line = s.count("\n", 0, m.start(2) + len(decl) - len(decl.lstrip())) + 1
            prop, _, val = decl.partition(":")
            ctx = " ".join(x for x in blocks[:-1] if x.startswith("@"))
            out += [(ctx, " ".join(one.split()), prop.strip(), val.strip(), line) for one in blocks[-1].split(",")]
    return out


def check_css(css_order: list[str], changed: dict, rep: Report):
    seen: dict[tuple[str, str, str], list[tuple[str, str, int]]] = defaultdict(list)
    for f in css_order:
        for ctx, sel, prop, val, ln in css_rules(read(f"tools/static/{f}")):
            seen[(ctx, sel, prop)].append((f, val, ln))
    for (_, sel, prop), places in seen.items():
        files = {p[0] for p in places}
        if len(files) < 2 or len({p[1] for p in places}) < 2:
            continue
        for f, _, ln in places:
            if hit(changed, f"tools/static/{f}", ln):
                other = ", ".join(f"{g}:{l}({v})" for g, v, l in places if g != f)
                rep.add("info", "충돌", f"tools/static/{f}:{ln}", f"{sel} {{{prop}}} 를 {other}에서도 다른 값으로 — 뒤에 불리는 파일이 이김")


# ── 중복 코드·영향 범위·줄 길이·디버그 코드·크기 ──
def code_files() -> list[str]:
    fs = [rel(p) for p in (STATIC / "js").glob("*.js")] + [rel(p) for p in (ROOT / "tools").glob("*.py")]
    return fs + [rel(p) for p in (ROOT / "tools").glob("*.pyw")]


def check_duplicates(changed: dict, rep: Report):
    w, idx = R["dup_lines"], defaultdict(list)
    norm = {}
    for f in code_files():
        lines = [" ".join(x.split()) for x in read(f).splitlines()]
        norm[f] = lines
        for i in range(len(lines) - w + 1):
            win = lines[i:i + w]
            if sum(len(x) for x in win) < R["dup_min_chars"] or sum(len(x) < 4 for x in win) > 1:
                continue
            idx[hashlib.md5("\n".join(win).encode()).hexdigest()].append((f, i + 1))
    reported = set()
    for places in idx.values():
        if len(places) < 2:
            continue
        for f, a in places:
            if not hit(changed, f, a, a + w - 1):
                continue
            others = [(g, b) for g, b in places if not (g == f and abs(b - a) < w)]
            key = (f, a // (w * 4))
            if others and key not in reported:
                reported.add(key)
                g, b = others[0]
                rep.add("warn", "효율", f"{f}:{a}", f"{w}줄 넘게 {g}:{b}와 같은 코드 — 함수로 묶으면 고칠 곳이 하나")


def js_funcs(src: str) -> list[tuple[str, int, int]]:
    """맨 왼쪽에서 시작하는 function 선언의 (이름, 시작 줄, 끝 줄 = 다음 맨 왼쪽 })."""
    starts = [(m.group(1), src.count("\n", 0, m.start()) + 1)
              for m in re.finditer(r"^(?:async\s+)?function\s*\*?\s*([\w$]+)", src, flags=re.M)]
    ends = [src.count("\n", 0, m.start()) + 1 for m in re.finditer(r"^\}", src, flags=re.M)]
    return [(name, a, next((e for e in ends if e >= a), a)) for name, a in starts]


def callers_of(f: str, name: str, files: list[str], texts: dict) -> list[tuple[str, int]]:
    """f의 name을 부르는 다른 파일. 화면 JS는 전역을 함께 쓰니 이름으로, Python은 그 모듈을 import한 파일만."""
    if f.endswith(".js"):
        rx = re.compile(rf"(?<![\w$.]){re.escape(name)}\s*\(")
        pool = [g for g in files if g != f and g.endswith(".js")]
    else:
        return py_callers(Path(f).stem, name, [g for g in files if g != f and g.endswith((".py", ".pyw"))], texts)
    found = [(g, len(rx.findall(texts[g]))) for g in pool]
    return [(g, n) for g, n in found if n]


def py_callers(mod: str, name: str, pool: list[str], texts: dict) -> list[tuple[str, int]]:
    """mod.name을 부르는 Python 파일: `import mod` 후 mod.name(…), 또는 `from mod import name`(여러 줄 괄호 포함) 후 name(…)."""
    whole = re.compile(rf"\b{re.escape(mod)}\.{re.escape(name)}\s*\(")
    bare = re.compile(rf"(?<![\w.]){re.escape(name)}\s*\(")
    res = []
    for g in pool:
        t = py_tree(g)
        if not t:
            continue
        imps = [n for n in ast.walk(t) if isinstance(n, (ast.Import, ast.ImportFrom))]
        n = len(whole.findall(texts[g])) if any(isinstance(i, ast.Import) and any(a.name == mod for a in i.names) for i in imps) else 0
        if any(isinstance(i, ast.ImportFrom) and i.module == mod and any(a.name == name for a in i.names) for i in imps):
            n += len(bare.findall(texts[g]))
        if n:
            res.append((g, n))
    return res


def check_impact(changed: dict, rep: Report):
    files = code_files()
    texts = {f: read(f) for f in files}
    new = set(git("diff", "--cached", "--name-only", "--diff-filter=A").splitlines()) | set(git("ls-files", "--others", "--exclude-standard").splitlines())
    for f, lines in changed.items():
        if lines is None or f in new:
            continue  # 새 파일·--all 은 영향 범위 대신 전체 검사
        if f.endswith(".js"):
            funcs = js_funcs(texts.get(f) or read(f))
        elif f.endswith((".py", ".pyw")):
            t = py_tree(f)
            funcs = [(n.name, n.lineno, n.end_lineno) for n in (t.body if t else []) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        else:
            continue
        for name, a, b in funcs:
            if not hit(changed, f, a, b) or len(name) < 3:
                continue
            callers = callers_of(f, name, files, texts)
            if callers:
                rep.add("info", "영향", f"{f}:{a}", f"{name} 바뀜 → 부르는 곳: " + ", ".join(f"{Path(g).name}({n})" for g, n in callers))


def py_string_lines(f: str) -> set[int]:
    """여러 줄 문자열(AI 프롬프트 등)의 둘째 줄부터 — 글 내용이라 줄 길이 검사에서 뺀다 (자르면 보내는 글이 바뀜)."""
    lines: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(read(f)).readline):
            if tok.type in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1), getattr(tokenize, "FSTRING_END", -1)) and tok.end[0] > tok.start[0]:
                lines.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        pass
    return lines


def check_lines(changed: dict, rep: Report):
    debug_js = re.compile(r"\bconsole\.(log|debug)\(|^\s*debugger\b")
    debug_py = re.compile(r"\bbreakpoint\(\)|\bimport pdb\b|pdb\.set_trace")
    for f in changed:
        long_lines = []
        in_text = py_string_lines(f) if f.endswith((".py", ".pyw")) else set()
        for i, line in enumerate(read(f).splitlines(), 1):
            if not hit(changed, f, i):
                continue
            if len(line) > R["max_line"] and not f.endswith(tuple(R["max_line_skip_ext"])) and i not in in_text:
                long_lines.append(i)
            rx = debug_js if f.endswith((".js", ".mjs", ".html")) else debug_py if f.endswith((".py", ".pyw")) else None
            if rx and rx.search(line):
                rep.add("warn", "정리", f"{f}:{i}", "디버그 코드가 남아 있음")
        if long_lines:
            shown = ", ".join(map(str, long_lines[:6])) + (" …" if len(long_lines) > 6 else "")
            rep.add("warn", "가독", f, f"{R['max_line']}자 넘는 줄 {len(long_lines)}개 ({shown}) — 나눠 쓰기")


def check_size(rep: Report):
    def total_now():
        ps = [STATIC / "index.html", *(STATIC / "js").glob("*.js"), *(STATIC / "css").glob("*.css")]
        return sum(p.stat().st_size for p in ps if p.exists())

    def total_head():
        s = 0
        for line in git("ls-tree", "-r", "-l", "HEAD", "tools/static").splitlines():
            parts = line.split(None, 4)
            if len(parts) == 5 and (parts[4] == "tools/static/index.html" or re.match(r"tools/static/(js|css)/[^/]+\.(js|css)$", parts[4])):
                s += int(parts[3])
        return s
    now, before = total_now(), total_head()
    if not before:
        return
    grow = (now - before) * 100 / before
    msg = f"화면 코드 {before / 1024:.0f}KB → {now / 1024:.0f}KB ({grow:+.1f}%)"
    if now > R["size_budget_kb"] * 1024:
        rep.add("warn", "효율", "tools/static", msg + f" — 예산 {R['size_budget_kb']}KB 넘음")
    elif grow > R["size_growth_pct"]:
        rep.add("warn", "효율", "tools/static", msg + f" — 한 번에 {R['size_growth_pct']}% 넘게 늘어남")
    elif abs(now - before) > 1024:  # 1KB 안쪽은 줄끝(CRLF/LF) 차이 같은 잡음
        rep.add("info", "크기", "tools/static", msg)


# ── 설치 ──
def setup():
    print("1/3 Ruff 설치 (Python 검사)")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "ruff"], cwd=ROOT)
    npm = shutil.which("npm")
    print("2/3 ESLint 설치 (화면 JS 검사)")
    if npm:
        subprocess.run([npm, "install", "--prefix", str(LINT), "--no-audit", "--no-fund"], cwd=ROOT)
    else:
        print("   Node.js(npm)가 없어요 → https://nodejs.org 설치 뒤 다시")
    print("3/3 커밋할 때 자동 검사 연결 (git core.hooksPath = .githooks)")
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=ROOT)
    print("끝. 이제 git commit 할 때마다 python tools/check.py 가 먼저 돌아요.")


def main() -> int:
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if "--setup" in args:
        setup()
        return 0
    mode = "all" if "--all" in args else "diff"
    rep = Report()
    rep.verbose = "--verbose" in args
    changed, names = collect(mode, rep)
    check_safety(names, changed, mode, rep)
    if changed:
        check_syntax(changed, rep)
        check_ruff(changed, rep)
        check_python_metrics(changed, rep)
        check_eslint(changed, rep)
        check_lines(changed, rep)
        check_duplicates(changed, rep)
        check_impact(changed, rep)
    if mode == "all" or any(f.startswith(("tools/static/", "tools/app.py")) for f in changed):
        check_structure(changed, mode, rep)
        check_size(rep)
    return rep.print()


if __name__ == "__main__":
    sys.exit(main())
