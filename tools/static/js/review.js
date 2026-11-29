// 복습 카드
/* ── 복습 카드 (Claude 없이 바로 처리) ── */
const RV_BTNS = [
  { key: "again", label: "다시", hotkey: "1" },
  { key: "hard", label: "어려움", hotkey: "2" },
  { key: "good", label: "좋음", hotkey: "3" },
  { key: "easy", label: "쉬움", hotkey: "4" },
];
let rv = null; // { queue, total, done, revealed, counts, weak, scope, log, id, practice }
let rl = null; // 복습 기록 화면 { list, subj, due, rec(열어 본 기록), peek }
const RV_LABEL = Object.fromEntries(RV_BTNS.map(b => [b.key, b.label]));

function fmtDays(d) {
  if (d <= 1) return "내일";
  if (d < 30) return `${d}일 뒤`;
  if (d < 365) return `${Math.round(d / 30)}개월 뒤`;
  return `${(d / 365).toFixed(1).replace(/\.0$/, "")}년 뒤`;
}

function showReviewView() {
  if (pv) closePlan();
  if (qz || ql) closeQuiz();
  if (st) closeStudio();
  if (hv) closeHistory();
  $("main").classList.add("reviewing"); $("#review").hidden = false;
  if (document.activeElement) document.activeElement.blur(); // 입력창에 커서가 있으면 단축키가 안 먹음
}
function setReviewTop(list, title = "복습 기록") {
  $("#rvHead").hidden = $("#rvSp").hidden = !list;
  $("#rvHead").textContent = title;
  $("#rvProg").hidden = !!list;
  $("#rvExit").title = list ? "닫기 (Esc)" : "복습 기록으로 (Esc)";
  if (list) $("#rvLeft").textContent = "";
}
// 복습 메뉴 → 복습 기록 목록 (맨 위에 오늘 복습할 카드, 아래에 지난 복습)
function openReview() {
  if (rv) { showReviewView(); return renderReview(); }
  showReviewList();
}
async function startReview() {
  if (busy) return toast("답변이 끝난 뒤에 시작할 수 있어요");
  let cards;
  try { cards = (await (await api(`/api/review${current ? `?subject=${encodeURIComponent(current)}` : ""}`)).json()).cards; }
  catch (e) { return toast("복습 카드를 불러오지 못했어요: " + e.message); }
  rv = { queue: cards.map(c => ({ card: c, repeat: false })), total: cards.length, done: 0, revealed: false,
         counts: { again: 0, hard: 0, good: 0, easy: 0 }, weak: new Map(), scope: current, log: [], id: null };
  rl = null; showReviewView(); setReviewTop(false); renderReview();
}
function closeReview() {
  rv = null; rl = null; $("main").classList.remove("reviewing"); $("#review").hidden = true;
  loadState(); $("#input").focus();
}
// 매긴 카드마다 서버(data/reviews)에 기록. 순서대로 보내고 id는 보낼 때 읽는다
let reviewSaving = Promise.resolve();
function saveReview(me = rv) {
  if (!me || me.practice || !me.log.length) return;
  const snap = JSON.parse(JSON.stringify({ scope: me.scope, total: me.total, done: !me.queue.length, items: me.log }));
  reviewSaving = reviewSaving.then(async () => {
    try { me.id = (await (await api("/api/reviews/save", { method: "POST", body: JSON.stringify({ ...snap, id: me.id || null }) })).json()).id; }
    catch (e) { toast("복습을 기록하지 못했어요: " + e.message); }
  });
}

