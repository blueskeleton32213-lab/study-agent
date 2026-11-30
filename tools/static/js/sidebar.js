// 사이드바·낮밤 모드·사이드바 접기
/* ── 사이드바 ── */
// 과목·자료 목록은 주기적으로(화면이 보일 때 4초, 숨었을 때 20초) 다시 확인해서,
// 탐색기로 폴더에 직접 넣은 파일도 앱을 다시 켜지 않고 바로 보이게 한다
let stateTimer = null, lastStateJson = "";
function scheduleState(ms) { clearTimeout(stateTimer); stateTimer = setTimeout(() => loadState({ poll: true }), ms); }
document.addEventListener("visibilitychange", () => { if (!document.hidden) loadState({ poll: true }); });
window.addEventListener("focus", () => loadState({ poll: true }));  // 탐색기에서 파일 넣고 돌아왔을 때 바로
async function loadState(opt = {}) {
  clearTimeout(stateTimer);
  let next;
  try { next = await (await api("/api/state")).json(); }
  catch (e) { return scheduleState(document.hidden ? 20000 : 4000); }
  // 탐색기로 넣거나 지운 자료를 서버가 맞추는 중이면 안내하고, 끝날 때까지 자주 확인
  if (next.syncing) {
    if (!loadState.syncing) toast("자료 폴더가 바뀐 걸 찾아서 반영하는 중이에요", 3000);
    loadState.syncing = true;
  } else if (loadState.syncing) { loadState.syncing = false; toast("바뀐 자료를 반영했어요"); }
  if (next.codeSync) toast(next.codeSync, 7000);  // 켤 때 GitHub에서 코드를 받아왔거나 못 받은 이유
  delete next.codeSync;  // 한 번만 오는 값이라 바뀜 비교에서 뺀다
  scheduleState(next.syncing ? 1500 : document.hidden ? 20000 : 4000);
  const json = JSON.stringify(next);
  // 바뀐 게 없으면 다시 그리지 않는다 (끌기·키보드 포커스가 끊기지 않게). 과목을 끌고 있는 중에도 미룬다
  if (opt.poll && (json === lastStateJson || dragSubj)) return;
  lastStateJson = json; state = next;
  // 항상 과목 하나가 선택돼 있게: 없거나 사라졌으면 자료가 있는 첫 과목으로
  if (!state.subjects.some(s => s.name === current)) {
    current = (state.subjects.find(s => s.files.length) || state.subjects[0])?.name ?? null;
    store.set("subject", current);
  }
  const firstLinks = !citeRe;
  buildCiteRe();
  renderSide();
  // 과목이 생기거나 지워지거나 자료가 처음 들어오면, 열려 있는 캘린더·스튜디오 목록에도 바로 반영 (예전엔 다시 열어야 보였음)
  const subjKey = state.subjects.map(s => `${s.name}:${s.files.length > 0}`).join("|");
  if (loadState.subjKey !== undefined && subjKey !== loadState.subjKey) refreshSubjectViews();
  loadState.subjKey = subjKey;
  if (firstLinks && citeRe && history.length && !busy && !rv) renderHistory(); // 처음 로딩 시 지난 대화의 출처도 링크로
}
function refreshSubjectViews() {
  if (pv?.mode === "cal" && pv.cal?.plans) renderCalendar();
  if (studioShown() && st.view === "home") {
    // 보던 과목이 지워졌거나 자료가 없어졌으면 자료가 있는 첫 과목으로
    if (!state.subjects.some(s => s.name === st.subject && s.files.length)) {
      const next = state.subjects.find(s => s.files.length);
      if (next) { st.subject = next.name; return loadStudio(); }
      closeStudio(); return toast("자료가 있는 과목이 없어서 스튜디오를 닫았어요");
    }
    renderStudio();
  }
}
let expanded = null; // 자료 목록이 펼쳐진 과목
const stemOf = f => f.replace(/\.[^.]+$/, "");  // 확장자를 빼고 비교해야 "Intro"가 "Intro (Contd)"보다 앞에 온다
const natural = (a, b) => stemOf(a).localeCompare(stemOf(b), "ko", { numeric: true, sensitivity: "base" });
// 자료 순서: 강의(Lecture 3, 2주차, Week1…) → 교재 챕터(Chapter 5, 챕터5) → 문제·시험 자료 → 나머지.
// 묶음마다 번호순. 묶음을 먼저 나누지 않으면 "6주차"와 "Chapter 6"·"Chapter06_Question"처럼 번호만 같은 다른 자료가 섞인다
// iClass·Mac에서 온 파일 이름은 한글이 풀어쓴 형태(NFD)라 "주차"·"퀴즈"가 안 맞는다 → NFC로 맞춘 뒤 비교
const lectureNo = f => { const m = f.normalize("NFC").match(/(?:lecture|week|ch(?:apter)?|챕터)\s*[_\-]?\s*(\d+)|(\d+)\s*(?:주차|강|장)/i); return m ? +(m[1] ?? m[2]) : null; };
const EXAM_RE = /question|문제|퀴즈|quiz|해설|solution|답안|정답|기출|모의|형광펜|exam|세트|\bset\b/i;  // 이름에 있으면 무조건 시험 자료
const EXAM_WEAK = /중간|기말|시험/;  // "Lecture14_중간범위요약"처럼 강의 번호가 있으면 강의 쪽에 둔다
const fileGroup = f => {
  f = f.normalize("NFC");
  if (EXAM_RE.test(f)) return 2;
  if (/lecture|week|\d\s*(?:주차|강|장)/i.test(f)) return 0;
  if (EXAM_WEAK.test(f)) return 2;
  return /ch(?:apter)?\s*[_\-]?\s*\d|챕터/i.test(f) ? 1 : 3;
};
const byLecture = (a, b) => {
  const g = fileGroup(a) - fileGroup(b); if (g) return g;
  const x = lectureNo(a), y = lectureNo(b);
  if (x !== null && y !== null) return x - y || natural(a, b);
  if (x !== null || y !== null) return x !== null ? -1 : 1;
  return natural(a, b);
};
function fileList(s) {
  const wrap = document.createElement("div"); wrap.className = "files";
  if (!s.files.length) {
    wrap.innerHTML = '<div class="files-empty">PDF·PPTX·DOCX 파일을 과목 이름 위로 끌어다 놓으면 추가돼요</div>';
  } else {
    for (const f of s.files.slice().sort(byLecture)) {
      const ext = (f.split(".").pop() || "").toLowerCase();
      const b = document.createElement("button");
      b.className = "file" + (vw?.info?.name === f ? " on" : ""); b.dataset.f = f;
      b.title = `${f}\n클릭하면 오른쪽에 열려요`;
      b.innerHTML = `<span class="ext ${ext}">${ext.toUpperCase()}</span><span class="fn"></span>`;
      b.querySelector(".fn").textContent = f.slice(0, f.length - ext.length - 1);
      b.onclick = () => openViewer(f, "1", "");
      wrap.append(b);
    }
  }
  const folder = document.createElement("button");
  folder.className = "file folder"; folder.innerHTML = `${icon("folder", 14)}<span class="fn">폴더 열기</span>`;
  folder.title = "이 과목의 자료 폴더를 탐색기로 열어요";
  folder.onclick = () => api(`/api/open?subject=${encodeURIComponent(s.name)}`, { method: "POST" });
  wrap.append(folder);
  return wrap;
}
const markOpenFile = () => document.querySelectorAll(".file[data-f]").forEach(b => b.classList.toggle("on", vw?.info?.name === b.dataset.f));
function setSubject(name) { current = name; store.set("subject", current); renderSide(); followSubject(); }
// 왼쪽에서 과목을 고르면 열려 있는 화면(스튜디오·복습·대화 기록·퀴즈 기록)도 그 과목으로. 질문하기는 원래 current를 쓴다
function followSubject() {
  if (!current) return;
  if (st) {
    if (st.view !== "gen" && st.subject !== current && state.subjects.some(s => s.name === current && s.files.length)) {
      st.subject = current; st.view = "home"; loadStudio();
    }
  }
  if (hv) { hv.subj = current; renderChats(); }
  if (rl && !rv) { rl.subj = current; showReviewList(); }  // 오늘 복습할 카드 수도 이 과목으로 다시 센다
  if (ql) { ql.subj = current; renderQuizList(); }
}
let dragSubj = null;
// 과목 moving을 target 앞(before) 또는 뒤로 옮기고, 순서를 서버에 저장
async function moveSubject(moving, target, before) {
  const list = state.subjects.slice(), from = list.findIndex(x => x.name === moving);
  const [item] = list.splice(from, 1);
  let to = list.findIndex(x => x.name === target) + (before ? 0 : 1);
  list.splice(to, 0, item);
  state.subjects = list; renderSide();
  try { await api("/api/subject/order", { method: "POST", body: JSON.stringify({ order: list.map(x => x.name) }) }); }
  catch (e) { toast("순서를 저장하지 못했어요: " + e.message); loadState(); }
}

