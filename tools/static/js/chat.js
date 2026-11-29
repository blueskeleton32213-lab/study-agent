// 대화
/* ── 대화 ── */
// 질문에서 출처를 직접 물어봤으면 그 답변만 출처를 보여준다
const CITE_ASK_RE = /출처|근거\s*(?:자료|페이지|쪽)|몇\s*(?:쪽|페이지|슬라이드)|어느\s*(?:자료|강의|슬라이드|페이지)|어디(?:에|서)\s*(?:나와|있)/;
function bubble(role, text, cites, subj) {
  const m = document.createElement("div"); m.className = "msg " + role + (cites ? " cites-on" : "");
  if (subj) m.dataset.subj = subj;  // 이 말이 오갈 때의 과목 (드래그 질문이 이 과목 기준으로 묻게)
  const b = document.createElement("div"); b.className = "bubble" + (role === "bot" ? " md" : "");
  if (role === "bot") b.innerHTML = md(text); else b.textContent = text;
  m.append(b); $("#msgs").append(m); return b;
}
function renderHistory() {
  $("#msgs").innerHTML = "";
  if (!history.length) {
    $("#msgs").innerHTML = `<div class="empty"><div id="todayPlans"></div><h2>무엇을 공부해볼까요?</h2>
      <p>강의자료를 근거로 설명하고, 퀴즈를 내고, 틀린 문제는 복습 일정에 맞춰 다시 물어봐요.</p>
      <ol>
        <li><span><b>과목을 고르세요.</b> 왼쪽 목록에서 고르거나 + 버튼으로 새로 만들어요.</span></li>
        <li><span><b>자료를 넣으세요.</b> PDF·PPTX·DOCX를 과목 이름 위로 끌어다 놓으면 읽고 요약해요.</span></li>
        <li><span><b>공부를 시작하세요.</b> 아래에 질문하거나 왼쪽의 퀴즈, 복습, 스튜디오를 열어요.</span></li>
      </ol><p class="plan-hint" id="planHint"></p></div>`;
    loadTodayPlans();
    return;
  }
  let subj = null;  // 답변은 바로 앞 질문의 과목을 따른다
  for (const h of history) {
    if (h.role === "user") subj = h.subj || null;
    h.role === "notice" ? notice(h.text) : bubble(h.role, h.text, h.cites, subj);
  }
  scrollDown(true);
}
function notice(text) { const d = document.createElement("div"); d.className = "notice"; d.textContent = text; $("#msgs").append(d); }
function scrollDown(force) {
  const c = $("#chat");
  if (force || c.scrollHeight - c.scrollTop - c.clientHeight < 160) c.scrollTop = c.scrollHeight;
}
function setBusy(v) {
  busy = v;
  const btn = $("#sendBtn");
  btn.classList.toggle("stop", v);
  btn.title = v ? "멈추기" : "보내기 (Enter)";
  btn.innerHTML = icon(v ? "stop" : "send");
  renderSide();
}

async function send(message, shown) {
  if (busy || !message.trim()) return;
  if (rv || rl) closeReview();
  if (qz || ql) closeQuiz();
  if (st) closeStudio();
  if (hv) closeHistory();
  if (!history.length) $("#msgs").innerHTML = "";
  // 퀴즈·복습에서 보낸 메시지는 왼쪽 과목과 다를 수 있어 메시지에 적힌 과목을 우선한다
  const subj = message.match(/^\[현재 과목: ([^\]\n]+)\]/)?.[1] || current;
  const realSubj = subj && state.subjects.some(s => s.name === subj) ? subj : null;
  history.push({ role: "user", text: shown ?? message, ...(realSubj ? { subj: realSubj } : {}) }); bubble("user", shown ?? message, null, realSubj);
  const wantCites = CITE_ASK_RE.test(shown ?? message);
  const holder = document.createElement("div"); holder.className = "msg bot" + (wantCites ? " cites-on" : "");
  if (realSubj) holder.dataset.subj = realSubj;
  const inner = document.createElement("div"); inner.className = "bubble md";
  const tools = document.createElement("div"); tools.className = "tools";
  const body = document.createElement("div");
  const typing = document.createElement("div"); typing.className = "typing"; typing.textContent = "생각하는 중";
  inner.append(tools, body, typing); holder.append(inner); $("#msgs").append(holder);
  scrollDown(true); setBusy(true);

  let text = "", raf = 0, errored = false;
  const paint = () => { raf = 0; body.innerHTML = md(text); scrollDown(); };
  try {
    // context: 이어가기가 안 될 때(폴더 이동 등) 서버가 이 최근 대화를 붙여서 새로 시작한다
    const context = history.slice(0, -1).slice(-12).filter(h => h.role !== "notice");
    const res = await api("/api/chat", { method: "POST", stream: true, body: JSON.stringify({ message, session_id: sessionId, context }) });
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).error; } catch {} throw new Error(m); }
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 1);
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.type === "text") { text += ev.delta; typing.textContent = "쓰는 중"; if (!raf) raf = requestAnimationFrame(paint); }
        else if (ev.type === "tool") { const t = document.createElement("span"); t.className = "tool"; t.textContent = ev.label; tools.append(t); typing.textContent = ev.label; scrollDown(); }
        else if (ev.type === "session") { if (ev.session_id) { sessionId = ev.session_id; store.set("session", sessionId); } }
        else if (ev.type === "done") { if (ev.session_id) { sessionId = ev.session_id; store.set("session", sessionId); } }
        else if (ev.type === "error") { errored = true; const e = document.createElement("div"); e.className = "err"; e.textContent = ev.message; inner.append(e); }
      }
    }
  } catch (e) {
    errored = true; const el = document.createElement("div"); el.className = "err"; el.textContent = errText("서버와 연결이 끊겼어요: ", e); inner.append(el);
  }
  if (!text && !errored && !navigator.onLine) { errored = true; const el = document.createElement("div"); el.className = "err"; el.textContent = OFFLINE; inner.append(el); }
  typing.remove(); paint();
  if (!tools.children.length) tools.remove();
  if (!text && !errored) body.innerHTML = '<span class="typing" style="animation:none">(멈췄어요)</span>';
  history.push({ role: "bot", text: text || (errored ? "(오류)" : "(멈췄어요)"), ...(wantCites ? { cites: true } : {}) });
  store.set("history", history.slice(-200));
  saveChat();
  setBusy(false); loadState();
  $("#input").focus();
}