async function showReviewList() {
  rv = null;
  rl = rl || { list: null, subj: current ?? "", due: null };
  rl.rec = null; rl.peek = null;
  showReviewView(); setReviewTop(true);
  $("#rvActions").innerHTML = ""; $("#rvActions").hidden = true;
  if (!rl.list) $("#rvStage").innerHTML = '<div class="st-wrap"><div class="typing">불러오는 중</div></div>';
  else renderReviewList();
  await reviewSaving;  // 방금 매긴 것까지 목록에 보이게
  const [l, d] = await Promise.allSettled([
    api("/api/reviews").then(r => r.json()),
    api(`/api/review${current ? `?subject=${encodeURIComponent(current)}` : ""}`).then(r => r.json())]);
  if (!rl) return;
  rl.list = l.status === "fulfilled" ? l.value.reviews : (rl.list || []);
  rl.due = d.status === "fulfilled" ? d.value.cards.length : null;
  if (l.status === "rejected") toast(l.reason.message);
  renderReviewList();
}
const miniDist = c => `<span class="mini">${RV_BTNS.map(b => c[b.key] ? `<i class="c-${b.key}" style="flex:${c[b.key]}"></i>` : "").join("")}</span>`;
function renderReviewList() {
  if (!rl || !rl.list || rl.rec) return;
  const all = rl.list;
  const count = new Map();
  for (const r of all) count.set(r.scope ?? null, (count.get(r.scope ?? null) || 0) + 1);
  const order = state.subjects.map(s => s.name);
  const rank = a => a === null ? -1 : order.includes(a) ? order.indexOf(a) : 1e6;
  const subs = [...count.keys()].sort((a, b) => rank(a) - rank(b));
  if (rl.subj !== "" && !count.has(rl.subj)) rl.subj = "";
  const chips = subs.length > 1 ? `<div class="chips" role="group" aria-label="과목으로 거르기">
      <button class="chip-btn${rl.subj === "" ? " on" : ""}" data-s="">전체<span class="c">${all.length}</span></button>
      ${subs.map((s, i) => `<button class="chip-btn${rl.subj === s ? " on" : ""}" data-k="${i}">${esc(s ?? "전체 과목")}<span class="c">${count.get(s)}</span></button>`).join("")}
    </div>` : "";
  const list = all.filter(r => rl.subj === "" || (r.scope ?? null) === rl.subj);
  const groups = new Map();
  for (const r of list) { const g = chatGroup(r.updated); if (!groups.has(g)) groups.set(g, []); groups.get(g).push(r); }
  const due = rl.due, where = current ? `${esc(current)}에서 ` : "";
  const top = `<div class="rv-due"><span class="ic">${icon("review")}</span><span class="tx">
      <b>${due === null ? "오늘 복습할 카드를 확인하지 못했어요" : due ? `오늘 복습할 카드 ${due}장` : "오늘 복습할 카드가 없어요"}</b>
      <span>${due ? `${where}복습해요. 매긴 결과는 아래 기록에 남아요.` : `${where}퀴즈를 풀면 틀린 문제가 복습 카드로 쌓여요.`}</span></span>
      ${due ? `<button class="btn primary" id="rlStart">복습 시작<kbd>Enter</kbd></button>` : `<button class="btn" id="rlQuiz">${icon("quiz", 16)}퀴즈 풀기</button>`}</div>`;
  $("#rvStage").innerHTML = `<div class="st-wrap">${top}${chips}${!all.length
      ? '<div class="blank">아직 복습 기록이 없어요. 복습을 하면 어떤 카드를 어떻게 매겼는지 여기에 남아요.</div>'
      : [...groups].map(([g, rs]) => `<div class="chat-group"><div class="st-h">${g}</div><div class="chat-list">${rs.map(r => `
        <div class="chat-row" data-id="${r.id}" role="button" tabindex="0" title="눌러서 매긴 카드를 다시 봐요">
          <span class="ic">${icon("review")}</span>
          <span class="tx"><b>${esc(r.title)}</b>${meta([`${r.count}장 복습`, r.counts.again && `다시 ${r.counts.again}`, r.counts.hard && `어려움 ${r.counts.hard}`, !r.done && `${r.total}장 중 중간에 멈춤`])}</span>
          <span class="when">${miniDist(r.counts)}${esc(chatWhen(r.updated))}</span>
          <span class="ops"><button class="icon-btn ren" title="제목 바꾸기" aria-label="제목 바꾸기">${icon("edit", 16)}</button><button class="icon-btn del" title="삭제" aria-label="삭제">${icon("trash", 16)}</button></span>
        </div>`).join("")}</div></div>`).join("")}</div>`;
  const b = $("#rlStart"); if (b) b.onclick = startReview;
  const q = $("#rlQuiz"); if (q) q.onclick = () => { closeReview(); openQuizSetup(); };
  $("#rvStage").querySelectorAll(".chip-btn").forEach(c => c.onclick = () => { rl.subj = c.dataset.s === "" ? "" : subs[+c.dataset.k]; renderReviewList(); });
  $("#rvStage").querySelectorAll(".chat-row[data-id]").forEach(row => {
    const id = row.dataset.id;
    row.onclick = () => openReviewRecord(id);
    row.onkeydown = e => { if (e.key === "Enter" && e.target === row) { e.stopPropagation(); openReviewRecord(id); } };
    row.querySelector(".del").onclick = e => { e.stopPropagation(); deleteReviewRecord(id); };
    row.querySelector(".ren").onclick = e => { e.stopPropagation(); renameReviewRecord(id); };
  });
}
async function openReviewRecord(id) {
  let rec;
  try { rec = await (await api(`/api/reviews/get?id=${id}`)).json(); } catch (e) { return toast(e.message); }
  if (!rl) return;
  rl.rec = rec; rl.peek = null; renderReviewRecord(); $("#rvStage").scrollTop = 0;
}
function backFromRecord() {
  if (rl.peek !== null) { rl.peek = null; return renderReviewRecord(); }
  showReviewList();
}
function renderReviewRecord() {
  const rec = rl.rec, items = rec.items || [];
  setReviewTop(true, rec.title);
  if (rl.peek !== null) {  // 카드 하나 다시 보기
    const it = items[rl.peek];
    $("#rvStage").innerHTML = `<div class="sheet">
        <div class="tags"><span class="tag">${esc(it.subject)}</span>${it.topic ? `<span class="tag">${esc(it.topic)}</span>` : ""}<span class="tag">내가 매긴 것: ${RV_LABEL[it.button]}</span>${it.interval ? `<span class="tag">다음 복습 ${fmtDays(it.interval)}</span>` : ""}</div>
        <div class="q-text bubble md">${md(it.question)}</div>
        <div class="answer-sec bubble md">${md(it.answer)}</div>
        <div class="src cite-src">출처 ${linkCites(esc(it.source))}</div></div>`;
    $("#rvActions").hidden = false;
    $("#rvActions").innerHTML = `<div class="row"><span class="grow">${rl.peek + 1} / ${items.length}</span>
      ${rl.peek > 0 ? '<button class="btn" id="rdPrev">이전 카드</button>' : ""}
      <button class="btn primary" id="rdBack">기록으로 돌아가기<kbd>Enter</kbd></button></div>`;
    $("#rdBack").onclick = backFromRecord;
    const pv = $("#rdPrev"); if (pv) pv.onclick = () => { rl.peek--; renderReviewRecord(); };
    return;
  }
  const c = Object.fromEntries(RV_BTNS.map(b => [b.key, items.filter(it => it.button === b.key).length]));
  const hard = items.filter(it => it.button === "again" || it.button === "hard");
  $("#rvActions").innerHTML = ""; $("#rvActions").hidden = true;
  $("#rvStage").innerHTML = `<div class="result">
      <h2>${items.length}장을 복습했어요</h2>
      <p>${meta([rec.scope || "전체 과목", chatWhen(rec.created), !rec.done && `${rec.total}장 중 중간에 멈춤`])}</p>
      <div class="dist">${RV_BTNS.map(b => c[b.key] ? `<i class="c-${b.key}" style="flex:${c[b.key]}"></i>` : "").join("")}</div>
      <div class="legend">${RV_BTNS.map(b => `<span><i class="c-${b.key}"></i>${b.label} <b>${c[b.key]}</b></span>`).join("")}</div>
      <div class="marks">${items.map((it, i) => `<button class="mark-row" data-i="${i}" title="눌러서 질문과 정답 보기"><span class="ic rate c-${it.button}">${RV_LABEL[it.button]}</span>
        <span class="q bubble md">${md(it.question.split("\n")[0])}</span><span class="tp">${esc(it.topic || "")}</span></button>`).join("")}</div>
      <div class="row">
        ${hard.length ? `<button class="btn primary" id="rdPractice">${icon("review", 16)}헷갈린 카드 ${hard.length}장 다시 보기</button>` : ""}
        <button class="btn ghost" id="rdList">복습 기록</button></div>
      ${hard.length ? '<p class="note">다시 보기는 연습이라 복습 날짜는 바뀌지 않아요.</p>' : ""}</div>`;
  $("#rvStage").querySelectorAll(".mark-row").forEach(b => b.onclick = () => { rl.peek = +b.dataset.i; renderReviewRecord(); $("#rvStage").scrollTop = 0; });
  $("#rdList").onclick = showReviewList;
  const pr = $("#rdPractice"); if (pr) pr.onclick = () => {
    rv = { queue: hard.map(card => ({ card, repeat: true })), total: hard.length, done: 0, revealed: false,
           counts: { again: 0, hard: 0, good: 0, easy: 0 }, weak: new Map(), scope: rec.scope, log: [], practice: true };
    rl = null; setReviewTop(false); renderReview();
  };
}
async function deleteReviewRecord(id) {
  const r = rl?.list.find(x => x.id === id);
  if (!await ask({ title: "복습 기록을 삭제할까요?", desc: `"${r?.title || "이 복습"}" 기록을 컴퓨터 휴지통으로 옮겨요. 복습 카드와 다음 복습 날짜는 그대로예요.`, ok: "삭제", danger: true })) return;
  try { await api("/api/reviews/delete", { method: "POST", body: JSON.stringify({ id }) }); } catch (e) { return toast(e.message); }
  toast("복습 기록을 삭제했어요");
  showReviewList();
}
async function renameReviewRecord(id) {
  const r = rl?.list.find(x => x.id === id);
  const title = await ask({ title: "복습 제목 바꾸기", label: "제목", value: r?.title || "", ok: "바꾸기" });
  if (!title) return;
  try { await api("/api/reviews/rename", { method: "POST", body: JSON.stringify({ id, title }) }); } catch (e) { return toast(e.message); }
  showReviewList();
}

