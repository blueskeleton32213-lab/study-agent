// 스튜디오
/* ── 스튜디오: 정리 자료 만들기·보관 ── */
const ST_TYPES = {
  summary: { ic: "summary", name: "시험대비 요약", desc: "강의별 핵심 개념과 꼭 외울 것, 헷갈리는 포인트, 시험 전 체크리스트" },
  formulas: { ic: "formulas", name: "핵심 공식표", desc: "공식과 의미, 사용 조건을 표로. 이미지 속 수식도 원본을 보고 옮겨요" },
  patterns: { ic: "patterns", name: "기출 유형 분석", desc: "해설·모의고사·문제지에서 유형별 빈도, 함정, 대비 전략을 정리해요" },
  glossary: { ic: "glossary", name: "용어집", desc: "한글·영어 용어와 한 줄 정의, 헷갈리는 용어 비교" },
  intro: { ic: "intro", name: "입문 가이드", desc: "처음 듣는 사람 기준으로 개념별 한 줄 요약, 직관→정의→예제, 그림 많이" },
  custom: { ic: "custom", name: "직접 요청", desc: "원하는 형태로 정리해 달라고 적어요" },
};
// 스튜디오에서 부르지만 결과는 질문하기 대화로 나오는 것 (예전 위쪽 줄 '자료 요약'·'약점 분석' 버튼)
const ST_CHAT = {
  ingest: { ic: "list", name: "자료 요약", desc: "이 과목 자료를 파일별로 훑어 요약해요. 질문하기 대화로 답해요", run: s => ingestSummary(s) },
  weak: { ic: "target", name: "약점 분석", desc: "복습 카드·질문 기록으로 부족한 개념과 문제 유형을 다시 정리해요. 질문하기 대화로 답해요", run: s => weakAnalysis(s) },
};
const tplBtn = (attr, t) => `<button class="tpl" ${attr}><span class="ic">${icon(t.ic)}</span><b>${t.name}</b><span>${t.desc}</span></button>`;
let st = null; // { view: home|gen|doc, subject, docs, doc, gen }
// gen = 만들고 있는(또는 실패한) 작업 { kind, scope, subject, tools, t0, timer, err }. 화면(view)과 따로라 만드는 중에도 목록·저장된 자료를 볼 수 있다
const genBusy = () => !!st?.gen && !st.gen.err;

function studioShown() { return !!st && !$("#studiov").hidden; }
function openStudio() {
  if (pv) closePlan();
  if (rv || rl) closeReview();
  if (qz || ql) closeQuiz();
  if (hv) closeHistory();
  if (st) {  // 뒤에서 만들던(또는 다 만든) 스튜디오로 돌아가기
    $("main").classList.add("studio"); $("#studiov").hidden = false;
    if (document.activeElement) document.activeElement.blur();
    return renderStudio();
  }
  const subs = state.subjects.filter(s => s.files.length);
  if (!subs.length) return toast("먼저 과목을 만들고 자료를 넣어주세요");
  const subject = subs.some(s => s.name === current) ? current : subs[0].name;
  st = { view: "home", subject, docs: [], tools: [] };
  $("main").classList.add("studio"); $("#studiov").hidden = false;
  if (document.activeElement) document.activeElement.blur();
  loadStudio();
}
function closeStudio(cancel = false) {
  closeFind();
  if (genBusy() && !cancel) {  // 만드는 중에 다른 화면으로 가면 멈추지 않고 뒤에서 계속 만든다
    $("main").classList.remove("studio"); $("#studiov").hidden = true;
    return;
  }
  if (genBusy()) {
    ask({ title: "만들기를 취소할까요?", desc: "아직 자료를 만드는 중이에요. 취소하면 지금까지 한 작업은 저장되지 않아요.",
          ok: "만들기 취소", cancel: "계속 만들기", danger: true }).then(yes => {
      if (!yes || !genBusy()) return;
      api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "studio" }) }).catch(() => {});
      clearInterval(st.gen.timer); st.gen = null;
      if (st.view === "gen") { st.view = "home"; loadStudio(); } else renderStudio();
    });
    return;
  }
  if (st?.gen?.timer) clearInterval(st.gen.timer);
  st = null; $("main").classList.remove("studio"); $("#studiov").hidden = true;
}
// 문서·진행 화면에서는 목록으로 (목록에서는 버튼 없음, Esc = 계획표)
$("#stExit").onclick = () => { if (st && st.view !== "home") { st.view = "home"; loadStudio(); } };
// 과목 고르기: 목록 위 과목 칩 (캘린더와 같은 모양·색)
function selectStudioSubject(name) {
  if (!st || st.subject === name) return;
  st.subject = name; st.view = "home"; loadStudio();
}

