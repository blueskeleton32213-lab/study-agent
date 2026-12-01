// 입력창·드래그 출처 팝업·질문 창
/* ── 입력창 ── */
const input = $("#input");
input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 200) + "px"; });
input.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
});
// 토큰 절약: 이어서 물으면 지금까지의 대화가 매번 통째로 다시 들어간다.
// 과목이 바뀌었거나 대화가 길어지면 보내기 전에 새 대화를 권한다 ("이어서 묻기"를 고르면 그 대화에선 10번 뒤에 다시)
const LONG_CHAT = 10;
let nudge = { sid: null, at: LONG_CHAT, subj: null };
async function suggestNewChat() {
  if (!sessionId || !current) return true;
  if (nudge.sid !== sessionId) nudge = { sid: sessionId, at: LONG_CHAT, subj: null };
  const users = history.filter(h => h.role === "user");
  const prevSubj = [...users].reverse().find(h => h.subj)?.subj;
  const reason = prevSubj && prevSubj !== current && nudge.subj !== current ? `과목이 바뀌었어요 (${prevSubj} → ${current}).`
    : users.length >= nudge.at ? `한 대화에서 ${users.length}번 물었어요.` : "";
  if (!reason) return true;
  const r = await ask({ title: "새 대화로 시작할까요?", ok: "새 대화로", cancel: "이어서 묻기",
    desc: `${reason} 이어서 물으면 앞의 대화와 읽은 자료가 매번 다시 들어가서 토큰을 많이 써요. 지금 대화는 대화 기록에 그대로 남아요.` });
  if (r === null) return false;  // Esc: 보내지 않고 입력한 글은 그대로
  if (r) { history = []; sessionId = null; chatId = null; store.set("history", []); store.set("session", null); store.set("chatId", null); renderHistory(); }
  else { nudge.at = users.length + LONG_CHAT; nudge.subj = current; }
  return true;
}
async function submit() {
  if (busy) return;
  const v = input.value.trim(); if (!v) return;
  if (!v.startsWith("/") && !(await suggestNewChat())) return;
  input.value = ""; input.style.height = "auto";
  if (!v.startsWith("/") && ICLASS_RE.test(v)) {  // 말한 과목이 있으면 그 과목만, 없으면 전부
    const named = state.subjects.map(s => s.name).filter(n => v.includes(n));
    return iclassSync(named, v);
  }
  const msg = current && !v.startsWith("/") ? `[현재 과목: ${current}]\n${v}` : v;
  // 과목을 고른 일반 질문이면 앱이 근거 쪽을 미리 찾는다 (have: 이 대화에서 이미 붙인 쪽)
  const ground = current && !v.startsWith("/") ? { subject: current, question: v, have: history.flatMap(h => h.ground || []) } : undefined;
  send(msg, v, ground);
}
$("#sendBtn").onclick = () => busy ? api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "chat" }) }) : submit();

setInterval(() => api("/api/ping").catch(() => {}), 30000);
document.addEventListener("click", e => {
  const a = e.target.closest("a.cite, a.fig-open"); if (!a) return;
  e.preventDefault();
  if (document.activeElement && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) document.activeElement.blur(); // 바로 ←/→로 넘길 수 있게
  document.querySelectorAll("a.cite.on").forEach(x => x.classList.remove("on")); a.classList.add("on");
  openViewer(a.dataset.name, a.dataset.page, a.dataset.hint);
});
document.addEventListener("keydown", e => {
  if ($("#viewer").hidden || e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
  if (e.target.closest?.("#askWin")) return;  // 질문 창에서 누른 키(Esc·←→)는 질문 창 몫
  if (e.key === "Escape" && !document.querySelector("dialog[open]")) {  // 복습 중이어도 패널부터 닫기 (영역 질문 중이면 그것만 끄기)
    e.preventDefault(); e.stopImmediatePropagation();
    return vwSel ? setVwSel(false) : closeViewer();
  }
  if (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;  // 입력 중엔 ←/→ 양보
  if (e.key === "+" || e.key === "=") { e.preventDefault(); return stepVwZoom(1); }
  if (e.key === "-") { e.preventDefault(); return stepVwZoom(-1); }
  if (e.key === "0") { e.preventDefault(); return setVwZoom("width"); }
  if (e.key === "9") { e.preventDefault(); return setVwZoom("page"); }
  if ((e.key === "q" || e.key === "Q") && vw?.info.kind === "pdf") { e.preventDefault(); return setVwSel(!vwSel); }
  if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); stepViewer(-1); }
  else if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); stepViewer(1); }
}, true);
$("#vwClose").onclick = closeViewer;
$("#vwShade").onclick = closeViewer;
$("#vwMode").onclick = () => { vwBig = !vwBig; store.set("vwBig", vwBig); applyVwMode(); };
$("#vwIn").onclick = () => stepVwZoom(1);
$("#vwOut").onclick = () => stepVwZoom(-1);
$("#vwZ").onclick = () => setVwZoom(vwZoom === "width" ? "page" : "width");
$("#vwFitW").onclick = () => setVwZoom("width");
$("#vwFitP").onclick = () => setVwZoom("page");
$("#vwBody").addEventListener("wheel", e => { if (e.ctrlKey) { e.preventDefault(); stepVwZoom(e.deltaY < 0 ? 1 : -1, { x: e.clientX, y: e.clientY }); } }, { passive: false });
$("#vwPrev").onclick = () => stepViewer(-1);
$("#vwNext").onclick = () => stepViewer(1);
$("#vwOpen").onclick = () => vw && api(`/api/open-file?path=${encodeURIComponent(vw.info.path)}`, { method: "POST" }).catch(e => toast(e.message));

