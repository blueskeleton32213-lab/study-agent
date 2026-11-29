// 퀴즈
/* ── 퀴즈 (출제는 Claude 한 번, 객관식 채점은 바로, 서술형만 Claude 채점) ── */
let qz = null; // { cfg, qs, idx, phase: gen|answer|grading|feedback|error|done, saved, retry, tools, err }
const VERDICT = { correct: ["✓", "정답"], partial: ["△", "부분 정답"], wrong: ["✗", "오답"] };
const KEYS = ["A", "B", "C", "D"];
let ql = null; // 퀴즈 기록 목록 화면 { list, q, subj }
// 퀴즈는 서버(data/quizzes)에 저장한다. 저장은 순서대로 하나씩 보내고, id는 보낼 때 읽어서 중복 생성을 막는다
let quizSaving = Promise.resolve();
function saveQuiz(me = qz) {
  if (!me?.qs?.length || me.phase === "gen" || me.phase === "error") return;
  const phase = me.peek ? "done" : me.phase === "grading" ? "answer" : me.phase;
  const snap = JSON.parse(JSON.stringify({ cfg: me.cfg, qs: me.qs.map(({ gradeErr, ...q }) => q), idx: me.idx, phase,
    retry: !!me.retry, styleUsed: !!me.styleUsed, saved: !!me.saved, savedCount: me.savedCount || 0 }));
  quizSaving = quizSaving.then(async () => {
    try {
      const r = await (await api("/api/quizzes/save", { method: "POST", body: JSON.stringify({ ...snap, id: me.id || null }) })).json();
      me.id = r.id; me.title = r.title;
    } catch (e) { toast("퀴즈를 기록하지 못했어요: " + e.message); }
  });
}
{ // 예전에 브라우저에만 남아 있던 풀던 퀴즈를 기록으로 옮겨둔다
  const old = store.get("quiz", null);
  if (old?.qs?.length) saveQuiz({ ...old, id: null });
  store.set("quiz", null);
}

