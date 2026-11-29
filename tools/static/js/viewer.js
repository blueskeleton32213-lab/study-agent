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
      if (vwDrag?.justPanned) return;
      setVwZoom(vwZoom === "width" || vwZoom === "page" ? 2 : "width", { x: e.clientX, y: e.clientY });
    };
    img.onpointerdown = vwPanStart; img.onpointermove = vwPanMove;
    img.onpointerup = img.onpointercancel = vwPanEnd;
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
}
function closeViewer() {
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
function stepViewer(d) { if (vw && vw.page + d >= 1 && vw.page + d <= vw.info.count) { vw.page += d; showViewerPage(); } }
