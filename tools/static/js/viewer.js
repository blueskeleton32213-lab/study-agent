// 출처 보기 패널
/* ── 출처 보기 패널 ── */
let vw = null; // { info, page, hint }
async function openViewer(name, page, hint) {
  const panel = $("#viewer");
  panel.hidden = false; document.body.classList.add("viewing"); applyVwMode();
  $("#vwTitle").textContent = name; $("#vwBody").innerHTML = '<div class="vw-msg typing">불러오는 중</div>';
  $("#vwPage").textContent = ""; $("#vwPrev").disabled = $("#vwNext").disabled = true;
  try {
    const info = await (await api(`/api/source?name=${encodeURIComponent(name)}${current ? `&subject=${encodeURIComponent(current)}` : ""}`)).json();
    vw = { info, page: Math.min(Math.max(parseInt(page) || 0, 0), info.count), hint };
    if (!vw.page && info.kind === "pdf") vw.page = 1;
    $("#vwTitle").textContent = info.name; $("#vwTitle").title = info.path;
    markOpenFile();
    showViewerPage();
  } catch (e) { vw = null; $("#vwBody").innerHTML = `<div class="vw-msg">${esc(e.message)}</div>`; }
}
async function showViewerPage() {
  const { info } = vw, body = $("#vwBody");
  const unit = info.kind === "pdf" ? "쪽" : info.kind === "pptx" ? "슬라이드" : "구간";
  if (info.kind === "pdf") {
    $("#vwPage").textContent = `${vw.page} / ${info.count}쪽`;
    const img = new Image(); img.className = "vw-img"; img.alt = `${info.name} ${vw.page}쪽`;
    img.title = "클릭한 곳을 크게 보거나 다시 맞춰요 · Ctrl+휠로 커서 위치 확대·축소 · 확대하면 끌어서 옮겨 보기";
    img.draggable = false;
    img.onclick = e => {
      if (vwDrag?.justPanned || vwSel) return;
      setVwZoom(vwZoom === "width" || vwZoom === "page" ? 2 : "width", { x: e.clientX, y: e.clientY });
    };
    img.onpointerdown = e => vwSel ? vwSelStart(e) : vwPanStart(e);
    img.onpointermove = e => vwSel ? vwSelMove(e) : vwPanMove(e);
    img.onpointerup = e => vwSel ? vwSelEnd(e) : vwPanEnd(e);
    img.onpointercancel = e => vwSel ? vwSelCancel() : vwPanEnd(e);
    img.onerror = () => body.innerHTML = '<div class="vw-msg">이 쪽을 불러오지 못했어요. 원본 열기로 확인해 주세요.</div>';
    img.src = `/api/page?path=${encodeURIComponent(info.path)}&page=${vw.page}`;
    body.innerHTML = '<div class="vw-msg typing vw-loading">쪽을 그리는 중</div>'; body.append(img);
    img.onload = () => body.querySelector(".vw-loading")?.remove();
    applyVwZoom();
  } else {
    body.innerHTML = '<div class="vw-msg typing">불러오는 중</div>';
    try {
      const q = vw.page ? `n=${vw.page}` : `q=${encodeURIComponent(vw.hint || "")}`;
      const r = await (await api(`/api/section?path=${encodeURIComponent(info.path)}&${q}`)).json();
      if (!vw.page) vw.page = parseInt(r.title.match(/\d+/)?.[0]) || 1;
      $("#vwPage").textContent = `${unit} ${vw.page} / ${info.count}`;
      body.innerHTML = `<p class="vw-note">${info.kind === "pptx" ? "슬라이드" : "Word 문서"}는 이미지로 보여줄 수 없어서 추출한 글을 보여줘요. 원래 모양은 원본 열기로 확인하세요.</p>
        <div class="vw-sec-title">${esc(r.title)}</div><div class="bubble md vw-text vw-target">${md(r.text)}</div>
        ${(r.more || []).map(s => `<div class="vw-sec-title sub">${esc(s.title)}</div><div class="bubble md vw-text">${md(s.text)}</div>`).join("")}`;
    } catch (e) { body.innerHTML = `<div class="vw-msg">${esc(e.message)}</div>`; }
    applyVwZoom();
  }
  body.scrollTop = 0;
  $("#vwPrev").disabled = vw.page <= 1; $("#vwNext").disabled = vw.page >= info.count;
  $("#vwAsk").hidden = info.kind !== "pdf";  // PPTX·Word는 글이라 문장을 드래그하면 바로 물어볼 수 있다
  if (info.kind !== "pdf") setVwSel(false);
}
function closeViewer() {
  setVwSel(false);
  vw = null; $("#viewer").hidden = true; $("#vwShade").hidden = true;
  document.body.classList.remove("viewing", "vw-big"); markOpenFile();
}