async function openQuizSetup() {
  if (qz && !ql) { showQuizView(); return renderQuiz(); }  // 뒤에서 만들던(또는 풀던) 퀴즈로 돌아가기
  return showQuizList();
}
function openQuizDialog() {
  if (busy) return toast("답변이 끝난 뒤에 시작할 수 있어요");
  if (qz?.phase === "gen") return toast("만들고 있는 퀴즈가 끝난 뒤에 새로 만들 수 있어요");
  const subs = state.subjects.filter(s => s.files.length);
  if (!subs.length) return toast("먼저 과목을 만들고 자료를 넣어주세요");
  const sel = $("#qSubj"); sel.innerHTML = "";
  for (const s of subs) { const o = document.createElement("option"); o.textContent = s.name; if (s.name === current) o.selected = true; sel.append(o); }
  $("#qRange").value = ""; $("#quizDlg").returnValue = ""; $("#quizDlg").showModal();
  loadQuizStyle(sel.value);
}
let qStyle = null; // { info, noteOrig, picksOrig }
async function loadQuizStyle(subject) {
  qStyle = null;
  $("#qStyleInfo").textContent = "시험 자료를 확인하는 중…"; $("#qNote").value = ""; $("#qPicks").value = "";
  try { const info = await (await api(`/api/style?subject=${encodeURIComponent(subject)}`)).json(); qStyle = { info, noteOrig: info.note || "", picksOrig: info.picks || "" }; }
  catch (e) { $("#qStyleInfo").textContent = e.message; return; }
  $("#qNote").value = qStyle.info.note || "";
  $("#qPicks").value = qStyle.info.picks || "";
  // 시험 자료·찝어준 문제가 있으면 시험 스타일을 기본으로, 없으면 메모가 있을 때만
  setQuizStyle(qStyle.info.has_exam || qStyle.info.picks || qStyle.info.note ? "exam" : "plain");
}
function setQuizStyle(v) {
  document.querySelectorAll("#qStyle button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  updateQuizStyleInfo();
}
function updateQuizStyleInfo() {
  if (!qStyle) return;
  const i = qStyle.info, note = $("#qNote").value.trim(), picks = $("#qPicks").value.trim(), v = $("#qStyle .on").dataset.v;
  const analyzable = i.has_exam || !!picks;
  const examOk = analyzable || !!note;
  $("#qStyle [data-v=exam]").disabled = !examOk;
  if (!examOk && v === "exam") return setQuizStyle("plain");
  const files = i.files.slice(0, 2).join(", ") + (i.files.length > 2 ? ` 외 ${i.files.length - 2}개` : "");
  const what = [i.has_exam ? `시험 자료 <b>${i.files.length}개</b>` : "", picks ? "<b>찝어준 문제</b>" : ""].filter(Boolean).join(" + ");
  const fresh = i.guide && !i.stale && picks === qStyle.picksOrig.trim();  // 찝어준 문제를 고치면 다시 분석
  let html;
  if (v === "plain") html = "강의자료 내용으로 일반 퀴즈를 내요.";
  else if (analyzable && fresh) html = `${what}를 분석한 스타일로 내요 (${esc(i.analyzed)} 분석)${picks ? ", 찝어준 문제의 변형 위주로" : ""}${note ? ", 아래 메모를 가장 우선해요" : ""}.<a id="qGuide">분석 내용 보기</a><a id="qReanalyze">다시 분석</a>`;
  else if (analyzable) html = `${what}${i.has_exam && !picks ? `(${esc(files)})` : ""}를 ${i.guide ? "바뀐 내용으로 다시" : "처음 한 번"} 분석하고 출제해요. 1분쯤 더 걸려요.`
    + (i.guide ? `<a id="qGuide">예전 분석 보기</a>` : "");  // 오래된 분석도 열어볼 수 있게
  else html = "이 과목엔 시험·기출 자료가 없어서 아래에 적은 교수님 스타일대로 내요.";
  $("#qStyleInfo").innerHTML = html;
  $("#qNoteLabel").innerHTML = i.has_exam ? '교수님 출제 스타일 <span class="opt">(선택, 시험 자료 분석보다 우선)</span>'
    : '교수님 출제 스타일 <span class="opt">(이 과목엔 시험 자료가 없어서 여기 적은 내용이 기준이 돼요)</span>';
  const g = $("#qGuide"); if (g) g.onclick = () => {
    const old = !fresh;
    $("#guideTitle").textContent = `${i.subject} 시험 스타일${old ? " (예전 분석)" : ""}`;
    $("#guideMeta").textContent = old
      ? `${i.analyzed}에 분석한 예전 내용이에요. 그 뒤로 시험 자료나 찝어준 문제가 바뀌어서, 다음 시험 스타일 퀴즈를 만들 때 다시 분석해요.`
      : `시험 자료 ${i.files.length}개${i.picks ? "와 찝어준 문제" : ""}를 ${i.analyzed}에 분석한 내용이에요. 시험 자료나 찝어준 문제가 바뀌면 자동으로 다시 분석해요.`;
    $("#guideBody").innerHTML = md(i.guide); $("#guideDlg").showModal();
  };
  const r = $("#qReanalyze"); if (r) r.onclick = async () => {
    try { await api("/api/style/reset", { method: "POST", body: JSON.stringify({ subject: i.subject }) }); } catch (e) { return toast(e.message); }
    i.guide = null; i.stale = true; updateQuizStyleInfo();
  };
}
$("#qSubj").onchange = e => loadQuizStyle(e.target.value);
$("#qStyle").onclick = e => { const b = e.target.closest("button"); if (b && !b.disabled) setQuizStyle(b.dataset.v); };
$("#qNote").oninput = $("#qPicks").oninput = updateQuizStyleInfo;
function showQuizView() {
  if (pv) closePlan();
  if (rv || rl) closeReview();
  if (st) closeStudio();
  if (hv) closeHistory();
  $("main").classList.add("quizzing"); $("#quizv").hidden = false;
  if (document.activeElement) document.activeElement.blur();
}
function quizShown() { return !!qz && !ql && !$("#quizv").hidden; }
function setQuizTop(list) {
  $("#qzHead").hidden = $("#qzSp").hidden = $("#qzNewTop").hidden = !list;
  $("#qzProg").hidden = !!list;
  $("#qzExit").title = list ? "닫기 (Esc)" : "퀴즈 기록으로 (Esc)";
  if (list) $("#qzLeft").textContent = "";
}
function closeQuiz(cancel = false) {
  ql = null;
  if (qz?.phase === "gen" && !cancel) {  // 출제 중에 다른 화면으로 가면 멈추지 않고 뒤에서 계속 만든다
    $("main").classList.remove("quizzing"); $("#quizv").hidden = true;
    return;
  }
  if (qz?.phase === "gen") api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "quiz" }) }).catch(() => {});
  saveQuiz(); qz = null;
  $("main").classList.remove("quizzing"); $("#quizv").hidden = true;
  loadState();
}
function exitQuiz() { showQuizList(); }  // 푼 곳까지 기록돼 있어서 확인 없이 목록으로