/* ── 과목 색 바꾸기: 사이드바 과목 우클릭(또는 메뉴 키) → 8가지 색 ── */
function closeColorMenu() {
  const m = $("#colorMenu"); if (!m) return;
  m.remove(); document.removeEventListener("keydown", colorMenuKey, true); document.removeEventListener("pointerdown", colorMenuOutside, true);
}
function colorMenuKey(e) { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeColorMenu(); } }  // 다른 창까지 닫지 않게
function colorMenuOutside(e) { if (!e.target.closest("#colorMenu")) closeColorMenu(); }
function openColorMenu(name, anchor, e) {
  closeColorMenu();
  const s = state.subjects.find(x => x.name === name); if (!s) return;
  const users = c => state.subjects.filter(x => x.color === c && x.name !== name).map(x => x.name);
  const m = document.createElement("div");
  m.id = "colorMenu"; m.className = "color-menu"; m.setAttribute("role", "menu");
  m.innerHTML = `<div class="hd">${esc(name)} 색</div><div class="sw">${[...Array(8).keys()].map(c => {
    const u = users(c);
    return `<button role="menuitemradio" aria-checked="${s.color === c}" data-c="${c}" style="--c:var(--s${c})"
      title="${u.length ? `${esc(u.join(", "))}도 쓰는 색` : "아무 과목도 안 쓰는 색"}"${s.color === c ? ' class="on"' : ""}>${u.length ? "<em></em>" : ""}</button>`;
  }).join("")}</div>`;
  document.body.append(m);
  // 우클릭한 자리(키보드로 열면 과목 줄 오른쪽)에, 화면 밖으로 나가지 않게
  const r = anchor.getBoundingClientRect(), x = e.clientX || r.right, y = e.clientY || r.top;
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 8) + "px";
  m.style.top = Math.min(y, innerHeight - m.offsetHeight - 8) + "px";
  m.querySelectorAll("[data-c]").forEach(b => b.onclick = () => { closeColorMenu(); setSubjectColor(name, +b.dataset.c); });
  (m.querySelector(".on") || m.querySelector("button")).focus();
  document.addEventListener("keydown", colorMenuKey, true);
  document.addEventListener("pointerdown", colorMenuOutside, true);
}
async function setSubjectColor(name, color) {
  const s = state.subjects.find(x => x.name === name); if (!s || s.color === color) return;
  const old = s.color;
  s.color = color; paintSubject(name);  // 화면을 다시 그리지 않고 그 과목 색만 바꿈
  try {
    const r = await (await api("/api/subject/color", { method: "POST", body: JSON.stringify({ name, color }) })).json();
    if (r.error) throw new Error(r.error);
  } catch (err) { s.color = old; paintSubject(name); toast("색을 저장하지 못했어요: " + err.message); }
}