function renderReview() {
  const stage = $("#rvStage"), actions = $("#rvActions");
  const left = rv.queue.length;
  $("#rvBar").style.width = rv.total ? `${(rv.done / rv.total) * 100}%` : "100%";
  $("#rvLeft").textContent = left ? `${left}장 남음` : "";
  actions.hidden = false;
  if (!left) return renderReviewDone();

  const { card, repeat } = rv.queue[0];
  stage.innerHTML = `<div class="sheet">
      <div class="tags">${rv.practice ? '<span class="tag again">다시 보기</span>' : repeat ? '<span class="tag again">한 번 더</span>' : ""}
        <span class="tag">${esc(card.subject)}</span>${card.topic ? `<span class="tag">${esc(card.topic)}</span>` : ""}
        ${card.lapses ? `<span class="tag">${card.lapses}번 틀림</span>` : ""}</div>
      <div class="q-text bubble md">${md(card.question)}</div>
      ${rv.revealed ? `<div class="answer-sec bubble md">${md(card.answer)}</div>
        <div class="src cite-src">출처 ${linkCites(esc(card.source))}${card.note ? ` · ${esc(card.note)}` : ""}</div>
        <div id="rvExplain"></div>` : ""}
    </div>
    ${rv.revealed ? `<div class="sub-links"><button class="btn ghost" id="rvWhy">${icon("ask", 16)}이 개념 설명 듣기</button>${rv.practice ? "" : `<button class="btn ghost danger" id="rvDel">${icon("trash", 16)}카드 삭제</button>`}</div>` : ""}`;

  if (!rv.revealed) {
    actions.innerHTML = `<div class="rate one"><button class="show" id="rvShow">정답 보기<kbd>Space</kbd></button></div>`;
    $("#rvShow").onclick = reveal;
  } else if (repeat) {
    actions.innerHTML = `<div class="rate one"><button class="good" id="rvOk">기억났어요<small><kbd>Space</kbd></small></button></div>`;
    $("#rvOk").onclick = () => answer(null);
  } else {
    actions.innerHTML = `<div class="rate">${RV_BTNS.map(b => `<button class="${b.key}" data-k="${b.key}">${b.label}
        <small>${b.key === "again" ? "오늘 한 번 더" : fmtDays(card.preview[b.key])}<kbd>${b.hotkey}</kbd></small></button>`).join("")}</div>`;
    actions.querySelectorAll("[data-k]").forEach(el => el.onclick = () => answer(el.dataset.k));
  }
  if (rv.revealed) {
    $("#rvWhy").onclick = () => explain(card);
    if (!rv.practice) $("#rvDel").onclick = async () => {
      if (!await ask({ title: "복습 카드를 삭제할까요?", desc: "이 카드를 지우면 다시 복습에 나오지 않아요. 되돌릴 수 없어요.", ok: "삭제", danger: true })) return;
      try { await api("/api/card/delete", { method: "POST", body: JSON.stringify({ id: card.id }) }); } catch (e) { return toast(e.message); }
      rv.queue = rv.queue.filter(q => q.card.id !== card.id); rv.total -= repeat ? 0 : 1; rv.revealed = false; renderReview();
    };
  }
}
function reveal() { if (rv && !rv.revealed) { rv.revealed = true; renderReview(); } }