/* 퀴즈 기록 목록: 만든 퀴즈가 대화 기록처럼 남고, 눌러서 이어 풀거나 결과·해설을 다시 본다 */
async function showQuizList() {
  if (qz && qz.phase !== "gen") { saveQuiz(); qz = null; }  // 만드는 중인 퀴즈는 뒤에서 계속
  ql = ql || { list: null, subj: current ?? "" };
  showQuizView(); setQuizTop(true);
  $("#qzActions").innerHTML = ""; $("#qzActions").hidden = true;
  if (!ql.list) $("#qzStage").innerHTML = '<div class="st-wrap"><div class="typing">불러오는 중</div></div>';
  else renderQuizList();
  await loadQuizList();
}
async function loadQuizList() {
  if (!ql) return;
  await quizSaving;  // 방금 저장한 내용이 목록에 보이게
  try { ql.list = (await (await api("/api/quizzes")).json()).quizzes; }
  catch (e) { ql.list = ql.list || []; toast(e.message); }
  renderQuizList();
}
function renderQuizList() {
  if (!ql || !ql.list) return;
  const all = ql.list;
  const count = new Map();
  for (const r of all) count.set(r.subject ?? null, (count.get(r.subject ?? null) || 0) + 1);
  const order = state.subjects.map(s => s.name);
  const subs = [...count.keys()].sort((a, b) => (order.includes(a) ? order.indexOf(a) : 1e6) - (order.includes(b) ? order.indexOf(b) : 1e6) || String(a).localeCompare(String(b), "ko"));
  if (ql.subj !== "" && !count.has(ql.subj)) ql.subj = "";
  const chips = all.length && subs.length > 1 ? `<div class="chips" role="group" aria-label="과목으로 거르기">
      <button class="chip-btn${ql.subj === "" ? " on" : ""}" data-s="">전체<span class="c">${all.length}</span></button>
      ${subs.map((s, i) => `<button class="chip-btn${ql.subj === s ? " on" : ""}" data-k="${i}">${esc(s ?? "과목 없음")}<span class="c">${count.get(s)}</span></button>`).join("")}
    </div>` : "";
  const list = all.filter(r => ql.subj === "" || (r.subject ?? null) === ql.subj);
  const groups = new Map();
  for (const r of list) { const g = chatGroup(r.updated); if (!groups.has(g)) groups.set(g, []); groups.get(g).push(r); }
  const gen = qz?.phase === "gen" ? `<div class="chat-group"><div class="st-h">만드는 중</div><div class="chat-list">
      <div class="chat-row" id="qlGen" role="button" tabindex="0" title="눌러서 진행 상황을 봐요">
        <span class="ic">${icon("quiz")}</span>
        <span class="tx"><b>${esc(qz.cfg.subject)} · ${esc(qz.cfg.scope || "전체 범위")}</b>${meta([qz.cfg.level + " 난이도", `${qz.cfg.n}문제`])}</span>
        <span class="when"><span class="typing">만드는 중</span></span></div></div></div>` : "";
  const status = r => r.done ? `<span class="sc">${Math.round(((r.correct + r.partial * 0.5) / (r.total || 1)) * 100)}점</span> · ${esc(chatWhen(r.updated))}`
    : `<span class="go">${r.answered ? `${r.answered}/${r.total} 푸는 중` : "안 푼 퀴즈"}</span> · ${esc(chatWhen(r.updated))}`;
  $("#qzStage").innerHTML = `<div class="st-wrap">${chips}${gen}${!all.length && !gen
      ? '<div class="blank">아직 만든 퀴즈가 없어요. 오른쪽 위 <b>새 퀴즈</b>로 만들면 여기에 기록돼요.</div>'
      : [...groups].map(([g, rs]) => `<div class="chat-group"><div class="st-h">${g}</div><div class="chat-list">${rs.map(r => `
        <div class="chat-row" data-id="${r.id}" role="button" tabindex="0" title="${r.done ? "눌러서 결과와 해설을 다시 봐요" : "눌러서 이어 풀어요"}">
          <span class="ic">${icon(r.retry ? "review" : "quiz")}</span>
          <span class="tx"><b>${esc(r.title)}</b>${meta([r.subject, r.level && r.level + " 난이도", `${r.total}문제`, r.done && `${r.correct}개 맞힘`])}</span>
          <span class="when">${status(r)}</span>
          <span class="ops"><button class="icon-btn ren" title="제목 바꾸기" aria-label="제목 바꾸기">${icon("edit", 16)}</button><button class="icon-btn del" title="삭제" aria-label="삭제">${icon("trash", 16)}</button></span>
        </div>`).join("")}</div></div>`).join("")}</div>`;
  $("#qzStage").querySelectorAll(".chip-btn").forEach(b => b.onclick = () => { ql.subj = b.dataset.s === "" ? "" : subs[+b.dataset.k]; renderQuizList(); });
  const g = $("#qlGen"); if (g) g.onclick = g.onkeydown = e => { if (e.type === "click" || e.key === "Enter") { ql = null; setQuizTop(false); renderQuiz(); } };
  $("#qzStage").querySelectorAll(".chat-row[data-id]").forEach(row => {
    const id = row.dataset.id;
    row.onclick = () => openQuizRecord(id);
    row.onkeydown = e => { if (e.key === "Enter" && e.target === row) openQuizRecord(id); };
    row.querySelector(".del").onclick = e => { e.stopPropagation(); deleteQuizRecord(id); };
    row.querySelector(".ren").onclick = e => { e.stopPropagation(); renameQuizRecord(id); };
  });
}
async function openQuizRecord(id) {
  let rec;
  try { rec = await (await api(`/api/quizzes/get?id=${id}`)).json(); } catch (e) { return toast(e.message); }
  if (!rec.qs?.length) return toast("문제가 없는 기록이에요");
  if (!ql) return;  // 그사이 다른 화면으로 감
  if (qz?.phase === "gen") toast("만들던 퀴즈는 뒤에서 계속 만들어요. 다 되면 퀴즈 기록에 생겨요", 3500);
  qz = { ...rec, tools: [], peek: false };
  if (qz.phase === "feedback" && !qz.qs[qz.idx]?.verdict) qz.phase = "answer";
  ql = null; setQuizTop(false); renderQuiz(); $("#qzStage").scrollTop = 0;
}
async function deleteQuizRecord(id) {
  const r = ql?.list.find(x => x.id === id);
  if (!await ask({ title: "퀴즈 기록을 삭제할까요?", desc: `"${r?.title || "이 퀴즈"}" 기록을 컴퓨터 휴지통으로 옮겨요. 이미 만든 복습 카드는 그대로 남아요.`, ok: "삭제", danger: true })) return;
  try { await api("/api/quizzes/delete", { method: "POST", body: JSON.stringify({ id }) }); } catch (e) { return toast(e.message); }
  toast("퀴즈 기록을 삭제했어요");
  loadQuizList();
}
async function renameQuizRecord(id) {
  const r = ql?.list.find(x => x.id === id);
  const title = await ask({ title: "퀴즈 제목 바꾸기", label: "제목", value: r?.title || "", ok: "바꾸기" });
  if (!title) return;
  try { await api("/api/quizzes/rename", { method: "POST", body: JSON.stringify({ id, title }) }); } catch (e) { return toast(e.message); }
  loadQuizList();
}
$("#qzNewTop").onclick = openQuizDialog;

