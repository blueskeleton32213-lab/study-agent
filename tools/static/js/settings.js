// iClass 받기·AI 설정·OneDrive·메뉴/머리 버튼
/* ── iClass에서 새 자료 받기 ── */
// 로그인 창: 성공하면 true, 취소하면 false. 비밀번호는 서버로 한 번 보내고 화면에서도 바로 지운다
function iclassLogin(reason) {
  const dlg = $("#icDlg");
  if (dlg.open) return Promise.resolve(false);
  $("#icDesc").textContent = reason || "iClass(learn.inha.ac.kr)에 로그인하면 수강 과목의 새 강의자료를 받아와요.";
  $("#icErr").hidden = true; $("#icPw").value = "";
  $("#icUser").value = store.get("icUser", "");
  dlg.returnValue = "";
  dlg.showModal();
  ($("#icUser").value ? $("#icPw") : $("#icUser")).focus();
  return new Promise(resolve => {
    const ok = $("#icOk");
    const onOk = async e => {
      e.preventDefault();
      const user = $("#icUser").value.trim(), password = $("#icPw").value;
      if (!user || !password) { $("#icErr").textContent = "학번과 비밀번호를 모두 넣어주세요"; $("#icErr").hidden = false; return; }
      ok.disabled = true; ok.textContent = "확인 중…";
      try {
        const res = await fetch("/api/iclass/login", { method: "POST", headers: { "X-Study-App": "1" }, body: JSON.stringify({ user, password }) });
        const r = await res.json();
        if (r.ok) { store.set("icUser", user); dlg.close("ok"); }
        else { $("#icErr").textContent = r.message || r.error || "로그인하지 못했어요"; $("#icErr").hidden = false; }
      } catch (err) { $("#icErr").textContent = "서버와 연결하지 못했어요: " + err.message; $("#icErr").hidden = false; }
      finally { $("#icPw").value = ""; ok.disabled = false; ok.textContent = "로그인"; if (dlg.open) $("#icPw").focus(); }
    };
    ok.addEventListener("click", onOk);
    dlg.addEventListener("close", () => { ok.removeEventListener("click", onOk); $("#icPw").value = ""; resolve(dlg.returnValue === "ok"); }, { once: true });
  });
}

