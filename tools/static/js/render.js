// 그림·계산 그래프(plot)·출처 링크
/* ── 그림 ── */
const attr = s => esc(s).replace(/"/g, "&quot;");
const PAGE_FIG_RE = /\[\[\s*원본\s*[:：]\s*([^\]|\n]+?\.pdf)\s*,?\s*(?:pp?\.?|쪽)?\s*(\d+)\s*쪽?\s*(?:\|\s*([^\]\n]*?))?\s*\]\]/gi;
// 원본 PDF 쪽 그림: 누르면 오른쪽 원본 창에서 크게 연다
function pageFig({ name, page, cap }) {
  const q = `name=${encodeURIComponent(name)}&page=${page}${current ? `&subject=${encodeURIComponent(current)}` : ""}`;
  return `<figure class="fig pg"><a class="fig-open" href="#" data-name="${attr(name)}" data-page="${page}" title="눌러서 원본 크게 보기">` +
    `<img src="/api/pageimg?${q}" alt="${attr(name)} p.${page}" loading="lazy"></a>` +
    `<figcaption>${cap ? `<span class="fig-cap">${esc(cap)}</span>` : ""}<span class="fig-src">원본 · ${esc(name)} p.${page}</span></figcaption></figure>`;
}
document.addEventListener("error", e => {  // 없는 쪽·PDF 아닌 자료 → 그림 자리를 안내 문구로
  if (e.target.matches?.(".fig.pg img")) e.target.closest(".fig").classList.add("broken");
}, true);

// mermaid 다이어그램: 처음 필요할 때 라이브러리를 불러오고, 그린 결과는 원문별로 기억한다
// (답변이 흘러들어오는 동안 md()가 계속 다시 그려도 깜빡이지 않게)
const mmdCache = new Map();
let mmdLib = null, mmdSeq = 0;
function mermaidFig(code) {
  const hit = mmdCache.get(code);
  if (hit) return `<div class="fig mmd" data-src="${attr(code)}">${hit}</div>`;
  return `<div class="fig mmd pending" data-src="${attr(code)}"><span class="typing">그림 그리는 중</span></div>`;
}
function loadMermaid() {
  return mmdLib ||= new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/mermaid.min.js";
    s.onload = () => ok(window.mermaid); s.onerror = () => { mmdLib = null; fail(new Error("mermaid를 불러오지 못했어요")); };
    document.head.append(s);
  });
}
function mermaidTheme() {
  const v = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  return {
    startOnLoad: false, securityLevel: "strict", theme: "base",
    flowchart: { htmlLabels: true, curve: "basis", padding: 12 }, sequence: { useMaxWidth: true },
    themeVariables: {
      fontFamily: v("--sans"), fontSize: "15px", darkMode: document.documentElement.dataset.theme !== "day",
      background: v("--surface"), primaryColor: v("--raised"), primaryTextColor: v("--ink"), primaryBorderColor: v("--rule-strong"),
      secondaryColor: v("--sunk"), tertiaryColor: v("--surface"), lineColor: v("--muted"), textColor: v("--ink"),
      clusterBkg: v("--sunk"), clusterBorder: v("--rule-strong"), edgeLabelBackground: v("--surface"),
      noteBkgColor: v("--amber-soft"), noteTextColor: v("--ink"), noteBorderColor: v("--amber"),
      actorBkg: v("--raised"), actorBorder: v("--rule-strong"), actorTextColor: v("--ink"), signalColor: v("--ink-2"), signalTextColor: v("--ink"),
    },
  };
}
let mmdBusy = false;
async function paintMermaid() {
  if (mmdBusy) return; mmdBusy = true;
  try {
    let el;
    while ((el = document.querySelector(".fig.mmd.pending"))) {
      const code = el.dataset.src;
      let svg = mmdCache.get(code);
      if (!svg) {
        try {
          const m = await loadMermaid(); m.initialize(mermaidTheme());
          const id = `mmd${++mmdSeq}`;
          try { svg = (await m.render(id, code)).svg; }
          finally { document.getElementById(id)?.remove(); document.getElementById(`d${id}`)?.remove(); }
        } catch (e) {
          svg = `<div class="mmd-err">그림을 그리지 못했어요 — 원문을 보여줄게요</div><pre><code>${esc(code)}</code></pre>`;
          if (/불러오지/.test(e.message)) { document.querySelectorAll(".fig.mmd.pending").forEach(x => { x.classList.remove("pending"); x.innerHTML = svg; }); break; }
        }
        mmdCache.set(code, svg);
      }
      document.querySelectorAll(".fig.mmd.pending").forEach(x => { if (x.dataset.src === code) { x.classList.remove("pending"); x.innerHTML = svg; } });
    }
  } finally { mmdBusy = false; }
}
new MutationObserver(() => { if (document.querySelector(".fig.mmd.pending")) paintMermaid(); })
  .observe(document.body, { childList: true, subtree: true });