async function startQuiz(cfg) {
  if (busy) return toast("답변이 끝난 뒤에 시작할 수 있어요");
  if (qz && qz.phase !== "gen") saveQuiz();
  qz = { cfg, qs: [], idx: 0, phase: "gen", saved: false, retry: false, tools: [], t0: Date.now() };
  ql = null; showQuizView(); setQuizTop(false); renderQuiz();  // 출제는 따로 돌아가서, 만드는 동안 질문하기로 가도 계속 만든다
  const me = qz;
  try {
    const res = await api("/api/quiz/generate", { method: "POST", stream: true, body: JSON.stringify(cfg) });
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).error; } catch {} throw new Error(m); }
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const ev = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
        if (ev.type === "quiz") { me.qs = ev.questions.map(q => ({ ...q, user: null, verdict: null })); me.id = ev.id; me.title = ev.title; }
        if (qz !== me) continue;
        if (ev.type === "tool") { me.tools.push(ev.label); quizShown() ? renderQuiz() : null; }
        else if (ev.type === "style") me.styleUsed = ev.used;
        else if (ev.type === "error") me.err = ev.message;
      }
    }
  } catch (e) { me.err = e.message; }
  if (qz !== me) {  // 취소했거나, 만드는 동안 다른 퀴즈를 열었음 (문제는 서버가 이미 기록해 둠)
    if (me.id) { toast("새 퀴즈가 준비돼서 퀴즈 기록에 저장했어요"); loadQuizList(); }
    return;
  }
  if (me.qs.length) { me.phase = "answer"; me.err = null; } else { me.phase = "error"; me.err ||= "문제를 받지 못했어요. 범위를 바꿔서 다시 해보세요."; }
  if (ql) { if (me.qs.length) { qz = null; loadQuizList(); } else renderQuizList(); }  // 목록을 보던 중이면 목록에 바로 나타나게
  else renderQuiz();
  if ($("#quizv").hidden) toast(me.qs.length ? "퀴즈 문제가 준비됐어요. 왼쪽 퀴즈 메뉴에서 풀 수 있어요" : "퀴즈를 만들지 못했어요. 퀴즈 메뉴에서 확인해 주세요");
  if (qz === me && me.qs.length && !$("#quizv").hidden) offerWebSolve(me);
}