async function loadStudio() {
  try { st.docs = (await (await api(`/api/studio?subject=${encodeURIComponent(st.subject)}`)).json()).docs; }
  catch (e) { st.docs = []; toast(e.message); }
  renderStudio();
}
const elapsed = t0 => { const s = Math.round((Date.now() - t0) / 1000); return `${Math.floor(s / 60)}분 ${s % 60}초`; };
function renderStudio() {
  if (!st) return;
  const stage = $("#stStage"), tools = $("#stTools");
  $("#stExit").hidden = st.view === "home";
  tools.innerHTML = "";
  const typeOf = d => ST_TYPES[d.type] || ST_TYPES.custom;
  const g = st.gen;
  if (st.view === "home") {
    $("#stHead").textContent = "스튜디오";
    const banner = !g ? "" : g.err
      ? `<button class="st-gen bad" id="stGenGo"><span class="tx"><b>${ST_TYPES[g.kind].name}을(를) 만들지 못했어요</b><span>${esc(g.subject)}</span></span><span class="go">자세히</span></button>`
      : `<button class="st-gen" id="stGenGo"><span class="mini"></span><span class="tx"><b>${ST_TYPES[g.kind].name} 만드는 중</b><span>${subjDot(g.subject)}${esc(g.subject)}
        · ${esc(g.scope || "전체 범위")} · <span class="st-time">${elapsed(g.t0)}</span></span></span><span class="go">진행 보기</span></button>`;
    const subs = state.subjects.filter(s => s.files.length);
    const chips = `<div class="cal-legend" role="radiogroup" aria-label="과목">${subs.map(s => `<button class="cal-chip${s.name === st.subject ? " on" : ""}"
      role="radio" aria-checked="${s.name === st.subject}" data-subj="${esc(s.name)}" ${subjAttr(s.name)} title="${esc(s.name)} 스튜디오 자료 보기">
      <i></i><b>${esc(s.name)}</b></button>`).join("")}${state.subjects.filter(s => !s.files.length).map(emptySubjChip).join("")}</div>`;
    stage.innerHTML = `<div class="st-wrap">${chips}${banner}
      <div class="st-h">새로 만들기</div>
      <div class="tpl-list">${Object.entries(ST_TYPES).map(([k, t]) => tplBtn(`data-k="${k}"`, t)).join("")}
        ${Object.entries(ST_CHAT).map(([k, t]) => tplBtn(`data-chat="${k}"`, t)).join("")}</div>
      <div class="st-h">저장된 자료 ${st.docs.length ? st.docs.length + "개" : ""}</div>
      <div class="docs">${st.docs.length ? st.docs.map((d, i) => `<div class="doc-row" data-i="${i}" role="button" tabindex="0"><span class="ic">${icon(typeOf(d).ic)}</span>
          <span class="tx"><b>${esc(d.title)}</b>${meta([typeOf(d).name, d.scope || "전체 범위"])}</span><span class="when">${esc(d.created)}</span>
          <span class="ops"><button class="icon-btn ren" title="제목 바꾸기" aria-label="제목 바꾸기">${icon("edit", 16)}</button>
            <button class="icon-btn del" title="삭제" aria-label="삭제">${icon("trash", 16)}</button></span></div>`).join("")
        : `<div class="blank">아직 만든 자료가 없어요. 위에서 하나 골라 만들어 보세요.</div>`}</div></div>`;
    stage.querySelectorAll(".tpl[data-k]").forEach(b => b.onclick = () => askStudio(b.dataset.k));
    stage.querySelectorAll(".tpl[data-chat]").forEach(b => b.onclick = () => {
      if (busy) return toast("답변이 끝난 뒤에 눌러주세요");  // 요청이 안 나가는데 과목만 바뀌지 않게 먼저
      // 질문하기 대화로 답하므로 왼쪽 과목도 이 과목으로 (질문이 이 과목 기준이 되게)
      current = st.subject; store.set("subject", current); renderSide();
      ST_CHAT[b.dataset.chat].run(st.subject);
    });
    stage.querySelectorAll(".doc-row").forEach(row => {
      const d = st.docs[+row.dataset.i];
      row.onclick = () => openDoc(d);
      row.onkeydown = e => { if (e.key === "Enter" && e.target === row) openDoc(d); };
      row.querySelector(".ren").onclick = e => { e.stopPropagation(); renameStudioDoc(d); };
      row.querySelector(".del").onclick = e => { e.stopPropagation(); deleteStudioDoc(d); };
    });
    stage.querySelectorAll(".cal-chip[data-subj]").forEach(b => b.onclick = () => selectStudioSubject(b.dataset.subj));
    bindEmptyChips(stage);
    const go = $("#stGenGo"); if (go) go.onclick = () => { st.view = "gen"; renderStudio(); };
  } else if (st.view === "gen") {
    if (!g) { st.view = "home"; return loadStudio(); }
    const t = ST_TYPES[g.kind];
    $("#stHead").textContent = t.name;
    stage.innerHTML = `<div class="st-wrap"><div class="sheet wait">${g.err ? "" : '<div class="spin"></div>'}
      <h3>${g.err ? `${t.name}을(를) 만들지 못했어요` : `${t.name} 만드는 중`}</h3>
      <p>${g.err ? "" : `${esc(g.subject)}의 ${esc(g.scope || "전체 범위")} 자료를 빠짐없이 읽고 있어요. <span class="st-time">${elapsed(g.t0)}</span> 지났어요.<br>만드는 동안 목록으로 돌아가 저장된 자료를 봐도 계속 만들어요.`}</p>
      ${g.err ? `<div class="err" style="text-align:left">${esc(g.err)}</div>` : `<div class="tools">${g.tools.slice(-8).map(x => `<span class="tool">${esc(x)}</span>`).join("")}</div>`}
      <div class="row">${g.err ? '<button class="btn" id="stBack">목록으로</button>' : '<button class="btn" id="stList">목록 보기</button><button class="btn" id="stCancel">취소</button>'}</div></div></div>`;
    const c = $("#stCancel"); if (c) c.onclick = () => closeStudio(true);
    const l = $("#stList"); if (l) l.onclick = () => { st.view = "home"; loadStudio(); };
    const b = $("#stBack"); if (b) b.onclick = () => { st.view = "home"; st.gen = null; loadStudio(); };
  } else if (st.view === "doc") {
    const d = st.doc;
    $("#stHead").textContent = "";
    tools.innerHTML = `<button class="btn" id="stPrint" title="인쇄하거나 PDF로 저장해요">${icon("print", 16)}인쇄·PDF</button>
      <button class="btn" id="stRen" title="이 자료의 제목을 바꿔요">${icon("edit", 16)}제목 수정</button>
      <button class="btn danger" id="stDel" title="이 자료를 지워요">${icon("trash", 16)}삭제</button>`;
    stage.innerHTML = `<div class="st-wrap"><article class="paper bubble md" id="stDoc">
      <h1 class="doc-title">${esc(d.title)}</h1>
      ${meta([typeOf(d).name, d.subject, d.scope || "전체 범위", d.created])}
      ${d.markdown ? md(d.markdown) : '<div class="typing">불러오는 중</div>'}</article></div>`;
    $("#stPrint").onclick = () => {  // PDF로 저장할 때 파일 이름 = 자료 제목 (창 제목을 잠깐 바꿨다가 되돌린다)
      $("#printArea").innerHTML = $("#stDoc").innerHTML;
      const old = document.title;
      document.title = (d.title || "정리 자료").replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();
      window.addEventListener("afterprint", () => { document.title = old; }, { once: true });
      window.print();
    };
    $("#stRen").onclick = () => renameStudioDoc(d);
    $("#stDel").onclick = () => deleteStudioDoc(d);
  }
  if (st.view !== "gen") stage.scrollTop = 0;
  if (st.view !== "doc") closeFind();
  else if (!$("#stFind").hidden) runFind();  // 다시 그린 본문(불러오기 끝남)에서 다시 찾기
}
async function deleteStudioDoc(d) {
  if (!await ask({ title: "정리 자료를 삭제할까요?", desc: `"${d.title}"을(를) 컴퓨터 휴지통으로 옮겨요. 휴지통에서 복원할 수 있어요.`, ok: "삭제", danger: true })) return;
  try { await api("/api/studio/delete", { method: "POST", body: JSON.stringify({ path: d.path }) }); } catch (e) { return toast(e.message); }
  if (!st) return;
  st.view = "home"; loadStudio(); toast("삭제했어요");
}
async function renameStudioDoc(d) {
  const title = await ask({ title: "정리 자료 제목 바꾸기", label: "제목", value: d.title, ok: "바꾸기" });
  if (!title || title === d.title) return;
  let res;
  try { res = await (await api("/api/studio/rename", { method: "POST", body: JSON.stringify({ path: d.path, title }) })).json(); } catch (e) { return toast(e.message); }
  if (!st) return;
  st.docs.forEach(x => { if (x.path === d.path) x.title = res.title; });
  if (st.doc?.path === d.path) st.doc.title = res.title;
  renderStudio(); toast("제목을 바꿨어요");
}
async function openDoc(d) {
  st.view = "doc"; st.doc = { ...d, markdown: "" }; renderStudio();
  try { st.doc.markdown = (await (await api(`/api/studio/doc?path=${encodeURIComponent(d.path)}`)).json()).markdown; }
  catch (e) { st.doc.markdown = `> ${e.message}`; }
  if (st?.view === "doc") renderStudio();
}
function askStudio(kind) {
  if (genBusy()) return toast("이미 다른 자료를 만드는 중이에요. 끝난 뒤에 다시 만들어 주세요");
  const t = ST_TYPES[kind];
  $("#stDlgTitle").textContent = t.name;
  $("#stDlgDesc").textContent = `${st.subject} — ${t.desc}`;
  $("#stCustomWrap").hidden = kind !== "custom";
  $("#stCustom").value = ""; $("#stScope").value = "";
  $("#stDlg").dataset.kind = kind;
  $("#stDlg").returnValue = ""; $("#stDlg").showModal();
  (kind === "custom" ? $("#stCustom") : $("#stScope")).focus();
}
$("#stDlg").addEventListener("close", () => {
  if ($("#stDlg").returnValue !== "ok" || !st) return;
  const kind = $("#stDlg").dataset.kind, custom = $("#stCustom").value.trim();
  if (kind === "custom" && !custom) return toast("무엇을 만들지 적어주세요");
  generateStudio(kind, $("#stScope").value.trim(), custom);
});