function repaintMermaid() {  // 낮/밤 바꾸면 색을 다시 입힌다
  mmdCache.clear();
  document.querySelectorAll(".fig.mmd[data-src]").forEach(x => { x.classList.add("pending"); });
  paintMermaid();
}

/* ── 계산 그래프: ```plot {JSON} 블록 → 앱이 값을 계산해서 SVG로 그린다 (figure 스킬 참고) ──
   AI는 식·범위·축 이름만 쓰고 그림은 보지 않는다 → 토큰이 적다. 색은 CSS 변수라 낮/밤을 따라간다.
   식은 eval 없이 직접 만든 파서로 계산한다 (강의자료에 숨은 글이 코드를 실행하지 못하게). 복소수 지원: H(e^{jω}) 등 */
const PLOT_FN = (() => {
  const C = (re, im = 0) => [re, im], R = z => z[0];
  const add = (a, b) => C(a[0] + b[0], a[1] + b[1]), sub = (a, b) => C(a[0] - b[0], a[1] - b[1]);
  const mul = (a, b) => C(a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]);
  const div = (a, b) => { const d = b[0] * b[0] + b[1] * b[1]; return C((a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d); };
  const abs = z => Math.hypot(z[0], z[1]), arg = z => Math.atan2(z[1], z[0]);
  const exp = z => { const r = Math.exp(z[0]); return C(r * Math.cos(z[1]), r * Math.sin(z[1])); };
  const log = z => C(Math.log(abs(z)), arg(z));
  const pow = (a, b) => {
    if (!a[1] && !b[1] && (a[0] >= 0 || Number.isInteger(b[0]))) return C(Math.pow(a[0], b[0]));
    if (!a[0] && !a[1]) return C(0);
    return exp(mul(b, log(a)));
  };
  const sin = z => C(Math.sin(z[0]) * Math.cosh(z[1]), Math.cos(z[0]) * Math.sinh(z[1]));
  const cos = z => C(Math.cos(z[0]) * Math.cosh(z[1]), -Math.sin(z[0]) * Math.sinh(z[1]));
  const real = f => (...a) => C(f(...a.map(R)));
  const fact = n => { n = Math.round(n); if (n < 0) return NaN; let r = 1; for (let i = 2; i <= n; i++) r *= i; return r; };
  return {
    ops: { add, sub, mul, div, pow, neg: z => C(-z[0], -z[1]) },
    fns: {
      sin, cos, tan: z => div(sin(z), cos(z)), exp, log, ln: log, log10: z => div(log(z), C(Math.LN10)), log2: z => div(log(z), C(Math.LN2)),
      sqrt: z => pow(z, C(0.5)), abs: z => C(abs(z)), arg: z => C(arg(z)), angle: z => C(arg(z)), phase: z => C(arg(z)),
      real: z => C(z[0]), imag: z => C(z[1]), conj: z => C(z[0], -z[1]),
      sinc: real(x => x === 0 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x)),  // numpy처럼 sin(πx)/(πx)
      sign: real(Math.sign), floor: real(Math.floor), ceil: real(Math.ceil), round: real(Math.round),
      atan: real(Math.atan), asin: real(Math.asin), acos: real(Math.acos), atan2: real(Math.atan2),
      sinh: real(Math.sinh), cosh: real(Math.cosh), tanh: real(Math.tanh),
      min: real(Math.min), max: real(Math.max), mod: real((a, b) => ((a % b) + b) % b),
      step: real(x => x >= 0 ? 1 : 0), u: real(x => x >= 0 ? 1 : 0), delta: real(x => Math.abs(x) < 1e-9 ? 1 : 0),
      rect: real(x => Math.abs(x) <= 0.5 ? 1 : 0), tri: real(x => Math.max(0, 1 - Math.abs(x))),
      fact: real(fact), comb: real((n, k) => fact(n) / (fact(k) * fact(n - k))),
      normpdf: real((x, m = 0, s = 1) => Math.exp(-((x - m) ** 2) / (2 * s * s)) / (s * Math.sqrt(2 * Math.PI))),
      normcdf: real((x, m = 0, s = 1) => { const t = (x - m) / (s * Math.SQRT2), a = Math.abs(t), k = 1 / (1 + 0.3275911 * a);
        const e = 1 - (((((1.061405429 * k - 1.453152027) * k) + 1.421413741) * k - 0.284496736) * k + 0.254829592) * k * Math.exp(-a * a);
        return 0.5 * (1 + (t < 0 ? -e : e)); }),
      exppdf: real((x, l = 1) => x < 0 ? 0 : l * Math.exp(-l * x)),
      poisson: real((k, l) => k < 0 || !Number.isInteger(Math.round(k)) ? 0 : Math.exp(-l) * l ** Math.round(k) / fact(k)),
      binom: real((k, n, p) => k < 0 || k > n ? 0 : fact(n) / (fact(k) * fact(n - k)) * p ** k * (1 - p) ** (n - k)),
    },
    consts: { pi: C(Math.PI), "π": C(Math.PI), e: C(Math.E), j: C(0, 1), i: C(0, 1), inf: C(Infinity) },
  };
})();
function plotParse(src, vars) {  // 식 → (값들) => [re, im] 함수. 허용 안 된 이름·기호면 오류
  const toks = String(src).match(/\d+\.?\d*(?:e[+-]?\d+)?|\.\d+(?:e[+-]?\d+)?|[A-Za-zωπθ_][A-Za-z0-9ωπθ_]*|\*\*|[-+*/^(),]|\S/gi) || [];
  let p = 0;
  const peek = () => toks[p], take = t => { if (toks[p] !== t) throw new Error(`'${t}'가 필요해요 (${src})`); p++; };
  const { ops, fns, consts } = PLOT_FN;
  const num = () => {
    const t = toks[p++];
    if (t === undefined) throw new Error(`식이 끝났어요 (${src})`);
    if (/^[\d.]/.test(t)) { const v = +t; return () => [v, 0]; }
    if (t === "(") { const e = expr(); take(")"); return e; }
    if (/^[A-Za-zωπθ_]/.test(t)) {
      if (peek() === "(") {
        const f = fns[t.toLowerCase()]; if (!f) throw new Error(`모르는 함수: ${t}`);
        p++; const args = [];
        if (peek() !== ")") { args.push(expr()); while (peek() === ",") { p++; args.push(expr()); } }
        take(")"); return env => f(...args.map(a => a(env)));
      }
      if (vars.includes(t)) return env => env[t];
      const c = consts[t] ?? consts[t.toLowerCase()]; if (c) return () => c;
      throw new Error(`모르는 이름: ${t} (변수는 ${vars.join(", ")})`);
    }
    throw new Error(`쓸 수 없는 기호: ${t}`);
  };
  const power = () => { const b = num(); if (peek() === "^" || peek() === "**") { p++; const e = unary(); return env => ops.pow(b(env), e(env)); } return b; };
  const unary = () => { if (peek() === "-") { p++; const a = unary(); return env => ops.neg(a(env)); } if (peek() === "+") { p++; return unary(); } return power(); };
  const term = () => { let a = unary(); while (peek() === "*" || peek() === "/") { const o = toks[p++] === "*" ? ops.mul : ops.div, l = a, r = unary(); a = env => o(l(env), r(env)); } return a; };
  const expr = () => { let a = term(); while (peek() === "+" || peek() === "-") { const o = toks[p++] === "+" ? ops.add : ops.sub, l = a, r = term(); a = env => o(l(env), r(env)); } return a; };
  const f = expr(); if (p < toks.length) throw new Error(`이해하지 못한 부분: ${toks.slice(p).join("")} (${src})`);
  return f;
}
const plotNum = v => typeof v === "number" ? v : plotParse(v, [])({})[0];
function plotTicks(lo, hi, piMode) {
  const span = hi - lo || 1;
  if (piMode) {
    const steps = [1 / 8, 1 / 4, 1 / 2, 1, 2, 4, 8].map(s => s * Math.PI), st = steps.find(s => span / s <= 8) || steps.at(-1);
    const out = []; for (let v = Math.ceil(lo / st - 1e-9) * st; v <= hi + 1e-9; v += st) out.push(v); return { vals: out, fmt: piLabel };
  }
  const raw = span / 6, mag = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const out = []; for (let v = Math.ceil(lo / st - 1e-9) * st; v <= hi + 1e-9 * span; v += st) out.push(Math.abs(v) < st * 1e-9 ? 0 : v);
  return { vals: out, fmt: v => +v.toPrecision(4) + "" };
}
function piLabel(v) {
  const q = Math.round(v / Math.PI * 8); if (!q) return "0";
  let n = q, d = 8; const g = (a, b) => b ? g(b, a % b) : a, k = g(Math.abs(n), d); n /= k; d /= k;
  const s = n < 0 ? "−" : "", a = Math.abs(n);
  return `${s}${a === 1 ? "" : a}π${d === 1 ? "" : "/" + d}`;
}
const plotCache = new Map();
function plotFig(code) {
  if (plotCache.has(code)) return plotCache.get(code);
  let html;
  try { html = `<figure class="fig plot">${plotSvg(JSON.parse(code))}</figure>`; }
  catch (e) { html = `<div class="fig mmd"><div class="mmd-err">그래프를 그리지 못했어요 — ${esc(e.message)}</div><pre><code>${esc(code)}</code></pre></div>`; }
  plotCache.set(code, html); return html;
}
function plotSvg(spec) {
  const X = spec.x || {}, v = X.var || "x", vars = [...new Set([v, "x"])];
  const xlo = plotNum(X.from ?? 0), xhi = plotNum(X.to ?? 1), disc = !!X.discrete, xlog = X.scale === "log";
  if (!(xhi > xlo)) throw new Error("x 범위(from < to)를 확인해 주세요");
  if (xlog && xlo <= 0) throw new Error("로그 x축은 from이 0보다 커야 해요");
  const piMode = X.ticks === "pi" || (X.ticks !== "num" && /pi|π/i.test(`${X.from} ${X.to}`));
  const n = Math.min(2000, Math.max(20, X.n || 500));
  const xs = disc ? Array.from({ length: Math.floor(xhi) - Math.ceil(xlo) + 1 }, (_, i) => Math.ceil(xlo) + i)
    : Array.from({ length: n }, (_, i) => xlog ? xlo * (xhi / xlo) ** (i / (n - 1)) : xlo + (xhi - xlo) * i / (n - 1));
  if (disc && xs.length > 400) throw new Error("이산 신호는 400개까지 그려요");
  const panels = (spec.panels || [{ y: spec.y, lines: spec.lines }]).slice(0, 4);
  const W = 640, ML = 58, MR = 16, PH = panels.length > 1 ? 210 : 260, top0 = spec.title ? 30 : 12, gap = 26, MB = 44;
  const H = top0 + panels.length * PH + (panels.length - 1) * gap + MB;
  const sx = xv => ML + (W - ML - MR) * (xlog ? Math.log(xv / xlo) / Math.log(xhi / xlo) : (xv - xlo) / (xhi - xlo));
  const marks = (spec.marks || []).map(m => ({ x: plotNum(m.x), label: m.label || "" }));
  let out = "", legend = [];
  const t = s => esc(String(s ?? ""));
  panels.forEach((pn, pi) => {
    const Y = pn.y || {}, scale = Y.scale || "linear", y0 = top0 + pi * (PH + gap), y1 = y0 + PH;
    const series = (pn.lines || []).slice(0, 6).map((ln, k) => {
      let ys;
      if (Array.isArray(ln.points)) {
        const pts = ln.points.filter(q => Array.isArray(q) && q.length >= 2).map(q => [+q[0], +q[1]]);
        return { label: ln.label, pts, k, stem: disc || ln.stem, table: true };
      }
      const f = plotParse(ln.f ?? ln.y ?? "", vars);
      ys = xs.map(xv => { const z = f({ [v]: [xv, 0], x: [xv, 0] }); return Math.abs(z[1]) > 1e-9 * Math.max(1, Math.abs(z[0])) ? Math.hypot(z[0], z[1]) : z[0]; });
      return { label: ln.label, pts: xs.map((xv, i) => [xv, ys[i]]), k, stem: disc || ln.stem };
    });
    if (!series.length) throw new Error("그릴 선(lines)이 없어요");
    const tr = y => scale === "db" ? 20 * Math.log10(Math.abs(y)) : scale === "log" ? (y > 0 ? Math.log10(y) : NaN) : y;
    series.forEach(s => s.pts = s.pts.map(([a, b]) => [a, tr(b)]));
    const fin = series.flatMap(s => s.pts.map(q => q[1])).filter(Number.isFinite).sort((a, b) => a - b);
    if (!fin.length) throw new Error("계산된 값이 모두 무한대·정의되지 않음이에요");
    const yIn = q => scale === "log" ? Math.log10(plotNum(q)) : plotNum(q);  // y.from/to: dB 축이면 dB 값 그대로, log 축이면 원래 값
    let lo = Y.from != null ? yIn(Y.from) : fin[0], hi = Y.to != null ? yIn(Y.to) : fin.at(-1);
    if (Y.from == null && Y.to == null && fin.length > 20) {  // 극점(무한대로 튀는 값) 때문에 나머지가 납작해지지 않게
      const a = fin[Math.floor(fin.length * 0.02)], b = fin[Math.ceil(fin.length * 0.98) - 1], w = b - a || 1;
      if (hi - b > 4 * w) hi = b + 0.15 * w; if (a - lo > 4 * w) lo = a - 0.15 * w;
    }
    if (scale === "db" && Y.from == null) lo = Math.max(lo, hi - 100);
    if (Y.from == null && !disc && lo > 0 && scale === "linear" && lo < hi * 0.35) lo = 0;
    if (disc && scale === "linear") { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi - lo < 1e-12) { lo -= 1; hi += 1; }
    const pad = (hi - lo) * 0.06; if (Y.from == null) lo -= pad; if (Y.to == null) hi += pad;
    const sy = yv => y1 - (y1 - y0) * (yv - lo) / (hi - lo);
    const clip = `pc${plotCache.size}_${pi}`;
    out += `<clipPath id="${clip}"><rect x="${ML}" y="${y0}" width="${W - ML - MR}" height="${PH}"/></clipPath>`;
    out += `<rect class="pf" x="${ML}" y="${y0}" width="${W - ML - MR}" height="${PH}"/>`;
    const yt = plotTicks(lo, hi, false);
    yt.vals.forEach(val => { const yy = sy(val).toFixed(1);
      out += `<line class="pg" x1="${ML}" x2="${W - MR}" y1="${yy}" y2="${yy}"/><text class="pt" x="${ML - 6}" y="${yy}" text-anchor="end" dominant-baseline="middle">${scale === "log" ? "10^" + yt.fmt(val) : yt.fmt(val)}</text>`; });
    const xt = xlog ? { vals: Array.from({ length: Math.floor(Math.log10(xhi)) - Math.ceil(Math.log10(xlo)) + 1 }, (_, i) => 10 ** (Math.ceil(Math.log10(xlo)) + i)), fmt: q => +q.toPrecision(3) + "" }
      : plotTicks(xlo, xhi, piMode);
    xt.vals.forEach(val => { const xx = sx(val).toFixed(1);
      out += `<line class="pg" x1="${xx}" x2="${xx}" y1="${y0}" y2="${y1}"/>` + (pi === panels.length - 1 ? `<text class="pt" x="${xx}" y="${y1 + 16}" text-anchor="middle">${xt.fmt(val)}</text>` : ""); });
    if (lo < 0 && hi > 0) out += `<line class="pz" x1="${ML}" x2="${W - MR}" y1="${sy(0).toFixed(1)}" y2="${sy(0).toFixed(1)}"/>`;
    marks.forEach(m => { if (m.x >= xlo && m.x <= xhi) { const xx = sx(m.x).toFixed(1);
      out += `<line class="pm" x1="${xx}" x2="${xx}" y1="${y0}" y2="${y1}"/>` + (pi === 0 && m.label ? `<text class="pml" x="${+xx + 4}" y="${y0 + 13}">${t(m.label)}</text>` : ""); } });
    series.forEach(s => {
      const cls = `ps s${s.k % 4}`;
      if (s.stem) {
        const base = sy(Math.min(Math.max(0, lo), hi)).toFixed(1);
        s.pts.forEach(([a, b]) => { if (!Number.isFinite(b)) return; const xx = sx(a).toFixed(1), yy = sy(Math.min(Math.max(b, lo), hi)).toFixed(1);
          out += `<line class="${cls}" x1="${xx}" x2="${xx}" y1="${base}" y2="${yy}"/><circle class="${cls} dot" cx="${xx}" cy="${yy}" r="3.4"/>`; });
      } else {
        let d = "", pen = false;
        s.pts.forEach(([a, b], i) => {
          const prev = s.pts[i - 1];  // 극점·불연속(tan 등)에서 세로로 잇지 않는다
          const jump = !s.table && prev && Number.isFinite(prev[1]) && Number.isFinite(b) && Math.abs(b - prev[1]) > 0.4 * (hi - lo);
          if (!Number.isFinite(b) || jump) { pen = false; if (!Number.isFinite(b)) return; }
          d += `${pen ? "L" : "M"}${sx(a).toFixed(1)},${sy(Math.min(Math.max(b, lo - (hi - lo)), hi + (hi - lo))).toFixed(1)}`; pen = true;
        });
        out += `<path class="${cls}" clip-path="url(#${clip})" d="${d}"/>`;
        if (s.table && s.pts.length <= 60) s.pts.forEach(([a, b]) => { if (Number.isFinite(b) && b >= lo && b <= hi) out += `<circle class="${cls} dot" cx="${sx(a).toFixed(1)}" cy="${sy(b).toFixed(1)}" r="3.2"/>`; });
      }
      if (s.label) legend.push([pi, s.k, s.label]);
    });
    const yl = Y.label ? `${Y.label}${scale === "db" && !/db/i.test(Y.label) ? " (dB)" : ""}` : scale === "db" ? "dB" : "";
    if (yl) out += `<text class="pl" transform="translate(14 ${(y0 + y1) / 2}) rotate(-90)" text-anchor="middle">${t(yl)}</text>`;
    const lg = legend.filter(q => q[0] === pi);
    if (lg.length) {
      const tw = s => [...s].reduce((a, ch) => a + (/[ᄀ-ᇿ㄰-㆏가-힯]/.test(ch) ? 12.5 : 7), 0);  // 한글은 넓게
      const lw = Math.min(300, 34 + Math.max(...lg.map(q => tw(String(q[2])))));
      out += `<rect class="plg" x="${W - MR - lw - 6}" y="${y0 + 6}" width="${lw}" height="${lg.length * 18 + 8}" rx="6"/>`;
      lg.forEach(([, k, lab], i) => { const yy = y0 + 19 + i * 18;
        out += `<line class="ps s${k % 4}" x1="${W - MR - lw + 2}" x2="${W - MR - lw + 20}" y1="${yy}" y2="${yy}"/><text class="pt" x="${W - MR - lw + 26}" y="${yy}" dominant-baseline="middle">${t(lab)}</text>`; });
    }
  });
  if (spec.title) out = `<text class="ptl" x="${ML}" y="18">${t(spec.title)}</text>` + out;
  if (X.label) out += `<text class="pl" x="${(ML + W - MR) / 2}" y="${H - 8}" text-anchor="middle">${t(X.label)}</text>`;
  const alt = `${spec.title || "그래프"}: ${(spec.panels || [spec]).flatMap(p => (p.lines || []).map(l => l.label || l.f)).join(", ")}`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${attr(alt)}">${out}</svg>`;
}