// 강의자료에서 답의 근거를 못 찾은 문제(basis "근거 없음")가 있으면, 몇 문제를 인터넷에서 찾을지 먼저 묻는다 (검색은 토큰이 커서)
async function offerWebSolve(me) {
  const miss = me.qs.map((q, i) => q.basis === "근거 없음" ? i : -1).filter(i => i >= 0);
  if (!miss.length || !me.id || me.web) return;
  const v = await ask({
    title: `강의자료에서 답의 근거를 못 찾은 문제가 ${miss.length}개예요`,
    desc: "몇 문제를 인터넷에서 찾아볼까요? 앞 번호부터 찾고, 한 문제에 수천 토큰이 들어요. 0이면 찾지 않아요. 인터넷에서 찾은 답에는 🌐 표시와 출처 링크가 붙어요.",
    label: `인터넷에서 찾을 문제 수 (0~${Math.min(miss.length, 10)})`, value: String(Math.min(miss.length, 10)), ok: "찾기", cancel: "찾지 않기" });
  const n = Math.min(parseInt(v, 10) || 0, miss.length, 10);
  if (n <= 0) return;
  const idxs = miss.slice(0, n);
  me.web = { busy: true, idxs };
  toast(`${n}문제의 답을 인터넷에서 찾는 중이에요. 그동안 계속 풀어도 돼요`, 3500);
  if (qz === me && quizShown()) renderQuiz();
  let updated = null, err = null;
  try {
    const res = await api("/api/quiz/websolve", { method: "POST", stream: true, body: JSON.stringify({ id: me.id, idxs }) });
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).error; } catch {} throw new Error(m); }
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const ev = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1);
        if (ev.type === "websolve") updated = ev.updated;
        else if (ev.type === "error") err = ev.message;
      }
    }
  } catch (e) { err = e.message; }
  me.web = null;
  const got = Object.entries(updated || {});
  for (const [k, u] of got) {
    const q = me.qs[+k]; if (!q) continue;
    const before = q.answer_index;
    Object.assign(q, u);
    if (q.type === "mcq" && q.user != null && q.verdict && before !== q.answer_index) {  // 이미 푼 객관식인데 정답이 바뀌었으면 다시 채점
      q.verdict = q.user === q.answer_index ? "correct" : "wrong"; q.rechecked = true;
    }
  }
  if (got.length) saveQuiz(me);
  const web = got.filter(([, u]) => u.basis === "인터넷").length;
  toast(got.length ? `${got.length}문제의 답을 다시 찾았어요${web ? ` (🌐 인터넷 참고 ${web}문제)` : " (강의자료에서 찾음)"}` : `인터넷에서 답을 찾지 못했어요${err ? ": " + err : ""}`, 4000);
  if (qz === me && quizShown()) renderQuiz();
}
// 해설 위에 붙는 답의 근거 배지
function basisBadge(q) {
  const m = { "해설": ["ok", "✅ 해설 기준"], "자료": ["doc", "📄 강의자료로 풀었어요"], "인터넷": ["web", "🌐 인터넷 참고 — 강의자료에는 없는 내용"], "근거 없음": ["warn", "⚠ 강의자료에서 근거를 찾지 못했어요"] }[q.basis];
  if (!m) return "";
  const links = (q.sources || []).filter(u => /^https?:\/\//.test(u)).map(u => {
    let host = u; try { host = new URL(u).hostname.replace(/^www\./, ""); } catch {}
    return `<a href="${attr(u)}" target="_blank" rel="noopener noreferrer">${esc(host)}</a>`;
  }).join("");
  return `<div class="basis ${m[0]}">${m[1]}${q.unsure ? " · ⚠ 검토 필요" : ""}${q.rechecked ? " · 정답이 바뀌어 다시 채점했어요" : ""}${links ? `<span class="links">${links}</span>` : ""}</div>`;
}