async function answer(button) {
  if (!rv || !rv.revealed || rv.saving) return;
  const item = rv.queue[0];
  if (button) {
    rv.saving = true;
    let r;
    try { r = await (await api("/api/grade", { method: "POST", body: JSON.stringify({ id: item.card.id, button }) })).json(); }
    catch (e) { rv.saving = false; return toast("저장하지 못했어요: " + e.message); }
    rv.saving = false;
    rv.counts[button]++; rv.done++;
    const c = item.card;
    rv.log.push({ card_id: c.id, subject: c.subject, topic: c.topic, question: c.question, answer: c.answer, source: c.source, button, interval: r.interval });
    loadState(); // 사이드바의 남은 복습 수도 바로 갱신
    if (button === "again" || button === "hard") {
      const t = item.card.topic || item.card.source; rv.weak.set(t, (rv.weak.get(t) || 0) + 1);
    }
  }
  rv.queue.shift();
  if (button === "again") rv.queue.push({ card: item.card, repeat: true }); // Anki처럼 세션 끝에 한 번 더
  if (rv.practice) rv.done++;
  if (button || !rv.queue.length) saveReview();  // 매길 때마다, 그리고 다 끝났을 때 기록
  rv.revealed = false;
  renderReview();
  $("#rvStage").scrollTop = 0;
}