/* ── AI 설정: 엔진(Claude·GPT·Gemini) · 요금제 · 기능별 모델 ── */
const PLAN_DESC = {
  claude: {
    pro: "질문은 Sonnet, 출제·정리는 기본 모델, 채점·요약은 Haiku로 사용 한도를 아껴요.",
    max: "질문·출제·정리에 Opus를 써요. 한도가 넉넉한 Max 요금제용이에요.",
    api: "API 키로 쓴 만큼 결제해요. 비용을 줄이려고 Opus는 빼고 Sonnet 중심이에요. 한도에 걸리지 않아요.",
  },
  gpt: {
    plus: "질문·출제·정리는 주력 모델, 질문 창·채점·요약은 빠른 모델로 한도를 아껴요.",
    pro: "출제·정리는 최상위 모델로 깊게 생각해요. 질문도 주력 모델을 써요.",
  },
  gemini: {
    free: "모두 Flash 계열로 무료 한도 안에서 써요.",
    aipro: "질문·출제·정리는 Pro 모델, 질문 창·채점·요약은 Flash 계열이에요.",
  },
};
let aiInfo = null, aiSel = null;
async function openAI(refresh = false) {
  const dlg = $("#aiDlg");
  $("#aiErr").hidden = true;
  if (!dlg.open) { $("#aiKey").value = ""; dlg.returnValue = ""; dlg.showModal(); }
  $("#aiStatus").textContent = "설치·로그인 상태를 확인하는 중…";
  try {
    aiInfo = await (await api("/api/ai" + (refresh ? "?refresh=1" : ""))).json();
  } catch (err) { $("#aiStatus").textContent = "설정을 불러오지 못했어요: " + err.message; return; }
  if (!aiSel || !refresh) aiSel = {
    engine: aiInfo.engine, plans: { ...aiInfo.plans },
    models: Object.fromEntries(Object.entries(aiInfo.engines).map(([e, v]) => [e, { ...v.custom }])),
  };
  renderAI();
}
function renderAI() {
  const e = aiSel.engine, info = aiInfo.engines[e], plan = aiSel.plans[e], st = info.status;
  const seg = (box, items, cur, on) => {
    box.innerHTML = "";
    for (const [v, label] of items) {
      const b = document.createElement("button"); b.type = "button"; b.textContent = label;
      b.classList.toggle("on", v === cur); b.onclick = () => on(v); box.append(b);
    }
  };
  seg($("#aiEngine"), Object.entries(aiInfo.engines).map(([k, v]) => [k, v.name]), e, v => { aiSel.engine = v; renderAI(); });
  seg($("#aiPlan"), Object.entries(info.plans), plan, v => { aiSel.plans[e] = v; renderAI(); });
  $("#aiPlanDesc").textContent = PLAN_DESC[e]?.[plan] || "";

  // 설치·로그인 상태
  const box = $("#aiStatus"), useKey = e === "claude" && plan === "api";
  let html;
  if (!st.installed) {
    html = `<div class="row"><span class="no">${esc(info.cli)} 설치 안 됨</span></div>
      <p>PowerShell에서 아래 명령으로 설치한 뒤 <b>다시 확인</b>을 눌러요.</p>
      <div class="row"><code>${esc(st.install)}</code><button type="button" class="btn" data-ai="copy">복사</button><button type="button" class="btn" data-ai="check">다시 확인</button></div>`;
  } else if (useKey) {
    html = `<div class="row"><span class="ok">${esc(info.cli)} 설치됨</span></div><p>API 키 요금제는 로그인 대신 아래 API 키로 돌아가요.</p>`;
  } else {
    const state = st.logged_in === true ? `<span class="ok">로그인됨</span>` : st.logged_in === false ? `<span class="no">로그인 필요</span>` : `<span>${esc(info.cli)} 설치됨</span>`;
    const planNote = e === "claude" && st.plan && st.plan !== plan ? `<p>지금 로그인된 계정은 <b>${esc(info.plans[st.plan] || st.plan)}</b> 요금제예요.</p>` : "";
    const tip = st.logged_in === true ? "" : st.logged_in === false
      ? `<p>로그인을 누르면 새 창이 열려요. 브라우저에서 로그인을 마친 뒤 <b>다시 확인</b>을 눌러요.</p>`
      : `<p>로그인 상태는 앱에서 확인할 수 없어요. 처음이면 <b>로그인</b>을 눌러 한 번 로그인해 주세요.</p>`;
    html = `<div class="row">${esc(info.cli)} · ${state}<span style="flex:1"></span>
      <button type="button" class="btn" data-ai="login">${st.logged_in === true ? "다른 계정으로" : "로그인"}</button><button type="button" class="btn" data-ai="check">다시 확인</button></div>${planNote}${tip}`;
  }
  if (e === "gemini") html += `<p>Gemini 구독(무료·AI Pro)은 Antigravity CLI(agy)로 써요. Gemini CLI는 2026년 6월부터 개인 계정 로그인을 받지 않아요.</p>`;
  box.innerHTML = html;
  box.querySelectorAll("[data-ai]").forEach(b => b.onclick = async () => {
    const act = b.dataset.ai;
    if (act === "check") return openAI(true);
    if (act === "copy") { try { await navigator.clipboard.writeText(st.install.replace(/\s+\(PowerShell\)$/, "")); toast("복사했어요"); } catch { toast("복사하지 못했어요"); } return; }
    try { await api("/api/ai/login", { method: "POST", body: JSON.stringify({ engine: e }) }); toast("로그인 창을 열었어요. 마친 뒤 '다시 확인'을 눌러요", 4000); }
    catch (err) { toast("로그인 창을 열지 못했어요: " + err.message); }
  });

  // Claude API 키
  $("#aiKeyWrap").hidden = !useKey;
  $("#aiKeyDesc").textContent = aiInfo.has_api_key
    ? "저장된 키가 있어요. 바꿀 때만 새로 넣어요."
    : "이 PC의 data/ai.json에만 저장돼요. 쓴 만큼 Anthropic에 요금이 청구돼요.";

  // 기능별 모델
  const grid = $("#aiModels"); grid.innerHTML = "";
  const custom = aiSel.models[e] || (aiSel.models[e] = {});
  for (const [kind, name] of Object.entries(aiInfo.kinds)) {
    const lab = document.createElement("span"); lab.textContent = name;
    const sel = document.createElement("select");
    sel.add(new Option(`요금제 기본 · ${info.presets[plan][kind]}`, "@preset"));
    for (const m of info.models) sel.add(new Option(m.name, m.id));
    const cur = custom[kind] || "@preset";
    if (![...sel.options].some(o => o.value === cur)) sel.add(new Option(cur, cur));
    sel.value = cur; sel.classList.toggle("custom", cur !== "@preset");
    sel.onchange = () => { if (sel.value === "@preset") delete custom[kind]; else custom[kind] = sel.value; sel.classList.toggle("custom", sel.value !== "@preset"); };
    grid.append(lab, sel);
  }
  if (!info.models.length) {
    const p = document.createElement("p"); p.className = "desc"; p.style.gridColumn = "1 / -1";
    p.textContent = "모델 목록을 불러오지 못했어요. 설치·로그인한 뒤 '다시 확인'을 누르면 채워져요.";
    grid.append(p);
  }
}
$("#aiOk").addEventListener("click", async ev => {
  ev.preventDefault();
  const ok = $("#aiOk"), err = $("#aiErr");
  const models = {};
  for (const [e, kinds] of Object.entries(aiSel.models))
    models[e] = Object.fromEntries(Object.keys(aiInfo.kinds).map(k => [k, kinds[k] || "@preset"]));
  const body = { engine: aiSel.engine, plans: aiSel.plans, models };
  if (!$("#aiKeyWrap").hidden && $("#aiKey").value.trim()) body.claude_api_key = $("#aiKey").value.trim();
  ok.disabled = true; err.hidden = true;
  try {
    const r = await (await api("/api/ai", { method: "POST", body: JSON.stringify(body) })).json();
    state.ai = r.ai; $("#aiName").textContent = r.ai;
    $("#aiKey").value = ""; $("#aiDlg").close("ok");
    toast(`${r.ai}로 설정했어요. 다음 질문부터 적용돼요`);
  } catch (e) { err.textContent = e.message; err.hidden = false; }
  finally { ok.disabled = false; }
});
$("#aiDlg").addEventListener("close", () => { $("#aiKey").value = ""; });