/* 크게 보기(가운데 큰 창, 기본) ↔ 옆에 두기(오른쪽 패널) — 마지막 선택을 기억 */
let vwBig = store.get("vwBig", true);
function applyVwMode() {
  $("#viewer").classList.toggle("big", vwBig);
  $("#vwShade").hidden = !vwBig || $("#viewer").hidden;
  document.body.classList.toggle("vw-big", vwBig && !$("#viewer").hidden);
  const b = $("#vwMode");
  b.innerHTML = icon(vwBig ? "panel" : "expand");
  b.title = vwBig ? "옆에 두고 답변과 나란히 보기" : "가운데 크게 보기";
  applyVwZoom();
}
/* 배율: "width"(폭 맞춤) · "page"(한 쪽 전체) · 숫자(폭 맞춤 대비 배율) — 쪽을 넘겨도 유지 */
let vwZoom = store.get("vwZoom", "width");
function applyVwZoom() {
  const body = $("#vwBody"), img = body.querySelector(".vw-img");
  const z = typeof vwZoom === "number" ? vwZoom : 1;
  $("#vwZ").textContent = vwZoom === "width" ? "폭 맞춤" : vwZoom === "page" ? "쪽 전체" : `${Math.round(vwZoom * 100)}%`;
  body.style.setProperty("--vw-font", z);
  body.style.setProperty("--vw-h", `${body.clientHeight - 40}px`);
  if (img) {
    img.classList.toggle("fitp", vwZoom === "page");
    img.classList.toggle("zoomed", z > 1);
    img.style.width = vwZoom === "page" ? "" : `${z * 100}%`;
  }
}
/* at: 화면 좌표 {x, y} — 그 점 아래 있던 곳이 확대 뒤에도 그 자리에 남는다 (없으면 보이는 영역 가운데) */
function setVwZoom(z, at) {
  if (typeof z === "number") z = Math.round(Math.min(4, Math.max(.5, z)) * 100) / 100;
  if (z === 1) z = "width";
  const body = $("#vwBody"), img = body.querySelector(".vw-img");
  if (!img || !img.offsetWidth) {  // 글 구간: 스크롤 비율 유지
    const rx = body.scrollLeft / Math.max(1, body.scrollWidth - body.clientWidth), ry = body.scrollTop / Math.max(1, body.scrollHeight - body.clientHeight);
    vwZoom = z; store.set("vwZoom", z); applyVwZoom();
    body.scrollLeft = rx * (body.scrollWidth - body.clientWidth); body.scrollTop = ry * (body.scrollHeight - body.clientHeight);
    return;
  }
  if (!at) { const b = body.getBoundingClientRect(); at = { x: b.left + b.width / 2, y: b.top + b.height / 2 }; }
  const r0 = img.getBoundingClientRect();
  const fx = Math.min(1, Math.max(0, (at.x - r0.left) / r0.width)), fy = Math.min(1, Math.max(0, (at.y - r0.top) / r0.height));
  vwZoom = z; store.set("vwZoom", z); applyVwZoom();
  const r1 = img.getBoundingClientRect();
  body.scrollLeft += r1.left + fx * r1.width - at.x;
  body.scrollTop += r1.top + fy * r1.height - at.y;
}
function stepVwZoom(dir, at) {
  let cur = typeof vwZoom === "number" ? vwZoom : 1;
  const img = $("#vwBody .vw-img");
  if (vwZoom === "page" && img) cur = img.offsetWidth / Math.max(1, $("#vwBody").clientWidth - 2 * parseFloat(getComputedStyle($("#vwBody")).paddingLeft));
  setVwZoom(dir > 0 ? cur * 1.25 : cur / 1.25, at);
}
/* 확대한 쪽은 끌어서 옮겨 보기 — 조금이라도 끌었으면 놓을 때 클릭(배율 전환)으로 치지 않는다 */
let vwDrag = null;
function vwPanStart(e) {
  const body = $("#vwBody");
  if (e.button !== 0 || (body.scrollWidth <= body.clientWidth && body.scrollHeight <= body.clientHeight)) return;
  vwDrag = { x: e.clientX, y: e.clientY, sl: body.scrollLeft, st: body.scrollTop, moved: false, id: e.pointerId };
}
function vwPanMove(e) {
  if (!vwDrag || e.pointerId !== vwDrag.id) return;
  const dx = e.clientX - vwDrag.x, dy = e.clientY - vwDrag.y, body = $("#vwBody");
  if (!vwDrag.moved && Math.hypot(dx, dy) < 4) return;
  if (!vwDrag.moved) { vwDrag.moved = true; body.classList.add("panning"); e.target.setPointerCapture?.(e.pointerId); }
  body.scrollLeft = vwDrag.sl - dx; body.scrollTop = vwDrag.st - dy;
}
function vwPanEnd() {
  if (!vwDrag) return;
  if (vwDrag.moved) { vwDrag.justPanned = true; setTimeout(() => { vwDrag = null; }, 0); } else vwDrag = null;
  $("#vwBody").classList.remove("panning");
}
window.addEventListener("resize", () => { if (!$("#viewer").hidden) applyVwZoom(); });
/* 영역 질문: PDF 쪽에서 네모로 끌어 잡은 부분(글자 + 그림)을 질문 창으로 물어본다.
   버튼(또는 Q)으로 켜면 커서가 십자로 바뀌고, 한 번 잡으면 꺼진다. 잡는 동안엔 끌어서 옮기기·클릭 확대를 안 한다 */
