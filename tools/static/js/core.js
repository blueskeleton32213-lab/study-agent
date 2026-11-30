// 공통: $·store·전역 상태·선 아이콘·토스트·입력/확인 창
const $ = s => document.querySelector(s);
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};
let state = { subjects: [], due: 0 };
let current = store.get("subject", null);
let sessionId = store.get("session", null);
let history = store.get("history", []);
let busy = false;

/* ── 선 아이콘 (이모지 대신 한 가지 스타일로) ── */
const ICONS = {
  chat: '<path d="M4 5.5h16v10H9l-5 4z"/>',
  quiz: '<path d="M14.5 4.5l5 5L9 20H4v-5z"/><path d="M12.5 6.5l5 5"/>',
  review: '<path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4v4.5h-4.5"/>',
  studio: '<rect x="4" y="3.5" width="16" height="17" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r=".6"/><circle cx="4.5" cy="12" r=".6"/><circle cx="4.5" cy="18" r=".6"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r=".6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  fitW: '<path d="M3.5 12h17M7 8.5L3.5 12 7 15.5M17 8.5l3.5 3.5-3.5 3.5"/>',
  fitP: '<rect x="6.5" y="3.5" width="11" height="17" rx="1.5"/><path d="M9.5 8h5M9.5 11h5M9.5 14h3"/>',
  expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  up: '<path d="M6 15l6-6 6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  back: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  chevL: '<path d="M15 6l-6 6 6 6"/>',
  chevR: '<path d="M9 6l6 6-6 6"/>',
  panel: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4L6 18M18 6l1.4-1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/><path d="M8 14h3"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  edit: '<path d="M14.5 5.5l4 4L8 20H4v-4z"/>',
  folder: '<path d="M3.5 6.5a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  grip: '<circle cx="9" cy="6" r="1" fill="currentColor"/><circle cx="15" cy="6" r="1" fill="currentColor"/><circle cx="9" cy="12" r="1" fill="currentColor"/><circle cx="15" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="18" r="1" fill="currentColor"/><circle cx="15" cy="18" r="1" fill="currentColor"/>',
  send: '<path d="M12 19V5M5.5 11.5L12 5l6.5 6.5"/>',
  stop: '<rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" stroke="none"/>',
  print: '<path d="M7 9V4h10v5"/><rect x="4" y="9" width="16" height="8" rx="1.5"/><path d="M7 14h10v6H7z"/>',
  trash: '<path d="M5 7h14M10 7V4.5h4V7M7 7l1 13h8l1-13"/>',
  ask: '<path d="M4 5.5h16v10H9l-5 4z"/><path d="M10 9.5a2 2 0 1 1 2.5 1.9c-.5.2-.5.6-.5 1.1"/>',
  summary: '<path d="M6 3.5h9l3 3v14H6z"/><path d="M9 10h6M9 13.5h6M9 17h4"/>',
  formulas: '<path d="M17 5H7l5.5 7L7 19h10"/>',
  patterns: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />',
  glossary: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M9 8h6"/>',
  intro: '<circle cx="12" cy="12" r="8.5"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
  custom: '<path d="M14.5 4.5l5 5L9 20H4v-5z"/>',
  doc: '<path d="M6 3.5h9l3 3v14H6z"/><path d="M15 3.5V7h3"/>',
  download: '<path d="M12 4v11M7 10.5l5 5 5-5"/><path d="M5 19.5h14"/>',
  cloud: '<path d="M7.5 18.5h9.8a3.7 3.7 0 0 0 .5-7.37A5.5 5.5 0 0 0 7.2 12a3.25 3.25 0 0 0 .3 6.5z"/>',
  spark: '<path d="M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9-1.9 5.1-1.9-5.1-5.1-1.9 5.1-1.9z"/><path d="M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
};
const icon = (n, s = 18) => `<svg class="i" viewBox="0 0 24 24" width="${s}" height="${s}" aria-hidden="true">${ICONS[n] || ""}</svg>`;
document.querySelectorAll("[data-i]").forEach(el => { el.outerHTML = icon(el.dataset.i); });
$("#sendBtn").innerHTML = icon("send");
// 사이드바 화면 위 버튼은 한 단계 뒤로만 (맨 위 단계엔 없음, Esc = 계획표 — goHome)
for (const id of ["#qzExit", "#rvExit", "#stExit", "#pvExit"]) $(id).innerHTML = icon("back");