function qHeader(q) {
  return `<div class="tags">${qz.retry ? '<span class="tag again">다시 풀기</span>' : ""}
    <span class="tag">${q.type === "mcq" ? "객관식" : "서술형"}</span>${q.topic ? `<span class="tag">${esc(q.topic)}</span>` : ""}
    <span class="tag">${esc(qz.cfg.level)}</span>${qz.styleUsed ? '<span class="tag style">시험 스타일</span>' : ""}</div><div class="q-text bubble md">${md(q.question)}</div>`;
}
function renderQuiz() {
  const stage = $("#qzStage"), actions = $("#qzActions");
  const total = qz.qs.length, answered = qz.qs.filter(q => q.verdict).length;
  $("#qzBar").style.width = total ? `${(answered / total) * 100}%` : "0";
  $("#qzLeft").textContent = total && qz.phase !== "done" ? `${qz.idx + 1} / ${total}` : "";
  // 다 풀었으면(결과 화면·결과에서 해설 보기) 진행 바는 숨긴다
  $("#qzProg").style.visibility = qz.phase === "done" || qz.peek ? "hidden" : "";
  actions.hidden = false;

  if (qz.phase === "gen" || qz.phase === "error") {
    const c = qz.cfg;
    stage.innerHTML = qz.phase === "gen"
      ? `<div class="sheet wait"><div class="spin"></div><h3>문제 만드는 중</h3>
          <p>${esc(c.subject)}의 ${esc(c.scope || "전체 범위")}에서 ${c.n}문제를 ${esc(c.level)} 난이도로 만들고 있어요.<br>보통 30초에서 1분 반쯤 걸려요.</p>
          <div class="tools">${qz.tools.slice(-8).map(t => `<span class="tool">${esc(t)}</span>`).join("")}</div></div>`
      : `<div class="sheet wait"><h3>문제를 만들지 못했어요</h3><div class="err" style="text-align:left">${esc(qz.err)}</div></div>`;
    actions.innerHTML = qz.phase === "gen"
      ? `<div class="row"><button class="btn" id="qzCancel">취소</button></div>`
      : `<div class="row"><button class="btn" id="qzCancel">닫기</button><button class="btn primary" id="qzRetryGen">다시 만들기</button></div>`;
    $("#qzCancel").onclick = () => {  // 취소·닫기 → 퀴즈 기록 목록으로
      if (qz.phase === "gen") api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "quiz" }) }).catch(() => {});
      qz = null; showQuizList();
    };
    const r = $("#qzRetryGen"); if (r) r.onclick = () => startQuiz(qz.cfg);
    return;
  }
  if (qz.phase === "done") return renderQuizDone();

  const q = qz.qs[qz.idx];
  let body = qHeader(q);
  const fb = qz.phase === "feedback";
  if (q.type === "mcq") {
    body += `<div class="choices">${q.choices.map((c, i) => `<button class="choice${fb && i === q.answer_index ? " right" : ""}${fb && i === q.user ? " picked" : ""}" data-i="${i}" ${fb ? "disabled" : ""}>
      <span class="k">${KEYS[i]}</span><span class="t bubble md">${md(c)}</span></button>`).join("")}</div>`;
  } else if (!fb) {
    body += `<textarea class="q-input" id="qzAns" placeholder="답을 적어보세요. 핵심 키워드만 짧게 써도 돼요." ${qz.phase === "grading" ? "disabled" : ""}>${esc(q.draft || "")}</textarea>`;
    if (qz.phase === "grading") body += `<div class="typing" style="margin-top:12px">채점하는 중</div>`;
    if (q.gradeErr) body += `<div class="err">${esc(q.gradeErr)}</div>`;
  } else {
    body += `<div class="part"><b>내 답</b>${q.user ? esc(q.user).replace(/\n/g, "<br>") : '<span style="color:var(--muted)">모르겠다고 했어요</span>'}</div>`;
  }
  if (fb) {
    const [ic, label] = VERDICT[q.verdict];
    body += `<div class="verdict ${q.verdict}"><span class="mark">${ic}</span>${label}${q.overridden ? "<small>직접 정답으로 바꿨어요</small>" : ""}</div>`;
    if (q.feedback) body += `<div class="fb bubble md">${md(q.feedback)}</div>`;
    if (q.missing?.length && q.verdict !== "correct") body += `<div class="miss">${q.missing.map(m => `<span>${esc(m)}</span>`).join("")}</div>`;
    if (q.type === "short") body += `<div class="part model"><b>모범답안</b><div class="bubble md">${md(q.answer)}</div></div>`;
    const looking = qz.web?.busy && qz.web.idxs.includes(qz.idx) ? '<div class="basis web">🌐 인터넷에서 이 문제의 답을 찾는 중이에요 — 끝나면 해설이 바뀌어요</div>' : "";
    body += `<div class="part"><b>해설</b>${looking || basisBadge(q)}<div class="bubble md">${md(q.explanation)}</div></div>
      <div class="src cite-src">출처 ${linkCites(esc(q.source))}</div>`;
  }
  stage.innerHTML = `<div class="sheet">${body}</div>`;

  if (qz.phase === "answer" && q.type === "mcq") {
    stage.querySelectorAll(".choice").forEach(b => b.onclick = () => answerMcq(+b.dataset.i));
    actions.innerHTML = `<div class="row"><span class="grow">키보드 1~4나 A~D로 고를 수 있어요</span><button class="btn" id="qzIdk">모르겠어요</button></div>`;
  } else if (qz.phase === "answer" || qz.phase === "grading") {
    const ta = $("#qzAns");
    ta.oninput = () => { q.draft = ta.value; };
    ta.onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.isComposing) { e.preventDefault(); submitShort(); } };
    if (qz.phase === "answer") setTimeout(() => ta.focus(), 0);
    actions.innerHTML = `<div class="row">${q.gradeErr ? '<span class="grow">채점이 안 되면 모범답안과 비교해서 직접 정할 수 있어요</span><button class="btn" id="qzSelfOk">맞았어요</button><button class="btn" id="qzSelfNo">틀렸어요</button>' : ""}
      <button class="btn" id="qzIdk" ${qz.phase === "grading" ? "disabled" : ""}>모르겠어요</button>
      <button class="btn primary" id="qzSubmit" ${qz.phase === "grading" ? "disabled" : ""}>채점하기<kbd>Ctrl+Enter</kbd></button></div>`;
    $("#qzSubmit").onclick = submitShort;
    const ok = $("#qzSelfOk"); if (ok) { ok.onclick = () => finishAnswer({ verdict: "correct", user: q.draft || "", feedback: "", missing: [], overridden: true }); $("#qzSelfNo").onclick = () => finishAnswer({ verdict: "wrong", user: q.draft || "", feedback: "", missing: [] }); }
  } else {
    const last = qz.idx === qz.qs.length - 1 || qz.peek;
    actions.innerHTML = `<div class="row">${q.verdict !== "correct" && !qz.peek ? '<button class="btn ghost" id="qzOverride" title="채점이 틀렸다고 생각되면 눌러요">정답으로 바꾸기</button>' : ""}
      <button class="btn primary" id="qzNext">${qz.peek ? "결과로 돌아가기" : last ? "결과 보기" : "다음 문제"}<kbd>Enter</kbd></button></div>`;
    $("#qzNext").onclick = nextQuestion;
    const o = $("#qzOverride"); if (o) o.onclick = () => { q.verdict = "correct"; q.overridden = true; saveQuiz(); renderQuiz(); };
  }
  const idk = $("#qzIdk"); if (idk) idk.onclick = () => finishAnswer({ verdict: "wrong", user: q.type === "mcq" ? -1 : "", feedback: "", missing: [] });
}