function renderReviewDone() {
  $("#rvBar").style.width = "100%";
  const c = rv.counts, graded = c.again + c.hard + c.good + c.easy;
  const weak = [...rv.weak.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
  $("#rvStage").innerHTML = rv.practice
    ? `<div class="result"><h2>다시 보기를 마쳤어요</h2><p>헷갈린 카드 ${rv.total}장을 다시 봤어요. 복습 날짜는 그대로예요.</p>
        <div class="row"><button class="btn ghost" id="rvBack">복습 기록</button></div></div>`
    : graded === 0
    ? `<div class="result"><h2>오늘 복습할 카드가 없어요</h2>
        <p>${rv.scope ? `${esc(rv.scope)}에서 ` : ""}퀴즈를 풀면 틀린 문제가 복습 카드로 쌓여요.</p>
        <div class="row"><button class="btn primary" id="rvQuiz">${icon("quiz", 16)}퀴즈 풀기</button><button class="btn ghost" id="rvBack">닫기</button></div></div>`
    : `<div class="result"><h2>오늘 복습을 마쳤어요</h2><p>${graded}장을 복습했고, 다음 복습 날짜는 자동으로 정해졌어요.</p>
        <div class="dist">${RV_BTNS.map(b => c[b.key] ? `<i class="c-${b.key}" style="flex:${c[b.key]}"></i>` : "").join("")}</div>
        <div class="legend">${RV_BTNS.map(b => `<span><i class="c-${b.key}"></i>${b.label} <b>${c[b.key]}</b></span>`).join("")}</div>
        ${weak.length ? `<div class="weak"><b>헷갈린 주제</b>${weak.map(([t, n]) => `${esc(t)}${n > 1 ? ` (${n}번)` : ""}`).join(", ")}</div>` : ""}
        <div class="row">${weak.length ? `<button class="btn primary" id="rvWeak">${icon("target", 16)}헷갈린 주제 정리</button>` : ""}<button class="btn ghost" id="rvBack">복습 기록</button></div></div>`;
  $("#rvActions").innerHTML = ""; $("#rvActions").hidden = true;
  $("#rvLeft").textContent = "";
  $("#rvBack").onclick = showReviewList;
  const q = $("#rvQuiz"); if (q) q.onclick = () => { closeReview(); openQuizSetup(); };
  const w = $("#rvWeak"); if (w) w.onclick = () => {
    const topics = weak.map(([t]) => t).join(", ");
    send(`[현재 과목: ${rv.scope ?? "전체"}]\n방금 복습에서 헷갈린 주제: ${topics}\n이 주제들을 강의자료 기반으로 다시 정리해줘. 내가 헷갈릴 만한 포인트 위주로.`, `헷갈린 주제 정리: ${topics}`);
  };
}

async function explain(card) {
  const box = $("#rvExplain"), btn = $("#rvWhy");
  if (!box || busy) return;
  btn.disabled = true; busy = true;
  box.className = "explain bubble md"; box.innerHTML = '<span class="typing">자료에서 찾는 중</span>';
  const msg = `[복습 카드 설명 요청 — 과목: ${card.subject}]\n질문: ${card.question}\n정답: ${card.answer}\n출처: ${card.source}\n\n이 개념을 강의자료 근거로 5줄 이내로 설명해줘. 왜 이게 답인지, 헷갈리기 쉬운 점 위주로. 확인 질문과 카드 저장은 하지 마.`;
  let text = "";
  try {
    const res = await api("/api/chat", { method: "POST", stream: true, body: JSON.stringify({ message: msg, session_id: null }) });
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).error; } catch {} throw new Error(m); }
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const ev = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
        if (!document.body.contains(box)) continue; // 다음 카드로 넘어감
        if (ev.type === "text") { text += ev.delta; box.innerHTML = md(text); }
        else if (ev.type === "tool" && !text) box.innerHTML = `<span class="typing">${esc(ev.label)}</span>`;
        else if (ev.type === "error") box.innerHTML += `<div class="err">${esc(ev.message)}</div>`;
      }
    }
  } catch (e) { if (document.body.contains(box)) box.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  busy = false; if (document.body.contains(btn)) btn.disabled = false;
}