function toast(text, ms = 2600) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = text; t.setAttribute("role", "status");
  document.body.append(t); setTimeout(() => t.remove(), ms);
}
/* ── 앱 디자인에 맞춘 입력·확인 창 ──
   입력창: ask({ title, label, value: "" … }) → 입력한 글 또는 null(취소)
   확인창: ask({ title, desc … })            → true(확인) / false(취소 버튼) / null(Esc)  */
function ask({ title, desc = "", label = "", value = null, placeholder = "", ok = "확인", cancel = "취소", danger = false }) {
  const dlg = $("#askDlg"), input = $("#askInput"), isInput = value !== null;
  if (dlg.open) return Promise.resolve(null);
  $("#askTitle").textContent = title;
  $("#askDesc").textContent = desc; $("#askDesc").hidden = !desc;
  $("#askField").hidden = !isInput; $("#askLabel").textContent = label; $("#askLabel").hidden = !label;
  input.value = isInput ? value : ""; input.placeholder = placeholder;
  $("#askOk").textContent = ok; $("#askCancel").textContent = cancel;
  $("#askOk").className = "btn " + (danger ? "red" : "primary");
  dlg.returnValue = "";
  dlg.showModal();
  if (isInput) { input.focus(); input.select(); }
  else (danger ? $("#askCancel") : $("#askOk")).focus();  // 지우는 확인창은 실수로 Enter를 눌러도 지워지지 않게
  return new Promise(resolve => {
    dlg.addEventListener("close", () => {
      const r = dlg.returnValue;
      if (isInput) resolve(r === "ok" ? input.value.trim() : null);
      else resolve(r === "ok" ? true : r === "cancel" ? false : null);
    }, { once: true });
  });
}
$("#askInput").addEventListener("keydown", e => {  // 입력창에서 Enter = 확인 (폼 기본 동작은 첫 버튼인 '취소'라서 직접 처리)
  if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); $("#askDlg").close("ok"); }
});

function esc(s) { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; }
// "A · B · C" 대신 구분선으로 나눈 메타 정보
const meta = parts => `<span class="meta">${parts.filter(Boolean).map(p => `<span>${esc(p)}</span>`).join("")}</span>`;

/* ── 과목 색: 서버가 과목마다 고정한 번호(data/subject_colors.json) → --s0~--s7. 사이드바 우클릭으로 바꿈 ── */
// 지워진 과목(기록에만 남은 것)은 회색
const subjColor = name => { const s = state.subjects.find(x => x.name === name); return s ? `var(--s${s.color ?? 0})` : "var(--muted)"; };
// 과목 색을 쓰는 요소에 붙이는 속성. 색을 바꾸면 paintSubject가 화면을 다시 그리지 않고 data-sc로 찾아 칠한다
const subjAttr = name => name ? `data-sc="${esc(name)}" style="--c:${subjColor(name)}"` : "";
const subjDot = name => name ? `<i class="sdot" ${subjAttr(name)}></i>` : "";
const subjTag = name => `<span class="tag subj-tag" ${subjAttr(name)}><i class="sdot"></i>${esc(name)}</span>`;
// 질문 창 머리줄의 색 점: 과목이 없으면 숨김
function setDot(el, name) {
  el.hidden = !name;
  if (!name) return;
  el.dataset.sc = name; el.style.setProperty("--c", subjColor(name));
}
// 자료가 아직 없는 과목 칩: 흐리게 보이고, 누르면 자료부터 넣으라고 알려 준다 (캘린더·스튜디오)
const emptySubjChip = s => `<button class="cal-chip nofiles" data-empty="${esc(s.name)}" ${subjAttr(s.name)}
  title="${esc(s.name)}: 아직 자료가 없어요"><i></i>${esc(s.name)}<span class="c">자료 없음</span></button>`;