function finishAnswer(patch) {
  Object.assign(qz.qs[qz.idx], patch, { gradeErr: null });
  qz.phase = "feedback"; saveQuiz(); renderQuiz(); $("#qzStage").scrollTop = 0;
}
function answerMcq(i) {
  if (qz?.phase !== "answer") return;
  const q = qz.qs[qz.idx];
  finishAnswer({ user: i, verdict: i === q.answer_index ? "correct" : "wrong", feedback: "", missing: [] });
}
async function submitShort() {
  const q = qz?.qs[qz.idx];
  if (!q || qz.phase !== "answer") return;
  const text = (q.draft || "").trim();
  if (!text) return toast("답을 적거나 '모르겠어요'를 눌러주세요");
  qz.phase = "grading"; q.gradeErr = null; renderQuiz();
  const me = qz;
  try {
    const r = await (await api("/api/quiz/grade", { method: "POST", body: JSON.stringify({ question: q, user_answer: text }) })).json();
    if (qz !== me) return;
    finishAnswer({ user: text, verdict: r.verdict, feedback: r.feedback, missing: r.missing || [] });
  } catch (e) {
    if (qz !== me) return;
    q.gradeErr = e.message; qz.phase = "answer"; renderQuiz();
  }
}
function nextQuestion() {
  if (qz?.phase !== "feedback") return;
  if (qz.peek) { qz.peek = false; qz.phase = "done"; return renderQuiz(); } // 결과 화면에서 해설 보던 중
  if (qz.idx < qz.qs.length - 1) { qz.idx++; qz.phase = "answer"; saveQuiz(); renderQuiz(); $("#qzStage").scrollTop = 0; return; }
  qz.phase = "done"; renderQuiz(); saveWrongCards();
}
async function saveWrongCards() {
  const me = qz;
  if (me.saved || me.retry) return saveQuiz(me);
  const wrong = me.qs.filter(q => q.verdict !== "correct");
  me.saved = true;
  if (!wrong.length) return saveQuiz(me);
  const items = wrong.map(q => ({
    topic: q.topic, source: q.source,
    question: q.type === "mcq" ? `${q.question}\n\n${q.choices.map((c, i) => `${KEYS[i]}. ${c}`).join("\n")}` : q.question,
    answer: `${q.type === "mcq" ? `**${KEYS[q.answer_index]}. ${q.answer}**` : q.answer}\n\n${q.explanation}`,
  }));
  try {
    await api("/api/quiz/save", { method: "POST", body: JSON.stringify({ subject: me.cfg.subject, items }) });
    me.savedCount = items.length;
  } catch (e) { me.saveErr = e.message; }
  saveQuiz(me);
  if (qz === me) renderQuiz();
  loadState();
}
function renderQuizDone() {
  const qs = qz.qs, n = qs.length;
  const cnt = v => qs.filter(q => q.verdict === v).length;
  const score = Math.round(((cnt("correct") + cnt("partial") * 0.5) / n) * 100);
  const weak = [...new Set(qs.filter(q => q.verdict !== "correct").map(q => q.topic).filter(Boolean))];
  const head = cnt("correct") === n ? "모두 맞혔어요" : `${n}문제 중 ${cnt("correct")}문제를 맞혔어요`;
  const saveMsg = qz.retry ? "다시 풀기라서 복습 카드는 새로 만들지 않았어요."
    : qz.saveErr ? `복습 카드를 저장하지 못했어요: ${esc(qz.saveErr)}`
    : cnt("correct") === n ? ""
    : qz.savedCount ? `틀린 문제 ${qz.savedCount}개를 복습 카드로 저장했어요. 오늘부터 복습에 나와요.` : "복습 카드를 저장하는 중…";
  $("#qzStage").innerHTML = `<div class="result">
    <div class="score"><b>${score}</b>점</div>
    <h2>${head}</h2>
    <p>${meta([qz.cfg.subject, qz.cfg.scope || "전체 범위", qz.cfg.level + " 난이도"])}</p>
    ${cnt("partial") ? `<p class="note" style="margin-top:6px">부분 정답 ${cnt("partial")}개는 절반 점수로 계산했어요.</p>` : ""}
    <div class="marks">${qs.map((q, i) => `<button class="mark-row" data-i="${i}" title="눌러서 해설 다시 보기"><span class="ic ${q.verdict}">${VERDICT[q.verdict][0]}</span>
      <span class="q bubble md">${i + 1}. ${md(q.question.split("\n")[0])}</span><span class="tp">${esc(q.topic || "")}</span></button>`).join("")}</div>
    ${weak.length ? `<div class="weak"><b>틀린 주제</b>${weak.map(esc).join(", ")}</div>` : ""}
    ${saveMsg ? `<p class="note">${saveMsg}</p>` : ""}
    <div class="row">
      ${weak.length ? `<button class="btn primary" id="qzRetry">${icon("review", 16)}틀린 문제 다시 풀기</button>` : ""}
      ${weak.length ? `<button class="btn" id="qzWeak">${icon("target", 16)}틀린 주제 정리</button>` : ""}
      <button class="btn" id="qzNew">${icon("quiz", 16)}새 퀴즈</button>
      <button class="btn ghost" id="qzBack">퀴즈 기록</button></div></div>`;
  $("#qzActions").innerHTML = ""; $("#qzActions").hidden = true;
  $("#qzStage").querySelectorAll(".mark-row").forEach(b => b.onclick = () => { qz.idx = +b.dataset.i; qz.phase = "feedback"; qz.peek = true; renderQuiz(); $("#qzStage").scrollTop = 0; });
  $("#qzBack").onclick = showQuizList;
  $("#qzNew").onclick = openQuizDialog;
  const rt = $("#qzRetry"); if (rt) rt.onclick = () => {
    const again = qz.qs.filter(q => q.verdict !== "correct").map(q => ({ ...q, user: null, verdict: null, feedback: "", missing: [], draft: "", overridden: false }));
    qz = { ...qz, qs: again, idx: 0, phase: "answer", retry: true, id: null, title: null, peek: false };  // 다시 풀기는 따로 기록
    saveQuiz(); renderQuiz();
  };
  const wk = $("#qzWeak"); if (wk) wk.onclick = () => {
    const s = qz.cfg.subject;
    send(`[현재 과목: ${s}]\n방금 퀴즈에서 틀린 주제: ${weak.join(", ")}\n이 주제들을 강의자료 기반으로 다시 정리해줘. 내가 헷갈릴 만한 포인트 위주로.`, `틀린 주제 정리: ${weak.join(", ")}`);
  };
}

document.addEventListener("keydown", e => {
  if (!quizShown() || e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
  if (document.querySelector("dialog[open]")) return;
  if (e.key === "Escape") { e.preventDefault(); return exitQuiz(); }
  if (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
  const q = qz.qs[qz.idx];
  if (qz.phase === "answer" && q?.type === "mcq") {
    const i = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
    if (i >= 0 && e.key.length === 1) { e.preventDefault(); answerMcq(i); }
  } else if (qz.phase === "feedback" && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); nextQuestion(); }
});
$("#qzExit").onclick = () => ql ? closeQuiz() : qz?.phase === "gen" ? showQuizList() : exitQuiz();
document.addEventListener("keydown", e => {  // 퀴즈 기록 목록에서 Esc = 닫기
  if (!ql || $("#quizv").hidden || e.isComposing || document.querySelector("dialog[open]")) return;
  if (e.key === "Escape") { e.preventDefault(); closeQuiz(); }
});