document.addEventListener("keydown", e => {
  if ((!rv && !rl) || $("#review").hidden || e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
  if (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
  if (document.querySelector("dialog[open]")) return;
  if (rl) {  // 복습 기록 화면: Esc = 한 단계 뒤로·닫기, Enter = 복습 시작 / 기록으로 돌아가기
    if (e.key === "Escape") { e.preventDefault(); return rl.rec ? backFromRecord() : closeReview(); }
    if (e.key === "Enter" && !e.target.closest?.("button, .chat-row")) {
      if (rl.rec && rl.peek !== null) { e.preventDefault(); return backFromRecord(); }
      if (!rl.rec && $("#rlStart")) { e.preventDefault(); return startReview(); }
    }
    return;
  }
  if (e.key === "Escape") { e.preventDefault(); return showReviewList(); }  // 매긴 카드는 이미 기록돼 있음
  if (!rv.queue.length) return;
  if (e.key === " " || e.key === "Enter") {
    e.preventDefault();
    if (!rv.revealed) reveal(); else if (rv.queue[0].repeat) answer(null); else if (e.key === " ") answer("good");
    return;
  }
  const b = RV_BTNS.find(x => x.hotkey === e.key);
  if (b && rv.revealed && !rv.queue[0].repeat) { e.preventDefault(); answer(b.key); }
});
$("#rvExit").onclick = () => !rl ? showReviewList() : rl.rec ? backFromRecord() : closeReview();
