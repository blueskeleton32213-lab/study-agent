// 대화 기록
/* ── 대화 기록: 대화마다 서버(data/chats)에 저장, 다시 열어 이어가기·삭제 ── */
let chatId = store.get("chatId", null);
let hv = null; // { chats, q }
async function saveChat() {
  if (!history.length) return;
  try {
    const r = await (await api("/api/chats/save", { method: "POST", body: JSON.stringify({ id: chatId, subject: current, session_id: sessionId, messages: history }) })).json();
    chatId = r.id; store.set("chatId", chatId);
  } catch (e) { toast("대화를 기록하지 못했어요: " + e.message); }
}
async function openHistory() {
  if (pv) closePlan();
  if (rv || rl) closeReview();
  if (qz || ql) closeQuiz();
  if (st) closeStudio();
  if (rv || quizShown() || studioShown()) return;
  hv = { chats: [], q: "", subj: current ?? "", kind: hvKind };  // subj: "" = 전체, null = 과목 없음 / kind: chats(질문하기) · asks(질문 창)
  $("#hvKind").querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.k === hv.kind));
  $("#hvSearch").value = "";
  $("main").classList.add("histing"); $("#historyv").hidden = false;
  $("#hvExit").innerHTML = icon("close");
  $("#hvStage").innerHTML = '<div class="st-wrap"><div class="typing">불러오는 중</div></div>';
  await loadChats();
  $("#hvSearch").focus();
}
function closeHistory() { hv = null; $("main").classList.remove("histing"); $("#historyv").hidden = true; }
let hvKind = "chats";  // 마지막으로 본 탭 (다시 열 때 그대로)
$("#hvKind").querySelectorAll("button").forEach(b => b.onclick = () => {
  if (!hv || hv.kind === b.dataset.k) return;
  hv.kind = hvKind = b.dataset.k; hv.subj = current ?? "";
  $("#hvKind").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
  loadChats();
});
async function loadChats() {
  if (!hv) return;
  try { hv.chats = (await (await api(`/api/${hv.kind}`)).json()).chats; }
  catch (e) { hv.chats = []; toast(e.message); }
  renderChats();
}
function chatGroup(updated) {
  const d = new Date((updated || "").replace(" ", "T")), now = new Date();
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  return diff <= 0 ? "오늘" : diff === 1 ? "어제" : diff < 7 ? "지난 7일" : diff < 31 ? "지난 한 달" : "그 이전";
}
function chatWhen(updated) {
  const d = new Date((updated || "").replace(" ", "T")), g = chatGroup(updated);
  const hm = d.toTimeString().slice(0, 5);
  return g === "오늘" || g === "어제" ? hm : `${d.getMonth() + 1}월 ${d.getDate()}일 ${hm}`;
}
function renderChats() {
  if (!hv) return;
  const q = hv.q.trim().toLowerCase();
  // 과목 칩: 대화가 있는 과목만, 사이드바 순서대로 (삭제된 과목·과목 없음은 뒤에)
  const count = new Map();
  for (const c of hv.chats) count.set(c.subject ?? null, (count.get(c.subject ?? null) || 0) + 1);
  const order = state.subjects.map(s => s.name);
  const subs = [...count.keys()].sort((a, b) => {
    const ia = a === null ? 1e9 : order.includes(a) ? order.indexOf(a) : 1e6, ib = b === null ? 1e9 : order.includes(b) ? order.indexOf(b) : 1e6;
    return ia - ib || String(a).localeCompare(String(b), "ko");
  });
  if (hv.subj !== "" && !count.has(hv.subj)) hv.subj = "";
  const chips = hv.chats.length ? `<div class="chips" role="group" aria-label="과목으로 거르기">
      <button class="chip-btn${hv.subj === "" ? " on" : ""}" data-s="">전체<span class="c">${hv.chats.length}</span></button>
      ${subs.map((s, i) => `<button class="chip-btn${hv.subj === s ? " on" : ""}" data-k="${i}" title="${esc(s ?? "과목 정보가 없는 대화")}">${esc(s ?? "과목 없음")}${s !== null && !order.includes(s) ? " (삭제됨)" : ""}<span class="c">${count.get(s)}</span></button>`).join("")}
    </div>` : "";
  const list = hv.chats.filter(c => (hv.subj === "" || (c.subject ?? null) === hv.subj) &&
    (!q || c.title.toLowerCase().includes(q) || (c.search || "").toLowerCase().includes(q)));
  const groups = new Map();
  for (const c of list) { const g = chatGroup(c.updated); if (!groups.has(g)) groups.set(g, []); groups.get(g).push(c); }
  const where = hv.subj === "" ? "" : `${hv.subj ?? "과목 없음"}에서 `;
  $("#hvStage").innerHTML = `<div class="st-wrap">${chips}${!hv.chats.length
      ? (hv.kind === "asks" ? '<div class="blank">아직 저장된 질문 창 대화가 없어요. 퀴즈·정리 자료·답변에서 문장을 드래그하고 「이 부분 물어보기」로 물으면 자동으로 기록돼요.</div>'
                             : '<div class="blank">아직 저장된 대화가 없어요. 질문하기에서 대화를 시작하면 자동으로 기록돼요.</div>')
      : !list.length ? `<div class="blank">${q ? `${esc(where)}"${esc(hv.q)}"에 맞는 대화가 없어요.` : `${esc(where)}나눈 대화가 없어요.`}</div>`
      : [...groups].map(([g, cs]) => `<div class="chat-group"><div class="st-h">${g}</div><div class="chat-list">${cs.map(c => `
        <div class="chat-row${c.id === (hv.kind === "asks" ? aw.id : chatId) ? " current" : ""}" data-id="${c.id}" role="button" tabindex="0" title="${hv.kind === "asks" ? "눌러서 질문 창에서 이어가요" : "눌러서 이 대화를 열어요"}">
          <span class="ic">${icon(hv.kind === "asks" ? "ask" : "chat")}</span>
          <span class="tx"><b>${esc(c.title)}</b>${meta([c.subject, c.scope, `메시지 ${c.count}개`])}</span>
          <span class="when">${esc(chatWhen(c.updated))}</span>
          <span class="ops"><button class="icon-btn ren" title="제목 바꾸기" aria-label="제목 바꾸기">${icon("edit", 16)}</button><button class="icon-btn del" title="삭제" aria-label="삭제">${icon("trash", 16)}</button></span>
        </div>`).join("")}</div></div>`).join("")}</div>`;
  $("#hvStage").querySelectorAll(".chip-btn").forEach(b => b.onclick = () => {
    hv.subj = b.dataset.s === "" ? "" : subs[+b.dataset.k]; renderChats();
  });
  $("#hvStage").querySelectorAll(".chat-row").forEach(row => {
    const id = row.dataset.id;
    const open = () => hv.kind === "asks" ? openAskRecord(id) : openChat(id);
    row.onclick = open;
    row.onkeydown = e => { if (e.key === "Enter" && e.target === row) open(); };
    row.querySelector(".del").onclick = e => { e.stopPropagation(); deleteChat(id); };
    row.querySelector(".ren").onclick = e => { e.stopPropagation(); renameChat(id); };
  });
}
$("#hvSearch").oninput = e => { if (hv) { hv.q = e.target.value; renderChats(); } };
$("#hvExit").onclick = closeHistory;
async function openChat(id) {
  if (busy) return toast("답변이 끝난 뒤에 열 수 있어요");
  let rec;
  try { rec = await (await api(`/api/chats/get?id=${id}`)).json(); } catch (e) { return toast(e.message); }
  history = rec.messages || []; sessionId = rec.session_id || null; chatId = rec.id;
  store.set("history", history.slice(-200)); store.set("session", sessionId); store.set("chatId", chatId);
  if (rec.subject && state.subjects.some(s => s.name === rec.subject)) setSubject(rec.subject);
  closeHistory(); renderHistory(); $("#input").focus();
}
async function deleteChat(id) {
  const c = hv?.chats.find(x => x.id === id);
  if (!await ask({ title: "대화 기록을 삭제할까요?", desc: `"${c?.title || "이 대화"}" 기록을 컴퓨터 휴지통으로 옮겨요. 휴지통에서 복원할 수 있어요.`, ok: "삭제", danger: true })) return;
  try { await api(`/api/${hv.kind}/delete`, { method: "POST", body: JSON.stringify({ id }) }); } catch (e) { return toast(e.message); }
  if (hv.kind === "asks") { if (id === aw.id) aw.id = null; }  // 열려 있는 질문 창은 그대로, 다음 답부터 새 기록으로
  else if (id === chatId) {  // 지금 보고 있던 대화를 지웠으면 새 대화로
    history = []; sessionId = null; chatId = null;
    store.set("history", []); store.set("session", null); store.set("chatId", null); renderHistory();
  }
  toast("대화 기록을 삭제했어요");
  loadChats();
}
async function renameChat(id) {
  const c = hv?.chats.find(x => x.id === id);
  const title = await ask({ title: "대화 제목 바꾸기", label: "제목", value: c?.title || "", ok: "바꾸기" });
  if (!title) return;
  try { await api(`/api/${hv.kind}/rename`, { method: "POST", body: JSON.stringify({ id, title }) }); } catch (e) { return toast(e.message); }
  loadChats();
}
document.addEventListener("keydown", e => {
  if (!hv || e.isComposing || document.querySelector("dialog[open]")) return;
  if (e.key === "Escape" && document.activeElement?.id !== "hvSearch") { e.preventDefault(); closeHistory(); }
  else if (e.key === "Escape") { e.preventDefault(); e.target.blur(); }
});
if (history.length && !chatId) saveChat();  // 예전부터 브라우저에 남아 있던 대화를 첫 기록으로 옮겨둔다