/* 출처는 평소엔 숨기고 문장을 드래그하면 팝업으로 (예전 '출처 표시' 버튼은 11/29에 뺌, 켜 두었던 설정도 지움) */
store.set("citesOn", false);

/* ── 문장을 드래그하면 그 부분이 참조한 출처를 팝업으로, 누르면 바로 원본으로 ── */
const CITE_SCOPE = "#msgs .msg.bot, #stStage, #qzStage, #rvStage, #askWin .aw-bot";
const CITE_BLOCK = "p, li, td, th, h1, h2, h3, h4, h5, h6, blockquote, pre, .q-text, .choice, .src";
const elOf = n => n?.nodeType === 1 ? n : n?.parentElement;
// 드래그한 글: 화면에 그려진 수식(KaTeX)은 글자가 한 자씩 쪼개져 두 번 들어가므로 원래 LaTeX($...$)로 바꿔 읽는다
function rangeText(range) {
  const root = elOf(range.commonAncestorContainer);
  if (!root?.querySelector(".katex") && !root?.closest(".katex")) return range.toString();
  const done = new Set(); let out = "";
  const w = document.createTreeWalker(root.closest(".katex-display, .katex") || root, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    if (!range.intersectsNode(n)) continue;
    const k = n.parentElement.closest(".katex");
    if (!k) { out += n.data.slice(n === range.startContainer ? range.startOffset : 0, n === range.endContainer ? range.endOffset : undefined); continue; }
    if (done.has(k)) continue;
    done.add(k);
    const tex = k.querySelector("annotation")?.textContent;
    out += tex ? (k.closest(".katex-display") ? `$$${tex}$$` : `$${tex}$`) : k.textContent;
  }
  return out;
}
const elText = el => { const r = document.createRange(); r.selectNodeContents(el); return rangeText(r); };
function citesForRange(range, scope) {
  const all = [...scope.querySelectorAll("a.cite")];
  const found = new Set(all.filter(a => range.intersectsNode(a)));  // 선택 안에 들어 있는 출처
  const blocks = new Set([...scope.querySelectorAll(CITE_BLOCK)].filter(b => range.intersectsNode(b)));
  for (const n of [range.startContainer, range.endContainer]) { const b = elOf(n)?.closest(CITE_BLOCK); if (b && scope.contains(b)) blocks.add(b); }
  for (const b of blocks) {
    const own = all.filter(a => a.closest(CITE_BLOCK) === b);
    if (!own.length && /^T[DH]$/.test(b.tagName)) { b.closest("tr")?.querySelectorAll("a.cite").forEach(a => found.add(a)); continue; } // 표: 같은 행의 출처 칸
    // 출처는 문장 끝에 붙으므로, 선택이 끝난 뒤 같은 문단에서 처음 나오는 출처 묶음이 그 문장의 출처
    const after = own.find(a => range.comparePoint(a, 0) > 0);
    if (after) (after.closest(".cites")?.querySelectorAll("a.cite") ?? [after]).forEach(a => found.add(a));
  }
  if (!found.size) {  // 퀴즈·복습 문제: 문제 아래 "출처" 줄
    for (let e = elOf(range.commonAncestorContainer); e && scope.contains(e); e = e.parentElement) {
      const s = e.querySelectorAll(".src a.cite"); if (s.length) { s.forEach(a => found.add(a)); break; }
    }
  }
  const seen = new Set();
  return all.filter(a => found.has(a)).filter(a => { const k = `${a.dataset.name}|${a.dataset.page}|${a.dataset.hint}`; return !seen.has(k) && seen.add(k); });
}
const citePop = $("#citePop");
function hideCitePop() { citePop.hidden = true; }
function showCitePop() {
  const sel = getSelection();
  if (!sel.rangeCount || sel.isCollapsed || !sel.toString().trim()) return hideCitePop();
  const range = sel.getRangeAt(0);
  if (vw && elOf(range.commonAncestorContainer)?.closest("#viewer .vw-text")) return showViewerAskPop(range, sel.toString());
  const scope = elOf(range.commonAncestorContainer)?.closest(CITE_SCOPE);
  if (!scope || elOf(range.commonAncestorContainer).closest("#viewer, input, textarea")) return hideCitePop();
  const cites = citesForRange(range, scope);
  citePop.innerHTML = cites.length
    ? `<div class="cp-h">이 부분이 참조한 강의자료 · 눌러서 원본 보기</div>` +
      cites.map((a, i) => `<button class="cp-item" data-i="${i}">${esc(a.dataset.full || a.textContent)}</button>`).join("")
    : `<div class="cp-none">이 부분엔 출처가 달려 있지 않아요. 강의자료에 없는 보충 설명일 수 있어요.</div>`;
  citePop.insertAdjacentHTML("beforeend", `<button class="cp-ask">${icon("ask")}이 부분 물어보기</button>`);
  const picked = askPick(range, scope, rangeText(range), cites);
  citePop.querySelector(".cp-ask").onclick = () => { hideCitePop(); getSelection().removeAllRanges(); openAsk(picked); };
  citePop.querySelectorAll(".cp-item").forEach(btn => btn.onclick = () => {
    const a = cites[+btn.dataset.i];
    document.querySelectorAll("a.cite.on").forEach(x => x.classList.remove("on")); a.classList.add("on");
    hideCitePop(); openViewer(a.dataset.name, a.dataset.page, a.dataset.hint);
  });
  placeCitePop(range);
}
function placeCitePop(range) {
  citePop.hidden = false;
  const rects = range.getClientRects(), r = rects[rects.length - 1] || range.getBoundingClientRect();
  const w = citePop.offsetWidth, h = citePop.offsetHeight;
  const left = Math.min(Math.max(16, r.right - w / 2), innerWidth - w - 16);
  const top = r.bottom + 8 + h > innerHeight - 8 ? Math.max(8, range.getBoundingClientRect().top - h - 8) : r.bottom + 8;
  citePop.style.left = left + "px"; citePop.style.top = top + "px";
}
// 원본 보기의 PPTX·Word 글에서 드래그: 출처는 이 자료 자체라 「이 부분 물어보기」만
function showViewerAskPop(range, text) {
  const { info, page } = vw, unit = info.kind === "pptx" ? "slide" : "part";
  const picked = { text: text.trim().slice(0, 1500), where: "원본 보기", context: "", subject: info.path.split("/")[0], solving: false,
                   scope: { key: `viewer:${info.path}`, label: `원본 · ${info.name}` }, cites: [`${info.name} ${unit} ${page}`] };
  citePop.innerHTML = `<button class="cp-ask">${icon("ask")}이 부분 물어보기</button>`;
  citePop.querySelector(".cp-ask").onclick = () => { hideCitePop(); getSelection().removeAllRanges(); openAsk(picked); };
  placeCitePop(range);
}
citePop.addEventListener("mousedown", e => e.preventDefault());  // 팝업을 눌러도 선택이 풀리지 않게
document.addEventListener("mouseup", e => { if (!citePop.contains(e.target)) setTimeout(showCitePop, 0); });
document.addEventListener("keyup", e => { if (e.shiftKey && e.key.startsWith("Arrow")) showCitePop(); });
document.addEventListener("selectionchange", () => { if (getSelection().isCollapsed) hideCitePop(); });
document.addEventListener("scroll", hideCitePop, true);
// 팝업이 맨 위에 떠 있으니 Esc는 팝업만 닫는다: window 캡처 단계라 원본 보기(document 캡처)·퀴즈·복습·질문 창보다 먼저 받고 넘기지 않음
addEventListener("keydown", e => {
  if (e.key !== "Escape" || e.isComposing || citePop.hidden || document.querySelector("dialog[open]")) return;  // 확인 창이 열려 있으면 그 창이 Esc를 받게
  e.preventDefault(); e.stopImmediatePropagation(); hideCitePop();
}, true);