async function iclassSync(subjects = [], shown = null) {
  if (busy) return toast("다른 작업이 끝난 뒤에 받을 수 있어요");
  if (pv) closePlan();
  if (rv || rl) closeReview();
  if (qz || ql) closeQuiz();
  if (st) closeStudio();
  if (hv) closeHistory();
  if (!history.length) $("#msgs").innerHTML = "";
  if (shown) { history.push({ role: "user", text: shown }); bubble("user", shown); }
  const holder = document.createElement("div"); holder.className = "msg bot";
  const inner = document.createElement("div"); inner.className = "bubble md";
  const tools = document.createElement("div"); tools.className = "tools";
  const body = document.createElement("div");
  const typing = document.createElement("div"); typing.className = "typing"; typing.textContent = "iClass에 접속하는 중";
  inner.append(tools, body, typing); holder.append(inner); $("#msgs").append(holder);
  scrollDown(true); setBusy(true);

  let result = null, failed = "", needLogin = false;
  const run = async () => {
    needLogin = false;
    const res = await api("/api/iclass/sync", { method: "POST", stream: true, body: JSON.stringify({ subjects }) });
    await readEvents(res, ev => {
      if (ev.type === "line") {
        const m = ev.text.match(/^\[(.+?)\]/);
        if (m) { const t = document.createElement("span"); t.className = "tool"; t.textContent = m[1]; tools.append(t); }
        typing.textContent = ev.text.trim().replace(/^\+ /, "받는 중: "); scrollDown();
      }
      else if (ev.type === "need_login") needLogin = true;
      else if (ev.type === "result") result = ev;
      else if (ev.type === "error") failed = ev.message;
    });
  };
  try {
    await run();
    if (needLogin) {
      typing.textContent = "iClass 로그인을 기다리는 중";
      if (await iclassLogin("iClass 로그인이 필요해요. 로그인하면 바로 이어서 받아요.")) { tools.innerHTML = ""; typing.textContent = "iClass에 접속하는 중"; await run(); }
    }
  } catch (e) { failed = "서버와 연결이 끊겼어요: " + e.message; }
  typing.remove();
  if (!tools.children.length) tools.remove();

  let text;
  if (result) {
    const subs = Object.entries(result.got || {}), n = subs.reduce((a, [, f]) => a + f.length, 0);
    text = n ? `**iClass에서 새 자료 ${n}개를 받았어요.**\n\n` + subs.map(([s, f]) => `- **${s}** ${f.length}개: ${f.join(", ")}`).join("\n")
             : "iClass에 새로 올라온 자료가 없어요. 이미 다 받아 뒀어요.";
    if (result.blocked?.length) text += `\n\n다운로드가 막혀 있어서 못 받은 자료 ${result.blocked.length}개 (iClass 뷰어로만 볼 수 있어요. 파일이 있으면 과목 위로 끌어다 넣어주세요):\n` + result.blocked.map(b => `- ${b}`).join("\n");
    if (subs.length) { current = expanded = subs[0][0]; store.set("subject", current); }
  } else if (needLogin) text = "로그인을 취소해서 받지 않았어요.";
  else text = failed || "(멈췄어요)";
  body.innerHTML = md(text);
  if (failed && result) { const e = document.createElement("div"); e.className = "err"; e.textContent = failed; inner.append(e); }
  history.push({ role: "bot", text });
  store.set("history", history.slice(-200));
  saveChat();
  setBusy(false); await loadState(); scrollDown(true);
  $("#input").focus();
  if (result) planAfterSync(inner);
}
// 받은 뒤: 공지·강의계획서로 시험 날짜·범위를 맞추고 계획이 없는 과목은 자동으로 만든다 (1~2분, 기다리는 동안 다른 걸 해도 된다)
async function planAfterSync(inner) {
  const line = document.createElement("div"); line.className = "typing";
  line.textContent = "시험 계획 맞추는 중 (iClass 공지·강의계획서, 1~2분 — 다른 걸 해도 돼요)";
  inner.append(line); scrollDown();
  let r = {};
  try { r = await (await api("/api/notices/check", { method: "POST", body: JSON.stringify({ force: true }) })).json(); }
  catch { r = { error: true }; }  // 서버가 끊겼으면 '바뀐 게 없어요'가 아니라 실패로
  const out = document.createElement("div"); out.className = "md";
  out.innerHTML = md(r.msgs?.length ? "**시험 계획을 맞췄어요** (캘린더에서 볼 수 있어요)\n\n" + r.msgs.map(m => `- ${m}`).join("\n")
    : r.login ? "iClass 로그인이 풀려서 시험 계획은 맞추지 못했어요. 캘린더에서 다시 로그인하면 이어서 해요."
    : r.skipped === "busy" ? "시험 계획은 이미 맞추는 중이에요. 끝나면 캘린더에 떠요."
    : r.error ? "시험 계획을 맞추지 못했어요. 캘린더를 열 때 다시 해 볼게요."
    : "시험 계획은 그대로예요 (공지·강의계획서에서 바뀐 게 없어요).");
  line.replaceWith(out); scrollDown();
  if (r.changed?.length) { if (pv?.mode === "cal") loadCalendar(); else if ($("#todayPlans")) loadTodayPlans(); }
}
$("#icBtn").onclick = () => iclassSync([], null);