/* ── 출처 링크: 실제 자료 파일명과 일치하는 것만 링크로 ── */
let citeRe = null;
function buildCiteRe() {
  const stems = [...new Set(state.subjects.flatMap(s => s.files).map(f => f.replace(/\.[^.]+$/, "")))]
    .sort((a, b) => b.length - a.length)
    .map(s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/[\s_\-]+/g, "[\\s_\\-]*"));
  citeRe = stems.length ? new RegExp(
    `(${stems.join("|")})\\.(?:pdf|pptx|docx|md)` +                                  // 파일명
    `(?:\\s*[,，]?\\s*(?:(?:p|pp|slide|part)\\.?\\s*(\\d+)|(\\d+)\\s*쪽)` +              // p.12 / slide 3 / part 4 / 12쪽
    `|\\s*[,，]\\s*(?![^)\\],，\\n]*\\.(?:pdf|pptx|docx|md))([^)\\],，\\n]{2,30}))?`, "gi") // 번호가 없을 때만: 설명 ("3장 CDF 부분"), 다음 파일명은 제외
    : null;
}
// 긴 출처는 줄여서 보여준다: "Logical Circuits - Lecture 2 Number Systems and Codes.pdf p.9" → "Logical Circuits - Lecture 2… p.9"
function shortCite(full, stem) {
  if (full.length <= 34) return full;
  const loc = full.match(/(?:p|pp|slide|part)\.?\s*\d+|\d+\s*쪽/i)?.[0] || "";
  const s = stem || full;
  const num = s.match(/(?:lecture|week|ch(?:apter)?|챕터|세트|set)\s*[_\-]?\s*\d+|\d+\s*(?:주차|강)/i); // 강의 번호는 꼭 남긴다
  const cut = num && num.index + num[0].length <= 44 ? num.index + num[0].length : 26;
  const base = s.slice(0, cut).replace(/[\s_\-·]+$/, "");
  return `${base}${cut < s.length ? "…" : ""} ${loc}`.trim();
}
const SAME_RE = /같은\s?(?:자료|파일|보고서|문서|PDF|강의노트)\s*,?\s*(?:p|slide|part)\.?\s*(\d+)/g;
function linkCites(html) {
  if (!citeRe || !html) return html;
  const tpl = document.createElement("template"); tpl.innerHTML = html;
  const walker = document.createTreeWalker(tpl.content, NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.parentElement?.closest("code, pre, a, .katex, .cite, .fig") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
  });
  const nodes = []; while (walker.nextNode()) nodes.push(walker.currentNode);
  let last = null;
  for (const node of nodes) {
    const text = node.nodeValue; const parts = []; let pos = 0;
    const hits = [];
    citeRe.lastIndex = 0; let m;
    while ((m = citeRe.exec(text))) hits.push({ i: m.index, len: m[0].length, name: m[1], page: m[2] || m[3] || "", hint: m[2] || m[3] ? "" : (m[4] || "").trim() });
    SAME_RE.lastIndex = 0;
    while ((m = SAME_RE.exec(text))) hits.push({ i: m.index, len: m[0].length, name: null, page: m[1], hint: "" });
    if (!hits.length) continue;
    hits.sort((a, b) => a.i - b.i);
    for (const h of hits) {
      if (h.i < pos) continue;
      const name = h.name ?? last; if (!name) continue;
      last = name;
      parts.push(document.createTextNode(text.slice(pos, h.i)));
      const a = document.createElement("a");
      const full = text.substr(h.i, h.len);
      a.className = "cite"; a.href = "#"; a.textContent = shortCite(full, name);
      a.dataset.name = name; a.dataset.page = h.page; a.dataset.hint = h.hint; a.dataset.full = h.name ? full : `${name} ${full}`;
      a.title = `${full}\n눌러서 원본 보기`;
      parts.push(a); pos = h.i + h.len;
    }
    if (!parts.length) continue;
    parts.push(document.createTextNode(text.slice(pos)));
    node.replaceWith(...parts);
  }
  // 연달아 붙은 출처 「 (A.pdf p.1, B.pdf p.2)」는 앞 공백·괄호까지 한 묶음(span.cites)으로 만든다.
  // 평소엔 묶음째 숨기고(출처를 물어본 답변에서만 보임), 문장을 드래그하면 팝업으로 알려준다
  for (const a of tpl.content.querySelectorAll("a.cite")) {
    if (a.parentElement?.closest(".cites")) continue;
    const take = [a]; let n = a.nextSibling;
    while (n && n.nodeType === 3 && /^[\s,;，·]*$/.test(n.nodeValue) && n.nextSibling?.matches?.("a.cite")) { take.push(n, n.nextSibling); n = n.nextSibling.nextSibling; }
    const g = document.createElement("span"); g.className = "cites"; a.before(g);
    const prev = g.previousSibling, next = take.at(-1).nextSibling;
    const open = prev?.nodeType === 3 && prev.nodeValue.match(/\s*[(（\[]\s*(?:출처\s*[:：]?\s*)?$/);
    const close = next?.nodeType === 3 && next.nodeValue.match(/^[\s,~\-–\dp.쪽]*[)）\]]/i);
    if (open && close) {
      prev.nodeValue = prev.nodeValue.slice(0, prev.nodeValue.length - open[0].length);
      next.nodeValue = next.nodeValue.slice(close[0].length);
      g.append(open[0], ...take, close[0]);
    } else {
      const lead = prev?.nodeType === 3 && !g.parentElement?.matches(".src") && prev.nodeValue.match(/[ \t]+$/);
      if (lead) prev.nodeValue = prev.nodeValue.slice(0, -lead[0].length);
      g.append(lead ? lead[0] : "", ...take);
    }
  }
  return tpl.innerHTML;
}