// F11 = 전체화면 (앱 창이면 pywebview 창 자체, 브라우저로 열었으면 Fullscreen API)
document.addEventListener("keydown", e => {
  if (e.key !== "F11") return;
  e.preventDefault();
  if (window.pywebview?.api?.toggle_fullscreen) window.pywebview.api.toggle_fullscreen();
  else if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
});

/* ── 질문 창: 드래그한 부분을 붙여서, 보던 화면(퀴즈·정리 자료)을 떠나지 않고 묻는다 ── */
// 서버의 따로 된 실행 칸(ask)을 써서 질문하기 화면의 답변과 서로 기다리지 않는다.
// 대화는 범위(scope)마다 따로: 이 퀴즈 / 이 정리 자료 / 복습 / 질문하기 답변. 다른 범위에서 드래그하면 그 범위의 대화로 바뀌고
// (보던 대화는 저장된 채 기억해 두었다가 돌아오면 이어감), AI에게도 이 범위 질문만 받게 한다 → 대화가 길게 섞이지 않아 토큰이 준다.
// subject: 이 창 대화의 과목 / id·log: data/asks에 따로 모아두는 기록 (약점 분석에도 쓰임)
// have: 앱이 이 대화에 이미 붙인 근거 쪽·그림 (같은 쪽을 다시 넣지 않고, 이어 묻기는 이 쪽에 머문다. 서버의 ground 이벤트로 받는다)
const AW_NEW = (scope = null) => ({ session: null, quote: null, busy: false, items: 0, subject: null, id: null, log: [], scope, have: [] });
let aw = AW_NEW();
const awByScope = new Map();  // 범위 key → 그 범위에서 하던 대화 (앱을 켜 둔 동안)
const awTag = o => o && (o.askKey ||= Math.random().toString(36).slice(2, 10));  // 퀴즈·복습마다 하나의 범위
const AW_WHERE = { stStage: "정리 자료", qzStage: "퀴즈", rvStage: "복습 카드", msgs: "답변", askWin: "질문 창 답변" };
const AW_CHIPS = ["쉽게 설명해줘", "예시를 들어줘", "왜 그런지 알려줘", "시험엔 어떻게 나와?"];
function askPick(range, scope, text, cites) {
  const area = scope.closest("#stStage, #qzStage, #rvStage, #msgs, #askWin");
  const where = AW_WHERE[area?.id] || "화면";
  const anc = elOf(range.commonAncestorContainer);
  const block = anc.closest(CITE_BLOCK);
  const parts = [];
  const doc = area?.querySelector("#stDoc");  // 정리 자료: 이 부분이 속한 소제목
  if (doc && block) {
    const hs = [...doc.querySelectorAll("h2, h3")].filter(h => h.compareDocumentPosition(block) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (hs.length) parts.push(`소제목: ${hs.at(-1).textContent.trim()}`);
  }
  const qt = anc.closest(".sheet")?.querySelector(".q-text");  // 퀴즈·복습: 문제 전체
  if (qt && !qt.contains(range.commonAncestorContainer)) parts.push(`문제: ${elText(qt).replace(/\s+/g, " ").trim()}`);
  const bt = block && elText(block).replace(/\s+/g, " ").trim();
  if (bt && bt !== text.replace(/\s+/g, " ").trim()) parts.push(`주변 문장: ${bt}`);
  const id = area?.id;
  // 왼쪽에서 고른 과목이 아니라, 드래그한 내용이 속한 과목을 기준으로 묻는다
  const subject = (id === "stStage" && st?.subject) || (id === "qzStage" && qz?.cfg?.subject)
    || (id === "rvStage" && rv?.queue?.[0]?.card?.subject) || (id === "msgs" && anc.closest(".msg")?.dataset.subj)
    || (id === "askWin" && aw.subject) || current;
  const sc = id === "stStage" && st?.doc ? { key: `studio:${st.doc.path}`, label: `정리 자료 · ${st.doc.title}` }
    : id === "qzStage" && qz ? { key: `quiz:${awTag(qz)}`, label: `퀴즈 · ${qz.title || `${qz.cfg.subject} ${qz.cfg.scope || "전체 범위"}`}` }
    : id === "rvStage" && rv ? { key: `review:${awTag(rv)}`, label: "복습 카드" }
    : id === "askWin" ? aw.scope
    : { key: `chat:${chatId || "new"}`, label: "질문하기 답변" };
  return { text: text.trim().slice(0, 1500), where, context: parts.join("\n").slice(0, 1200), subject, scope: sc,
           solving: id === "qzStage" && !!qz && qz.phase === "answer",
           cites: cites.map(a => a.dataset.full || a.textContent) };
}
function awScroll() { const b = $("#awBody"); b.scrollTop = b.scrollHeight; }
function awRender() {
  if (!aw.items && !aw.quote) $("#awBody").innerHTML = '<div class="aw-empty">퀴즈·정리 자료·답변에서 문장을 드래그하고<br>「이 부분 물어보기」를 누르면 여기서 물어볼 수 있어요.</div>';
  setDot($("#awDot"), aw.subject);
  $("#awSub").textContent = aw.scope?.label || (aw.quote ? `${aw.quote.where}에서` : "");
  $("#awSub").title = aw.scope ? `이 창은 ${aw.scope.label}에 대한 질문만 받아요` : "";
}
function awSwitch(next) {  // 지금 대화를 기억해 두고 next 대화를 창에 그린다
  if (aw.scope && aw.items) awByScope.set(aw.scope.key, aw);
  aw = next;
  $("#awBody").innerHTML = ""; $("#awChips").hidden = true;
  aw.log.forEach(awMsg);
}
function openAsk(picked) {
  if (picked.scope && picked.scope.key !== aw.scope?.key) {
    if (aw.busy) return toast("질문 창 답변이 끝난 뒤에 다른 화면의 내용을 물어볼 수 있어요");
    awSwitch(awByScope.get(picked.scope.key) || AW_NEW(picked.scope));
  }
  $("#askWin").hidden = false; awRestoreBox();
  if (!aw.items) $("#awBody").innerHTML = "";
  $("#awBody").querySelector(".aw-quote.pending")?.remove();  // 아직 안 보낸 인용은 새 인용으로 바꾼다
  aw.quote = picked;
  if (picked.subject) aw.subject = picked.subject;
  const q = document.createElement("div"); q.className = "aw-quote pending";
  const at = picked.where === "원본 보기" && picked.cites?.length ? ` · ${esc(picked.cites[0])}` : "";
  q.innerHTML = `<small>${esc(picked.where)}에서 고른 부분${at}</small>`;
  // 영역 질문 그림: 지금은 base64 미리보기, 보내면 저장용 그림 이름(keep)이 기록에 남아 다시 열어도 보인다
  if (picked.png) { const im = new Image(); im.className = "aw-clip"; im.src = `data:image/png;base64,${picked.png}`; im.alt = "잡은 부분"; q.append(im); }
  else q.append(picked.text);
  $("#awBody").append(q);
  $("#awChips").innerHTML = AW_CHIPS.map(c => `<button type="button">${esc(c)}</button>`).join("");
  $("#awChips").querySelectorAll("button").forEach(btn => btn.onclick = () => askSend(btn.textContent));
  $("#awChips").hidden = false;
  awRender(); awScroll(); $("#awInput").focus();
}
function closeAsk() { $("#askWin").hidden = true; }
async function saveAsk(me) {  // 답을 받을 때마다 data/asks에 저장 (질문하기 대화와 따로)
  if (!me.log.some(m => m.role === "user")) return;
  try {
    const r = await (await api("/api/asks/save", { method: "POST", body: JSON.stringify({ id: me.id, subject: me.subject || current, session_id: me.session, messages: me.log, scope: me.scope }) })).json();
    me.id = r.id;
  } catch (e) { toast("질문 창 대화를 기록하지 못했어요: " + e.message); }
}
function awMsg(m) {  // 저장된 질문 창 대화를 다시 그린다
  const body = $("#awBody");
  if (m.quote) {
    const q = document.createElement("div"); q.className = "aw-quote"; q.innerHTML = `<small>${esc(m.quote.where)}에서 고른 부분</small>`;
    if (m.quote.img) {  // 영역 질문: 저장해 둔 그림 (못 불러오면 글자로)
      const im = new Image(); im.className = "aw-clip"; im.alt = "잡은 부분"; im.src = `/api/askimg?name=${encodeURIComponent(m.quote.img)}`;
      im.onerror = () => im.replaceWith(m.quote.text); q.append(im);
    } else q.append(m.quote.text);
    body.append(q);
  }
  const d = document.createElement("div");
  if (m.role === "user") { d.className = "aw-user"; d.textContent = m.text; }
  else { d.className = "aw-bot bubble md"; d.innerHTML = md(m.text); }
  body.append(d);
}
async function openAskRecord(id) {  // 대화 기록 → 질문 창 탭에서 열면 그 대화를 질문 창에 불러와 이어간다
  if (aw.busy) return toast("질문 창 답변이 끝난 뒤에 열 수 있어요");
  let rec;
  try { rec = await (await api(`/api/asks/get?id=${id}`)).json(); } catch (e) { return toast(e.message); }
  const next = { ...AW_NEW(rec.scope || null), session: rec.session_id || null, subject: rec.subject || null, id: rec.id, log: rec.messages || [] };
  next.items = next.log.filter(m => m.role === "user").length;
  closeHistory();
  awSwitch(next);
  $("#askWin").hidden = false; awRestoreBox(); awRender(); awScroll(); $("#awInput").focus();
}
function resetAsk() {  // 「새 대화」: 지금 대화는 이미 답마다 저장돼 있다 → 같은 범위에서 빈 대화로
  if (aw.busy) api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "ask" }) });
  const had = aw.items > 0, scope = aw.scope;
  if (scope) awByScope.delete(scope.key);
  aw = AW_NEW(scope);
  $("#awBody").innerHTML = ""; $("#awChips").hidden = true; awRender(); $("#awInput").focus();
  if (had) toast("이전 대화는 대화 기록 → 질문 창에 저장했어요");
}
const askSolving = quote => quote ? quote.solving : !!(aw.scope?.key.startsWith("quiz:") && qz?.phase === "answer");
// 직전 튜터 답변 끝의 「확인 질문: …」 (없으면 ""). 「NGT」처럼 짧게 답하면 새 질문으로 읽혀
// 근거 찾기가 그 낱말로 엉뚱한 쪽을 붙이고 AI가 용어 설명을 하던 문제 → 답일 수 있다고 알리고 근거도 그 질문으로 찾는다
function lastCheckQ() {
  const bot = aw.log.at(-1);
  if (bot?.role !== "bot") return "";
  const hits = [...bot.text.matchAll(/확인\s*질문\**\s*[:：]\**\s*(.+)/g)];
  return hits.length ? hits.at(-1)[1].replace(/\*+/g, "").trim().slice(0, 300) : "";
}
function askMessage(q, check = "") {
  const quote = aw.quote, subject = quote?.subject || aw.subject || current;
  let m = subject ? `[현재 과목: ${subject}]\n` : "";
  if (aw.scope) m += `[질문 창 범위: ${aw.scope.label} — 이 범위에 대한 질문만 답한다. 관련 없는 질문이면 한 줄로 "질문하기에서 물어봐 주세요"라고만 답한다.]\n`;
  if (check) m += `[직전 답변 끝의 확인 질문: «${check}» — 학생의 이 메시지는 그 확인 질문에 대한 답일 수 있다. 답이면 새 질문으로 읽지 말고 먼저 맞았는지 채점하고 짧게 이유를 단다.]\n`;
  const solving = askSolving(quote);
  if (!quote) return m + (solving ? "학생은 아직 문제를 푸는 중이다. 정답은 말하지 말고 힌트로만 돕는다 (답을 달라고 하면 그때).\n" : "") + q;
  m += `[질문 창 — 학생이 ${quote.where}에서 드래그한 부분에 대해 묻는다. 핵심부터 답하고 필요한 만큼만 쓴다 (좁은 창이라 군더더기·반복 없이).]\n`;
  m += `드래그한 부분: «${quote.text}»\n`;
  if (quote.context) m += `${quote.context}\n`;
  if (quote.cites.length) m += `이 부분의 출처: ${quote.cites.join(", ")}\n`;
  if (quote.image) {  // 원본 쪽에서 네모로 잡은 부분: 글자층만으론 수식·그림이 빠지니 그림을 직접 보게
    m += `학생이 원본 쪽에서 네모로 잡은 부분 그림: ${quote.image} — 위 글자는 그 영역의 PDF 글자층이라 수식·그림·표가 빠지거나 깨졌을 수 있다. `
      + "그림·수식·표가 있으면 이 그림을 Read로 직접 보고 답한다 (빠진 수식을 추측하지 않는다).\n";
  }
  if (quote.solving) m += "학생은 아직 이 문제를 푸는 중이다. 정답이나 정답 보기를 직접 말하지 말고 개념 설명과 힌트로만 돕는다. 학생이 답을 달라고 하면 그때 알려준다.\n";
  return m + `질문: ${q}`;
}
async function askSend(text) {
  const q = (text ?? $("#awInput").value).trim();
  if (!q || aw.busy) return;
  const inp = $("#awInput"); inp.value = ""; inp.style.height = "auto";
  const quote = aw.quote, check = quote ? "" : lastCheckQ();  // 새로 드래그해 묻는 건 새 질문
  const message = askMessage(q, check);
  // 근거 찾기엔 답처럼 보일 때만(짧고 물음표 없음) 확인 질문을 섞는다 — 새 질문의 근거 쪽이 옛 질문에 끌려가지 않게
  const checkAns = check && q.length <= 40 && !/[?？]/.test(q);
  aw.log.push({ role: "user", text: q, ...(quote ? { quote: { where: quote.where, text: quote.text, ...(quote.keep ? { img: quote.keep } : {}) } } : {}) });
  const body = $("#awBody");
  if (!aw.items && !aw.quote) body.innerHTML = "";
  body.querySelector(".aw-quote.pending")?.classList.remove("pending");
  aw.quote = null; aw.items++; $("#awChips").hidden = true; awRender();
  const u = document.createElement("div"); u.className = "aw-user"; u.textContent = q; body.append(u);
  const bot = document.createElement("div"); bot.className = "aw-bot bubble md";
  const tools = document.createElement("div"); tools.className = "tools";
  const out = document.createElement("div");
  const typing = document.createElement("div"); typing.className = "typing"; typing.textContent = "생각하는 중";
  bot.append(tools, out, typing); body.append(bot); awScroll();
  aw.busy = true; $("#awSend").innerHTML = icon("stop"); $("#awSend").title = "멈추기";
  const mine = aw;  // 도중에 「새로 묻기」를 누르면 이 답변은 버린다
  let acc = "", raf = 0;
  const paint = () => { raf = 0; const stick = body.scrollHeight - body.scrollTop - body.clientHeight < 80; out.innerHTML = md(acc); if (stick) awScroll(); };
  const err = msg => { const e = document.createElement("div"); e.className = "err"; e.textContent = msg; bot.append(e); };
  try {
    // ground: 서버가 강의자료에서 근거 쪽을 미리 찾아 질문에 붙이는 데 쓴다 (tools/ground.py)
    const ground = { subject: quote?.subject || aw.subject || current, quote: quote?.text || "", question: checkAns ? `${check} ${q}` : q, cites: quote?.cites || [],
                     scope: aw.scope?.label || "", solving: askSolving(quote), have: aw.have, clip: !!quote?.image };
    const res = await api("/api/chat", { method: "POST", stream: true, body: JSON.stringify({ message, session_id: aw.session, slot: "ask", ground }) });
    await readEvents(res, ev => {
      if (ev.type === "text") { acc += ev.delta; typing.textContent = "쓰는 중"; if (!raf) raf = requestAnimationFrame(paint); }
      else if (ev.type === "tool") { const t = document.createElement("span"); t.className = "tool"; t.textContent = ev.label; tools.append(t); typing.textContent = ev.label; }
      else if ((ev.type === "session" || ev.type === "done") && ev.session_id && mine === aw) aw.session = ev.session_id;
      else if (ev.type === "ground") mine.have.push(...ev.keys);
      else if (ev.type === "error") err(ev.message);
    });
  } catch (e) { err(errText("답을 받지 못했어요: ", e)); }
  if (mine !== aw) return;
  if (!acc && !bot.querySelector(".err") && !navigator.onLine) err(OFFLINE);
  typing.remove(); paint(); if (!tools.children.length) tools.remove();
  if (!acc && !bot.querySelector(".err")) out.innerHTML = '<span class="typing" style="animation:none">(멈췄어요)</span>';
  aw.log.push({ role: "bot", text: acc || (bot.querySelector(".err") ? "(오류)" : "(멈췄어요)") });
  saveAsk(aw);
  aw.busy = false; $("#awSend").innerHTML = icon("send"); $("#awSend").title = "보내기 (Enter)";
  if (!$("#askWin").hidden) $("#awInput").focus();
}
$("#awSend").innerHTML = icon("send");
$("#awSend").onclick = () => aw.busy ? api("/api/stop", { method: "POST", body: JSON.stringify({ kind: "ask" }) }) : askSend();
$("#awClose").onclick = closeAsk;
$("#awNew").onclick = () => { resetAsk(); $("#awSend").innerHTML = icon("send"); };
$("#awInput").addEventListener("input", e => { e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 120) + "px"; });
$("#awInput").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); askSend(); } });
// 질문 창 안에서 누른 키는 뒤 화면(퀴즈 단축키·Esc로 나가기)에 넘기지 않는다
$("#askWin").addEventListener("keydown", e => {
  if (e.key === "Escape" && !e.isComposing) { e.preventDefault(); closeAsk(); }
  e.stopPropagation();
});
// 질문 창 위치·크기: 머리줄을 끌어 옮기고, 네 변·네 모서리를 끌어 크기 조절. 다음에 열어도 그대로 (store "askWinBox")
const AW_MIN = { w: 260, h: 180 };
function awPlace(box) {  // 화면 안에 들어오게 맞춰서 left/top/width/height로 고정
  const win = $("#askWin");
  const w = Math.min(Math.max(AW_MIN.w, box.w), innerWidth), h = Math.min(Math.max(AW_MIN.h, box.h), innerHeight);
  const x = Math.min(Math.max(0, box.x), innerWidth - Math.min(w, 80)), y = Math.min(Math.max(0, box.y), innerHeight - 46);
  Object.assign(win.style, { right: "auto", bottom: "auto", left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
}
// 실제로 옮기거나 크기를 바꿨을 때만, 넓은 화면에서만 기억 (좁은 화면 배치가 넓은 화면으로 따라오지 않게)
function awSaveBox(changed = true) { if (changed && innerWidth > 700) store.set("askWinBox", awBox()); }
function awBox() { const r = $("#askWin").getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; }
// 끄는 동안 할 일(onMove)을 붙이고, 놓으면 위치·크기를 저장
function awDrag(e, onMove) {
  e.preventDefault();
  const start = awBox(), sx = e.clientX, sy = e.clientY;
  document.body.classList.add("aw-dragging");
  let moved = false;
  const move = ev => { moved = true; awPlace(onMove(start, ev.clientX - sx, ev.clientY - sy)); };
  const up = () => {
    removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up);
    document.body.classList.remove("aw-dragging");
    awSaveBox(moved);
  };
  addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
}
$("#awHead").addEventListener("pointerdown", e => {
  if (e.target.closest("button") || e.button !== 0) return;
  awDrag(e, (b, dx, dy) => ({ ...b, x: b.x + dx, y: b.y + dy }));
});
// 크기 조절 손잡이 8개 (n·s·e·w·ne·nw·se·sw)
for (const d of ["n", "s", "e", "w", "ne", "nw", "se", "sw"]) {
  const h = document.createElement("div");
  h.className = `aw-rs aw-rs-${d}`;
  h.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    awDrag(e, (b, dx, dy) => {
      // 끄는 변만 움직이고 반대쪽 변은 그 자리에 (화면 밖으로는 안 늘어남)
      let { x, y, w, h: ht } = b;
      if (d.includes("e")) w = Math.min(b.w + dx, innerWidth - b.x);
      if (d.includes("s")) ht = Math.min(b.h + dy, innerHeight - b.y);
      if (d.includes("w")) { x = Math.min(Math.max(0, b.x + dx), b.x + b.w - AW_MIN.w); w = b.x + b.w - x; }
      if (d.includes("n")) { y = Math.min(Math.max(0, b.y + dy), b.y + b.h - AW_MIN.h); ht = b.y + b.h - y; }
      return { x, y, w, h: ht };
    });
  });
  $("#askWin").append(h);
}
// 머리줄 두 번 누르기: 크게(화면 거의 전체) ↔ 원래 크기
$("#awHead").addEventListener("dblclick", e => {
  if (e.target.closest("button")) return;
  const prev = store.get("askWinPrev", null);
  if (prev) { awPlace(prev); store.set("askWinPrev", null); }
  else { store.set("askWinPrev", awBox()); awPlace({ x: 16, y: 16, w: innerWidth - 32, h: innerHeight - 32 }); }
  awSaveBox();
});
function awRestoreBox() {  // 저장한 위치·크기로 (좁은 화면에서는 CSS 기본 배치 그대로)
  const box = store.get("askWinBox", null);
  if (box && innerWidth > 700) awPlace(box);
}
addEventListener("resize", () => { if (!$("#askWin").hidden && $("#askWin").style.left) awPlace(awBox()); });
awRender();