/* ── 낮·밤 모드 ── */
/* ── 사이드바 접기 (아이콘만 남는 얇은 막대) ── */
function applySide(collapsed) {
  document.body.classList.toggle("side-collapsed", collapsed); store.set("sideCollapsed", collapsed);
  clearTimeout(peekTimer); clearTimeout(closeTimer);  // 버튼·Ctrl+B로 고정하면 펼쳐 보기는 끝
  document.body.classList.remove("side-peek", "side-closing");
  const b = $("#sideBtn");
  b.innerHTML = icon("panel");
  b.title = collapsed ? "사이드바 펴기 (Ctrl+B)" : "사이드바 접기 (Ctrl+B)";
  b.setAttribute("aria-label", b.title); b.setAttribute("aria-expanded", !collapsed);
}
$("#sideBtn").onclick = () => applySide(!document.body.classList.contains("side-collapsed"));
// 접힌 사이드바에 마우스를 올리면 잠깐 펼쳐 보이고(본문은 같이 줄었다 늘어남), 벗어나면 다시 접는다.
// 스쳐 지나갈 때 깜빡이지 않게 조금 머문 뒤에 펼치고, 벗어나면 바로 접는다
let peekTimer = null, closeTimer = null;
function setPeek(on, delay) {
  clearTimeout(peekTimer);
  peekTimer = setTimeout(() => {
    const cl = document.body.classList, was = cl.contains("side-peek");
    cl.toggle("side-peek", on && cl.contains("side-collapsed"));
    clearTimeout(closeTimer);
    if (was && !cl.contains("side-peek")) {  // 줄어드는 동안만 빠르게 (side-closing)
      cl.add("side-closing");
      closeTimer = setTimeout(() => cl.remove("side-closing"), 120);
    } else cl.remove("side-closing");
  }, delay);
}
$("#side").addEventListener("pointerenter", e => { if (e.pointerType === "mouse" && innerWidth > 760) setPeek(true, 180); });
$("#side").addEventListener("pointerleave", e => { if (e.pointerType === "mouse") setPeek(false, 0); });
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") { e.preventDefault(); $("#sideBtn").click(); }
});
applySide(store.get("sideCollapsed", false));