/* ── OneDrive 동기화 스위치: 켜면 앱을 켤 때 받고 끌 때 올림 (컴퓨터마다 따로) ── */
function setSyncBtn(on) {
  const b = $("#syncBtn");
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.title = on ? "OneDrive 동기화 켜짐: 앱을 켤 때 받고 끌 때 올려요 (누르면 끄기)"
               : "OneDrive 동기화 꺼짐: 이 컴퓨터에만 저장해요 (누르면 켜고 바로 한 번 맞춰요)";
}
$("#syncBtn").onclick = async () => {
  const b = $("#syncBtn"), on = b.getAttribute("aria-pressed") !== "true";
  b.disabled = true;
  if (on) toast("OneDrive와 맞추는 중…", 1800);
  try {
    const r = await (await api("/api/onedrive", { method: "POST", body: JSON.stringify({ enabled: on }) })).json();
    setSyncBtn(r.onedrive);
    toast(r.message, 4500);
    if (on) await loadState();
  } catch (e) {
    toast("동기화 설정을 바꾸지 못했어요: " + e.message, 4500);
  } finally {
    b.disabled = false;
  }
};
for (const id of ["#icUser", "#icPw"]) $(id).addEventListener("keydown", e => {  // Enter = 로그인 (폼 기본 동작은 첫 버튼인 '취소')
  if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (id === "#icUser") $("#icPw").focus(); else $("#icOk").click(); }
});
// 대화창에서 "최신으로 받아줘", "iClass에서 과목 추가해줘" 같은 말은 Claude 대신 바로 받기로
// '받아들이다'·'iClass 과제 마감?' 같은 질문은 걸리지 않게, 받기를 뜻하는 말이 있을 때만
// '받아' 뒤 어미는 다 허용 (받아줘·받아주세요·받아 줄래·받아달라·받아봐), '받아들'만 뺀다
const ICLASS_RE = /((i-?class|아이클래스).*(받아(?!\s*들)|받기|받자|받을래|가져\s*(와|오)|불러\s*(와|오)|동기화|다운|추가|최신))|((최신|새\s*(자료|파일|강의)|새로\s*올라온|올라온\s*(자료|거)).*(받아(?!\s*들)|받기|받자|받을래|가져\s*(와|오)|불러\s*(와|오)|동기화|다운))|(최신화\s*(해|하|시켜))|(과목.*(추가해|받아(?!\s*들)|가져\s*(와|오)))/i;