async function generateStudio(kind, scope, custom) {
  if (genBusy()) return toast("이미 다른 자료를 만드는 중이에요. 끝난 뒤에 다시 만들어 주세요");
  const g = { kind, scope, subject: st.subject, tools: [], err: null, t0: Date.now() };
  g.timer = setInterval(() => document.querySelectorAll(".st-time").forEach(el => { el.textContent = elapsed(g.t0); }), 1000);
  st.gen = g; st.view = "gen";
  renderStudio();  // 따로 돌아가서, 만드는 동안 질문하거나 퀴즈를 만들거나 저장된 자료를 볼 수 있다
  const mine = () => st?.gen === g;  // 취소됐거나 스튜디오를 새로 열었으면 이 작업 결과는 버린다
  let saved = null;
  try {
    const res = await api("/api/studio/generate", { method: "POST", stream: true, body: JSON.stringify({ subject: g.subject, kind, scope, custom }) });
    await readEvents(res, ev => {
      if (!mine()) return;
      if (ev.type === "tool") { g.tools.push(ev.label); if (st.view === "gen") renderStudio(); }  // 목록·문서를 보는 중엔 다시 그리지 않는다 (스크롤 유지)
      else if (ev.type === "saved") saved = ev;
      else if (ev.type === "error") g.err = ev.message;
    });
  } catch (e) { g.err = e.message; }
  clearInterval(g.timer);
  if (!mine()) return;
  const watching = studioShown() && st.view === "gen";  // 진행 화면을 보고 있던 경우만 결과 화면으로 넘긴다
  if (!studioShown()) toast(saved ? "스튜디오 자료가 준비됐어요. 스튜디오 메뉴에서 볼 수 있어요" : "스튜디오 자료를 만들지 못했어요. 스튜디오 메뉴에서 확인해 주세요");
  if (saved) {
    st.gen = null;
    let docs = [];
    try { docs = (await (await api(`/api/studio?subject=${encodeURIComponent(g.subject)}`)).json()).docs; } catch {}
    const d = docs.find(x => x.path === saved.path);
    if (st.subject === g.subject) st.docs = docs;
    if (st.view === "gen") {  // 진행 화면(또는 스튜디오를 닫아 둔 채 진행 화면)이었으면 바로 만든 자료를 연다
      if (d) { if (watching) toast("저장했어요"); st.subject = g.subject; return openDoc(d); }
      st.view = "home"; return loadStudio();
    }
    if (studioShown()) toast(`${ST_TYPES[g.kind].name}을(를) 저장했어요. 목록에서 볼 수 있어요`);
    if (st.view === "home") renderStudio();  // 문서를 읽는 중이면 그대로 둔다
    return;
  }
  g.err ||= "결과를 받지 못했어요. 범위를 좁혀서 다시 해보세요.";
  if (studioShown() && st.view !== "gen") toast(`${ST_TYPES[g.kind].name}을(를) 만들지 못했어요. 목록 위 알림에서 이유를 볼 수 있어요`);
  if (st.view !== "doc") renderStudio();
}
document.addEventListener("keydown", e => {
  if (!studioShown() || e.isComposing || document.querySelector("dialog[open]")) return;
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "f" && st.view === "doc") { e.preventDefault(); return openFind(); }
  if (e.key === "Escape") { e.preventDefault(); if (!$("#stFind").hidden) return closeFind(); st.view === "home" ? goHome(closeStudio) : $("#stExit").click(); }
});