function applyTheme(t) {
  document.documentElement.dataset.theme = t; store.set("theme", t);
  if (mmdCache.size) repaintMermaid();
  for (const b of [$("#themeBtn"), $("#themeBtnM")]) {
    b.innerHTML = icon(t === "night" ? "sun" : "moon");
    b.title = t === "night" ? "낮 모드로 바꾸기" : "밤 모드로 바꾸기";
    b.setAttribute("aria-label", b.title);
  }
}
for (const b of [$("#themeBtn"), $("#themeBtnM")]) b.onclick = () => applyTheme(document.documentElement.dataset.theme === "night" ? "day" : "night");
applyTheme(document.documentElement.dataset.theme === "day" ? "day" : "night");
function renderSide() {
  const cur = state.subjects.find(s => s.name === current);
  $("#dueNum").textContent = cur?.due || "";  // 선택한 과목의 오늘 복습 수
  const box = $("#subjects"); box.innerHTML = "";
  for (const s of state.subjects) {
    const row = document.createElement("div"); row.className = "subj-row";
    const el = document.createElement("button");
    el.className = "subj" + (s.name === current ? " on" : "") + (!s.files.length ? " no-files" : "");
    el.innerHTML = `${subjDot(s.name)}<span class="nm"></span>`
      + `${s.due ? `<span class="due" title="오늘 복습할 카드">${s.due}</span>` : ""}<span class="n" title="자료 수">${s.files.length}</span>`;
    el.querySelector(".nm").textContent = s.name;
    el.title = `${s.name}\n자료 ${s.files.length}개, 복습 카드 ${s.cards}장\n클릭하면 자료 목록이 펼쳐져요`;
    el.setAttribute("aria-expanded", expanded === s.name);
    el.classList.toggle("open", expanded === s.name);
    // 클릭: 선택 + 자료 목록 펼치기. 이미 펼친 과목을 다시 누르면 접기
    el.onclick = () => { expanded = current === s.name && expanded === s.name ? null : s.name; setSubject(s.name); };
    el.insertAdjacentHTML("afterbegin", `<span class="grip" title="끌어서 순서 바꾸기 (Alt+↑/↓)">${icon("grip")}</span>`);
    // 끌어서 순서 바꾸기 — 끌어온 게 과목이면 순서 변경, 파일이면 자료 추가
    el.draggable = true;
    el.ondragstart = e => { dragSubj = s.name; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", s.name); row.classList.add("dragging"); };
    el.ondragend = () => { dragSubj = null; document.querySelectorAll(".subj-row").forEach(r => r.classList.remove("dragging", "ins-before", "ins-after")); };
    el.ondragover = e => {
      e.preventDefault();
      if (dragSubj) {
        const r = el.getBoundingClientRect(), before = e.clientY < r.top + r.height / 2;
        document.querySelectorAll(".subj-row").forEach(x => x.classList.remove("ins-before", "ins-after"));
        if (dragSubj !== s.name) row.classList.add(before ? "ins-before" : "ins-after");
      } else el.classList.add("drop");
    };
    el.ondragleave = () => { el.classList.remove("drop"); row.classList.remove("ins-before", "ins-after"); };
    el.ondrop = e => {
      e.preventDefault(); el.classList.remove("drop");
      if (dragSubj) {
        const before = row.classList.contains("ins-before"), moving = dragSubj;
        row.classList.remove("ins-before", "ins-after");
        if (moving !== s.name) moveSubject(moving, s.name, before);
      } else if (e.dataTransfer.files.length) upload(s.name, [...e.dataTransfer.files]);
    };
    el.oncontextmenu = e => { e.preventDefault(); openColorMenu(s.name, el, e); };  // 우클릭: 과목 색 바꾸기
    el.onkeydown = e => {
      if (!e.altKey || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
      e.preventDefault();
      const names = state.subjects.map(x => x.name), i = names.indexOf(s.name), j = i + (e.key === "ArrowUp" ? -1 : 1);
      if (j < 0 || j >= names.length) return;
      moveSubject(s.name, names[j], e.key === "ArrowUp");
      document.querySelectorAll(".subj").forEach(b => { if (b.querySelector(".nm").textContent === s.name) b.focus(); });
    };
    const del = document.createElement("button");
    del.className = "subj-del"; del.title = `${s.name} 삭제`; del.setAttribute("aria-label", `${s.name} 삭제`);
    del.innerHTML = icon("trash", 16);
    del.onclick = e => { e.stopPropagation(); askDeleteSubject(s.name); };
    // 최신화: 이 과목만 iClass에서 새 자료 받기
    const sync = document.createElement("button");
    sync.className = "subj-sync"; sync.title = `${s.name} 최신화 (iClass에서 새 자료 받기)`; sync.setAttribute("aria-label", `${s.name} 최신화`);
    sync.innerHTML = icon("download", 16); sync.disabled = busy;
    sync.onclick = e => { e.stopPropagation(); iclassSync([s.name], null); };
    row.append(el, sync, del);
    box.append(row);
    if (expanded === s.name) box.append(fileList(s));
  }
  const sel = $("#subjSelect"); sel.innerHTML = "";
  for (const s of state.subjects) { const o = document.createElement("option"); o.value = s.name; o.textContent = s.name; o.selected = s.name === current; sel.append(o); }
  $("#curName").textContent = current ?? "과목 없음";
  $("#aiName").textContent = state.ai || "";
  setSyncBtn(state.onedrive);
  $("#curMeta").textContent = cur ? (cur.weak.length ? `약한 주제: ${cur.weak.map(w => w[0]).join(", ")}` : `자료 ${cur.files.length}개`) : "왼쪽 + 버튼으로 과목을 만들어 주세요";
  document.querySelectorAll("[data-act]").forEach(b => { if (!["new", "chat", "ai"].includes(b.dataset.act)) b.disabled = busy; });
  updateNav();
}
function updateNav() {
  const m = $("main").classList;
  const mode = m.contains("reviewing") ? "review" : m.contains("quizzing") ? "quiz" : m.contains("studio") ? "studio" : m.contains("histing") ? "history" : m.contains("planning") ? "plan" : "chat";
  document.querySelectorAll(".nav-item").forEach(b => b.classList.toggle("on", b.dataset.act === mode));
}
new MutationObserver(updateNav).observe($("main"), { attributes: true, attributeFilter: ["class"] });
$("#subjSelect").onchange = e => setSubject(e.target.value || null);

async function upload(subject, files) {
  if (!files.length) return;
  for (const f of files) {
    toast(`${f.name} 올리는 중…`, 1500);
    try {
      const r = await (await api(`/api/upload?subject=${encodeURIComponent(subject)}&name=${encodeURIComponent(f.name)}`, { method: "POST", body: f })).json();
      const warn = (r.log || "").split("\n").filter(l => l.includes("⚠") || l.includes("실패"));
      toast(warn.length ? `${f.name}을(를) 추가했어요\n${warn.join("\n")}` : `${f.name}을(를) 추가했어요`, warn.length ? 6000 : 2600);
    } catch (e) { toast(`추가하지 못했어요: ${e.message}`, 5000); }
    expanded = subject; current = subject; store.set("subject", current);
    await loadState();  // 파일 하나 올릴 때마다 목록에 바로 보이게
  }
  if (!busy) send(`/ingest ${subject}`, `「${subject}」에 새 자료를 추가했어요. 정리해줘`);
}
$("#addSubj").onclick = async () => {
  const name = await ask({ title: "과목 추가", desc: "과목을 만들면 자료를 넣을 폴더가 생겨요. 파일은 과목 이름 위로 끌어다 놓으면 돼요.",
    label: "과목 이름", value: "", placeholder: "예: 운영체제", ok: "추가" });
  if (!name) return;
  try { await api("/api/subject", { method: "POST", body: JSON.stringify({ name }) }); current = expanded = name.trim(); store.set("subject", current); await loadState(); toast("과목을 만들었어요. 파일을 과목 이름 위로 끌어다 놓으세요"); }
  catch (e) { toast(e.message); }
};
async function askDeleteSubject(name) {
  if (busy) return toast("다른 작업이 끝난 뒤에 지울 수 있어요");
  let s;
  try { s = await (await api("/api/subject/summary", { method: "POST", body: JSON.stringify({ name }) })).json(); }
  catch (e) { return toast(e.message); }
  $("#delTitle").textContent = `${name} 삭제`;
  $("#delList").innerHTML = `<li>강의자료 파일<b>${s.files}개</b></li><li>복습 카드<b>${s.cards}장</b></li><li>스튜디오 자료<b>${s.docs}개</b></li>`;
  $("#delDlg").dataset.name = name;
  $("#delDlg").showModal();
  $("#delDlg .btn:not(.red)").focus(); // 실수로 Enter를 눌러도 지워지지 않게 취소에 포커스
}
$("#delDlg").addEventListener("close", async () => {
  if ($("#delDlg").returnValue !== "ok") return;
  const name = $("#delDlg").dataset.name;
  try {
    const r = await (await api("/api/subject/delete", { method: "POST", body: JSON.stringify({ name }) })).json();
    // 선택돼 있던 과목이면 loadState()가 남은 과목 중 하나를 자동으로 고른다
    if (st && st.subject === name) closeStudio();
    await loadState();
    toast(`${name}을(를) 컴퓨터 휴지통으로 옮겼어요`);
  } catch (e) { toast(e.message, 6000); }
});
$("#openAll").onclick =() => api(current ? `/api/open?subject=${encodeURIComponent(current)}` : "/api/open", { method: "POST" });