let vwSel = false, vwBox = null;
function setVwSel(on) {
  vwSel = !!on && vw?.info.kind === "pdf";
  $("#vwAsk").classList.toggle("on", vwSel); $("#vwAsk").setAttribute("aria-pressed", String(vwSel));
  $("#vwBody").classList.toggle("selecting", vwSel);
  if (!vwSel) vwSelCancel();
}
function vwSelStart(e) {
  if (e.button !== 0) return;
  e.preventDefault(); e.target.setPointerCapture?.(e.pointerId);
  const el = document.createElement("div"); el.className = "vw-selbox"; document.body.append(el);
  vwBox = { x: e.clientX, y: e.clientY, img: e.target, el };
  vwSelMove(e);
}
function vwSelRect(e) {  // 잡은 네모를 쪽 이미지 중 보이는 부분 안으로 자른 화면 좌표 (확대했으면 보이는 곳까지만)
  const r = vwBox.img.getBoundingClientRect(), v = $("#vwBody").getBoundingClientRect();
  const L = Math.max(r.left, v.left), R = Math.min(r.right, v.right), T = Math.max(r.top, v.top), B = Math.min(r.bottom, v.bottom);
  const cx = x => Math.min(R, Math.max(L, x)), cy = y => Math.min(B, Math.max(T, y));
  const x0 = cx(Math.min(vwBox.x, e.clientX)), x1 = cx(Math.max(vwBox.x, e.clientX));
  const y0 = cy(Math.min(vwBox.y, e.clientY)), y1 = cy(Math.max(vwBox.y, e.clientY));
  return { x0, y0, x1, y1, r };
}
function vwSelMove(e) {
  if (!vwBox) return;
  const { x0, y0, x1, y1 } = vwSelRect(e);
  Object.assign(vwBox.el.style, { left: x0 + "px", top: y0 + "px", width: x1 - x0 + "px", height: y1 - y0 + "px" });
}
function vwSelCancel() { vwBox?.el.remove(); vwBox = null; }
async function vwSelEnd(e) {
  if (!vwBox) return;
  const { x0, y0, x1, y1, r } = vwSelRect(e);
  vwSelCancel();
  if (x1 - x0 < 12 || y1 - y0 < 12) return toast("궁금한 부분을 네모로 끌어서 잡아 주세요");
  const rect = [(x0 - r.left) / r.width, (y0 - r.top) / r.height, (x1 - r.left) / r.width, (y1 - r.top) / r.height];
  const { info, page } = vw;
  setVwSel(false);
  let c;
  try { c = await (await api("/api/clip", { method: "POST", body: JSON.stringify({ path: info.path, page, rect }) })).json(); }
  catch (err) { return toast("그 부분을 가져오지 못했어요: " + err.message); }
  openAsk({ text: c.text || "(글자가 없는 그림·수식 부분)", where: "원본 보기", context: "", subject: info.path.split("/")[0], solving: false,
            scope: { key: `viewer:${info.path}`, label: `원본 · ${info.name}` }, cites: [`${info.name} p.${page}`],
            image: c.image, png: c.png, keep: c.keep });
}
$("#vwAsk").onclick = () => setVwSel(!vwSel);

function stepViewer(d) { if (vw && vw.page + d >= 1 && vw.page + d <= vw.info.count) { vw.page += d; showViewerPage(); } }