/* 정리 자료 안에서 찾기: 앱 창(pywebview)은 브라우저 Ctrl+F가 꺼져 있어 직접 만든다.
   DOM은 건드리지 않고 CSS Highlight API로 칠한다 (KaTeX·mermaid가 깨지지 않게) */
const fd = { ranges: [], i: -1 };
const HL = typeof Highlight === "function" && CSS.highlights;
function openFind() {
  $("#stFind").hidden = false;
  const q = $("#stFindQ"); q.focus(); q.select();
  if (q.value) runFind();
}
function closeFind() {
  $("#stFind").hidden = true; clearFind();
}
function clearFind() {
  fd.ranges = []; fd.i = -1; $("#stFindN").textContent = "";
  if (HL) { CSS.highlights.delete("st-find"); CSS.highlights.delete("st-find-cur"); }
}
function runFind(keepPos = false) {
  const q = $("#stFindQ").value.trim().toLowerCase(), doc = $("#stDoc");
  const prev = fd.i; clearFind();
  if (!q || !doc) return;
  // 글자 노드를 이어 붙여 찾는다 (**굵게** 처럼 노드가 갈려도 찾게)
  const nodes = [], walker = document.createTreeWalker(doc, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.parentElement.closest(".katex-mathml, svg, script, style") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  let text = "";
  for (let n; (n = walker.nextNode());) { nodes.push({ n, at: text.length }); text += n.data; }
  const hay = text.toLowerCase();
  const locate = pos => {  // 이어 붙인 위치 → (노드, 노드 안 위치)
    let lo = 0, hi = nodes.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (nodes[m].at <= pos) lo = m; else hi = m - 1; }
    return [nodes[lo].n, pos - nodes[lo].at];
  };
  for (let p = hay.indexOf(q); p >= 0 && fd.ranges.length < 2000; p = hay.indexOf(q, p + q.length)) {
    const r = new Range(), [sn, so] = locate(p), [en, eo] = locate(p + q.length - 1);
    r.setStart(sn, so); r.setEnd(en, eo + 1); fd.ranges.push(r);
  }
  if (!fd.ranges.length) { $("#stFindN").textContent = "없음"; return; }
  if (HL) CSS.highlights.set("st-find", new Highlight(...fd.ranges));
  stepFind(0, keepPos && prev >= 0 ? Math.min(prev, fd.ranges.length - 1) : 0);
}
function stepFind(d, to) {
  const n = fd.ranges.length; if (!n) return;
  fd.i = to ?? (fd.i + d + n) % n;
  const r = fd.ranges[fd.i];
  if (HL) CSS.highlights.set("st-find-cur", new Highlight(r));
  $("#stFindN").textContent = `${fd.i + 1}/${n}`;
  const stage = $("#stStage"), box = r.getBoundingClientRect(), sb = stage.getBoundingClientRect();
  if (box.top < sb.top + 60 || box.bottom > sb.bottom - 20) stage.scrollTop += box.top - sb.top - sb.height / 3;
}
let findT = null;
$("#stFindQ").addEventListener("input", () => { clearTimeout(findT); findT = setTimeout(runFind, 120); });
$("#stFindQ").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); clearTimeout(findT); if (fd.ranges.length) stepFind(e.shiftKey ? -1 : 1); else runFind(); }
  // ↑·↓로 이전·다음 결과 (아직 안 찾았으면 먼저 찾기)
  if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !e.isComposing) {
    e.preventDefault(); clearTimeout(findT);
    if (fd.ranges.length) stepFind(e.key === "ArrowUp" ? -1 : 1);
    else runFind();  // 첫 결과로 간다
  }
});
$("#stFindPrev").onclick = () => { stepFind(-1); $("#stFindQ").focus(); };
$("#stFindNext").onclick = () => { stepFind(1); $("#stFindQ").focus(); };
$("#stFindClose").onclick = closeFind;