function bindEmptyChips(box) {
  box.querySelectorAll("[data-empty]").forEach(b => b.onclick = () => toast(`먼저 「${b.dataset.empty}」에 자료를 넣어주세요. 사이드바 과목 이름 위로 파일을 끌어다 놓으면 돼요`, 4000));
}
function paintSubject(name) {
  document.querySelectorAll("[data-sc]").forEach(el => { if (el.dataset.sc === name) el.style.setProperty("--c", subjColor(name)); });
}

// 답변에 그대로 둬도 되는 HTML 태그 (소문자만). <s>는 취소선보다 문장 시작 토큰으로 더 자주 나와서 뺀다
const SAFE_TAGS = new Set("br hr sub sup b i u em strong mark small kbd code pre span div p ul ol li table thead tbody tr th td details summary blockquote a img del ins".split(" "));
function md(text) {
  if (window.marked && window.DOMPurify) {
    // 수식($$...$$, $...$, \[...\], \(...\))은 마크다운 처리 전에 빼두었다가 KaTeX로 그려서 다시 넣는다
    // 그림: ```mermaid 블록 → 다이어그램, [[원본: 파일.pdf p.N | 설명]] → 원본 쪽 이미지 (figure 스킬 참고)
    const math = [];
    const keep = (tex, display) => { math.push([tex, display]); return `@@MATH${math.length - 1}@@`; };
    let src = text
      .replace(/```(?:mermaid|plot)(?![\s\S]*```)[\s\S]*$/, () => keep("", "mmd-wait"))  // 아직 받는 중인(닫히지 않은) 다이어그램·그래프
      .replace(/```[\s\S]*?```|`[^`\n]*`/g, m => keep(m, null))
      .replace(PAGE_FIG_RE, (_, name, page, cap) => keep({ name: name.trim(), page, cap: (cap || "").trim() }, "page"))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => keep(t, true))
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, t) => keep(t, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, t) => keep(t, false))
      .replace(/(^|[^\\$])\$([^\s$](?:[^$\n]*?[^\s$])?)\$(?!\d)/g, (_, pre, t) => pre + keep(t, false))
      // <X>·<Y>(센티널 토큰)·<s>·</s>·<UNK>·<exam>처럼 HTML 태그가 아닌 꺾쇠는 글자로 보이게 (안 하면 DOMPurify가 지워 버림)
      .replace(/<(\/?)([A-Za-z][\w-]*)([^<>]*)>/g, (m, sl, tag, rest) => SAFE_TAGS.has(tag) ? m : `&lt;${sl}${tag}${rest}&gt;`)
      // 한국어: "**용어(term)**입니다"처럼 닫는 ** 뒤에 조사가 붙으면 마크다운 규칙상 굵게가 안 됨 → 직접 처리
      .replace(/\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*/g, "<strong>$1</strong>")
      // "0~9", "1~7주차"의 ~가 취소선(~text~)으로 바뀌지 않게 (의도한 취소선 ~~ 은 그대로)
      .replace(/(?<!~)~(?!~)/g, "\\~");
    let html = DOMPurify.sanitize(marked.parse(src, { breaks: true }));
    return linkCites(html.replace(/@@MATH(\d+)@@/g, (_, i) => {
      const [tex, display] = math[+i];
      if (display === "page") return pageFig(tex);
      if (display === "mmd-wait") return '<div class="fig mmd wait"><span class="typing">그림 그리는 중</span></div>';
      if (display === null && /^```plot\s*\n/.test(tex)) return plotFig(tex.replace(/^```plot\s*\n/, "").replace(/```$/, "").trim());
      if (display === null && /^```mermaid\s*\n/.test(tex)) return mermaidFig(tex.replace(/^```mermaid\s*\n/, "").replace(/```$/, "").trim());
      if (display === null) return DOMPurify.sanitize(tex.startsWith("```") ? marked.parse(tex) : marked.parseInline(tex));
      if (!window.katex) { const d = document.createElement("span"); d.textContent = display ? `$$${tex}$$` : `$${tex}$`; return d.innerHTML; }
      return katex.renderToString(tex, { displayMode: display, throwOnError: false, trust: false });
    }));
  }
  const d = document.createElement("div"); d.textContent = text; return linkCites(d.innerHTML.replace(/\n/g, "<br>"));
}