/* ── 메뉴·머리 버튼 ── */
// 자료 요약: 과목 자료 전체를 /ingest로 요약해 질문하기 대화에 (스튜디오 '새로 만들기'에서 부름)
function ingestSummary(subject) {
  if (busy) return toast("답변이 끝난 뒤에 눌러주세요");
  send(`/ingest ${subject}`, `자료 요약 (${subject})`);
}
// 약점 분석: 복습 카드 + 질문하기·질문 창 대화를 서버에서 모아 /weak 요청에 붙인다 (앱의 Claude가 스크립트를 돌리지 않아도 되게)
async function weakAnalysis(subject) {
  if (busy) return toast("답변이 끝난 뒤에 눌러주세요");
  let c, log;
  try { c = await (await api(`/api/weak/check?subject=${encodeURIComponent(subject)}`)).json(); }
  catch (e) { return toast(e.message); }
  if (!c.cards && !c.chats && !c.asks) return toast(`${subject}에 아직 분석할 기록이 없어요. 퀴즈를 풀거나 질문을 해보세요`, 3500);
  try { log = (await (await api(`/api/weak/log?subject=${encodeURIComponent(subject)}`)).json()).log; }
  catch (e) { return toast(e.message); }
  send(`/weak ${subject}\n\n[공부 기록 — 복습 카드 ${c.cards}장 · 질문하기 질문 ${c.chats}개 · 질문 창 질문 ${c.asks}개]\n${log}`, `약점 분석 (${subject})`);
}
document.querySelectorAll("[data-act]").forEach(b => b.onclick = () => {
  const a = b.dataset.act;
  if (a === "chat") {
    if (pv) closePlan();
    if (rv || rl) closeReview();
    if (qz || ql) closeQuiz();
    if (st) closeStudio();
    if (hv) closeHistory();
    return $("#input").focus();
  }
  if (a === "new") {
    if (busy) return toast("답변이 끝난 뒤에 눌러주세요");
    // 스튜디오·퀴즈·복습 화면에 있어도 대화 화면으로 돌아와서 새로 시작
    if (pv) closePlan();
    if (rv || rl) closeReview();
    if (qz || ql) closeQuiz();
    if (st) closeStudio();
    if (hv) closeHistory();
    if (rv || quizShown() || studioShown() || hv) return;  // 닫기를 취소한 경우(예: 만드는 중 확인 창에서 취소)
    history = []; sessionId = null; chatId = null; store.set("history", []); store.set("session", null); store.set("chatId", null); renderHistory();
    return $("#input").focus();
  }
  if (a === "quiz") return openQuizSetup();
  if (a === "studio") return openStudio();
  if (a === "history") return openHistory();
  if (a === "plan") return openPlan();
  if (a === "ai") return openAI();
  if (a === "review") return openReview();
});
$("#quizDlg").addEventListener("close", async () => {
  if ($("#quizDlg").returnValue !== "ok") return;
  const note = $("#qNote").value.trim(), picks = $("#qPicks").value.trim();
  const changed = {};  // 교수님 스타일 메모·찝어준 문제가 바뀌었으면 과목별로 저장
  if (qStyle && note !== qStyle.noteOrig.trim()) changed.note = note;
  if (qStyle && picks !== qStyle.picksOrig.trim()) changed.picks = picks;
  if (Object.keys(changed).length) {
    try { await api("/api/style/note", { method: "POST", body: JSON.stringify({ subject: $("#qSubj").value, ...changed }) }); }
    catch (e) { toast("교수님 스타일·찝어준 문제를 저장하지 못했어요: " + e.message); }
  }
  startQuiz({
    style: $("#qStyle .on").dataset.v,
    subject: $("#qSubj").value, scope: $("#qRange").value.trim(), n: +$("#qNum").value,
    level: $("#qLevel").value, qtype: $("#qType .on").dataset.v,
  });
});
// 퀴즈·스튜디오 만들기 창: Enter = 만들기 (폼 기본 동작은 첫 버튼인 '취소'라서 직접 처리). 메모 칸은 Shift+Enter로 줄바꿈
for (const id of ["#quizDlg", "#stDlg"]) $(id).addEventListener("keydown", e => {
  if (e.key !== "Enter" || e.isComposing || e.target.closest("button")) return;
  if (e.target.tagName === "TEXTAREA" && e.shiftKey) return;
  e.preventDefault(); $(id).close("ok");
});
$("#qType").onclick = e => { const b = e.target.closest("button"); if (!b) return; $("#qType .on").classList.remove("on"); b.classList.add("on"); };
