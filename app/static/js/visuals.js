/* Visuals page: a pie of the capacity in use now and a stacked step-area of the sub-channel
   sizes over the next 24 hours, for the selected ensemble. Data: core/visuals.py, embedded in
   the page and refreshed from /api/visuals. Names come from the project, so they are always
   inserted with textContent. */
(function () {
"use strict";

const NS = "http://www.w3.org/2000/svg";
const root = document.querySelector("[data-odv]");
if (!root) return;
const tip = root.querySelector("[data-tip]");
let data = JSON.parse(document.getElementById("odv-data").textContent);

function svgEl(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
function htmlEl(tag, cls, text, parent) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  if (parent) parent.appendChild(e);
  return e;
}
const parse = (iso) => new Date(iso).getTime();
const pct = (cu) => (100 * cu / data.total).toFixed(1) + "%";
const pad2 = (n) => String(n).padStart(2, "0");
const hhmm = (ms) => { const d = new Date(ms); return pad2(d.getHours()) + ":" + pad2(d.getMinutes()); };
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/* Fills: a plain colour, or the colour with a dark 45/135 degree hatch (see core/visuals.py). */
function addPatterns(svg, prefix) {
  const defs = svgEl("defs", {}, svg);
  data.services.forEach((s, i) => {
    if (!s.pattern) return;
    const p = svgEl("pattern", {
      id: `${prefix}-${i}`, patternUnits: "userSpaceOnUse", width: 6, height: 6,
      patternTransform: `rotate(${s.pattern === "hatch45" ? 45 : 135})`,
    }, defs);
    svgEl("rect", { width: 6, height: 6, fill: s.color }, p);
    svgEl("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: "rgba(0,0,0,.42)", "stroke-width": 2 }, p);
  });
}
const fillOf = (s, i, prefix) => (s.pattern ? `url(#${prefix}-${i})` : s.color);

function swatch(s, key, parent) {
  const svg = svgEl("svg", { width: 12, height: 12, viewBox: "0 0 12 12", "aria-hidden": "true" }, parent);
  const prefix = `odv-sw-${key}`;
  if (s.pattern) {
    const defs = svgEl("defs", {}, svg);
    const p = svgEl("pattern", { id: prefix, patternUnits: "userSpaceOnUse", width: 4, height: 4,
      patternTransform: `rotate(${s.pattern === "hatch45" ? 45 : 135})` }, defs);
    svgEl("rect", { width: 4, height: 4, fill: s.color }, p);
    svgEl("line", { x1: 0, y1: 0, x2: 0, y2: 4, stroke: "rgba(0,0,0,.42)", "stroke-width": 1.5 }, p);
  }
  svgEl("rect", { width: 12, height: 12, rx: 3, fill: s.pattern ? `url(#${prefix})` : s.color }, svg);
  return svg;
}

/* ---- tooltip ---------------------------------------------------------------------- */
function showTip(build, x, y) {
  tip.replaceChildren();
  build(tip);
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  let left = x + 14, top = y + 14;
  if (left + r.width > window.innerWidth - 8) left = x - r.width - 14;
  if (top + r.height > window.innerHeight - 8) top = Math.max(8, window.innerHeight - r.height - 8);
  tip.style.left = Math.max(8, left) + "px";
  tip.style.top = top + "px";
}
function hideTip() { tip.hidden = true; }
function tipRow(parent, color, value, label) {
  const row = htmlEl("div", "odv-row", null, parent);
  const key = htmlEl("i", "odv-key", null, row);
  key.style.background = color || "transparent";
  htmlEl("b", null, value, row);
  htmlEl("span", null, label, row);
  return row;
}
function anchorOf(e) {
  if (e && e.clientX !== undefined) return [e.clientX, e.clientY];
  const r = e.target.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2];
}

/* ---- legend ----------------------------------------------------------------------- */
function renderLegend() {
  const box = root.querySelector("[data-legend]");
  box.replaceChildren();
  data.services.forEach((s, i) => {
    const item = htmlEl("span", "odv-legend-item" + (s.secondary ? " odv-secondary" : ""), null, box);
    swatch(s, `lg${i}`, item);
    htmlEl("span", null, s.secondary ? `${s.name} (in ${s.primary})` : s.name, item);
  });
  const free = htmlEl("span", "odv-legend-item", null, box);
  swatch({ color: data.free_color }, "lgfree", free);
  htmlEl("span", null, "Free capacity", free);
}

/* ---- pie: capacity in use now ----------------------------------------------------- */
function renderPie() {
  const svg = root.querySelector("[data-pie]");
  svg.replaceChildren();
  addPatterns(svg, "odv-pie");
  const cx = 120, cy = 120, r = 112;
  const slices = data.services.map((s, i) => ({ s, i, cu: s.now.cu })).filter((x) => x.cu > 0);
  if (data.free > 0) slices.push({ free: true, cu: data.free });
  const sum = slices.reduce((a, x) => a + x.cu, 0) || 1;
  let angle = -Math.PI / 2;

  for (const sl of slices) {
    const a0 = angle, a1 = angle + 2 * Math.PI * sl.cu / sum;
    angle = a1;
    const fill = sl.free ? data.free_color : fillOf(sl.s, sl.i, "odv-pie");
    let shape;
    if (slices.length === 1) {
      shape = svgEl("circle", { cx, cy, r, fill }, svg);
    } else {
      const large = a1 - a0 > Math.PI ? 1 : 0;
      const p = (a) => `${(cx + r * Math.cos(a)).toFixed(2)} ${(cy + r * Math.sin(a)).toFixed(2)}`;
      shape = svgEl("path", { d: `M ${cx} ${cy} L ${p(a0)} A ${r} ${r} 0 ${large} 1 ${p(a1)} Z`, fill }, svg);
    }
    const label = sl.free
      ? `Free capacity: ${sl.cu} CU, ${pct(sl.cu)}`
      : `${sl.s.name}: ${sl.cu} CU, ${pct(sl.cu)}, ${sl.s.now.size}, ${sl.s.now.status}`;
    shape.setAttribute("tabindex", "0");
    shape.setAttribute("role", "img");
    shape.setAttribute("aria-label", label);
    const build = (t) => {
      if (sl.free) {
        htmlEl("div", "odv-big", `${sl.cu} CU`, t);
        htmlEl("div", null, `Free capacity · ${pct(sl.cu)}`, t);
        return;
      }
      htmlEl("div", "odv-big", `${sl.cu} CU`, t);
      htmlEl("div", null, `${sl.s.name} · ${pct(sl.cu)}`, t);
      htmlEl("div", null, sl.s.now.size, t).style.color = "var(--odv-muted)";
      htmlEl("div", null, sl.s.now.status, t).style.color = "var(--odv-muted)";
    };
    shape.addEventListener("pointermove", (e) => showTip(build, e.clientX, e.clientY));
    shape.addEventListener("pointerleave", hideTip);
    shape.addEventListener("focus", (e) => { const [x, y] = anchorOf(e); showTip(build, x, y); });
    shape.addEventListener("blur", hideTip);
  }

  const fig = root.querySelector("[data-figure]");
  fig.replaceChildren();
  htmlEl("b", null, `${data.used} CU`, fig);
  htmlEl("span", null, `of ${data.total} in use · ${pct(data.used)}`, fig);
  htmlEl("span", null, `${data.free} CU free`, fig);
  if (data.over) htmlEl("span", "odv-over", `Over capacity by ${data.used - data.total} CU`, fig);

  const src = root.querySelector("[data-source]");
  src.textContent = {
    scheduler: "Sizes as the running mux has them, tracked by odcc-scheduler (runtime reconfiguration).",
    schedule: "Sizes the schedule sets for now: odcc-scheduler's tracking of the running mux is not available.",
    config: "Sizes as configured: this ensemble has no runtime reconfiguration, so they don't change.",
  }[data.source] || "";
}

/* ---- stacked step-area: next 24 hours --------------------------------------------- */
function cuAt(s, t) {
  let v = 0;
  for (const [iso, cu] of s._tl) { if (iso <= t) v = cu; else break; }
  return v;
}
function statusAt(s, t) {
  if (s._on.some(([a, b]) => a <= t && t < b)) return "on air";
  return s.drops ? "off air, dropped (0 CU)" : "off air, in the ensemble";
}

function renderArea() {
  const svg = root.querySelector("[data-area]");
  svg.replaceChildren();
  addPatterns(svg, "odv-area");
  // One viewBox unit per CSS pixel, so the axis text stays at its CSS size at any width.
  const W = Math.max(360, Math.round(svg.parentNode.clientWidth || 900)), H = 330;
  const m = { l: 46, r: 64, t: 14, b: 34 };
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const t0 = parse(data.now), t1 = parse(data.end);
  const services = data.services;
  services.forEach((s) => {
    s._tl = s.timeline.map(([iso, cu]) => [parse(iso), cu]);
    s._on = s.on_air.map(([a, b]) => [parse(a), parse(b)]);
  });

  // Every moment any size changes; between two of them, every band is flat.
  const edges = new Set([t0, t1]);
  services.forEach((s) => s._tl.forEach(([t]) => { if (t > t0 && t < t1) edges.add(t); }));
  const times = [...edges].sort((a, b) => a - b);
  const stacks = times.slice(0, -1).map((t) => {
    let acc = 0;
    return services.map((s) => { const lo = acc; acc += cuAt(s, t); return [lo, acc]; });
  });
  const peak = Math.max(data.total, ...stacks.map((st) => (st.length ? st[st.length - 1][1] : 0)));
  const yMax = Math.ceil(peak / 100) * 100;
  const x = (t) => m.l + (W - m.l - m.r) * (t - t0) / (t1 - t0);
  const y = (cu) => H - m.b - (H - m.t - m.b) * cu / yMax;

  // Grid and y axis
  for (let v = 0; v <= yMax; v += 200) {
    svgEl("line", { class: v === 0 ? "odv-baseline" : "odv-gridline", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }, svg);
    svgEl("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = v.toLocaleString();
  }
  // x axis: now, then every 3 hours on the clock
  const first = new Date(t0); first.setMinutes(0, 0, 0);
  first.setHours(Math.floor(first.getHours() / 3) * 3 + 3);
  svgEl("text", { x: x(t0), y: H - m.b + 18, "text-anchor": "start" }, svg).textContent = "Now " + hhmm(t0);
  const every = W < 640 ? 6 : 3;     // hours between ticks: fewer when narrow
  first.setHours(Math.ceil(first.getHours() / every) * every);
  for (let t = first.getTime(); t < t1; t += every * 3600e3) {
    if (x(t) - x(t0) < 100) continue;   // room for the "Now hh:mm" label
    const d = new Date(t);
    const label = d.getHours() === 0 ? `${DAYS[d.getDay()]} 00:00` : hhmm(t);
    svgEl("line", { class: "odv-gridline", x1: x(t), x2: x(t), y1: H - m.b, y2: H - m.b + 4 }, svg);
    svgEl("text", { x: x(t), y: H - m.b + 18, "text-anchor": "middle" }, svg).textContent = label;
  }
  svgEl("text", { x: 12, y: m.t + (H - m.t - m.b) / 2, "text-anchor": "middle",
    transform: `rotate(-90 12 ${m.t + (H - m.t - m.b) / 2})` }, svg).textContent = "CU";

  // Bands: one path per service per run of non-zero height, as steps
  services.forEach((s, i) => {
    let run = [];
    const flush = () => {
      if (!run.length) return;
      const top = [], bottom = [];
      for (const k of run) {
        const [lo, hi] = stacks[k][i];
        top.push(`${x(times[k]).toFixed(1)},${y(hi).toFixed(1)}`, `${x(times[k + 1]).toFixed(1)},${y(hi).toFixed(1)}`);
        bottom.unshift(`${x(times[k + 1]).toFixed(1)},${y(lo).toFixed(1)}`, `${x(times[k]).toFixed(1)},${y(lo).toFixed(1)}`);
      }
      svgEl("path", { class: "odv-band", d: "M" + top.concat(bottom).join(" L") + " Z", fill: fillOf(s, i, "odv-area") }, svg);
      run = [];
    };
    stacks.forEach((st, k) => { if (st[i][1] > st[i][0]) run.push(k); else flush(); });
    flush();
  });

  // Capacity limit, drawn over the bands
  svgEl("line", { class: "odv-limit", x1: m.l, x2: W - m.r, y1: y(data.total), y2: y(data.total) }, svg);
  svgEl("text", { class: "odv-limit-label", x: W - m.r + 6, y: y(data.total) + 4 }, svg).textContent = `${data.total} CU`;

  // Crosshair and tooltip: the pointer only has to be over the plot; arrow keys step 15 min
  const cross = svgEl("line", { class: "odv-cross", y1: m.t, y2: H - m.b, visibility: "hidden" }, svg);
  const hit = svgEl("rect", { class: "odv-hit", x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b,
    tabindex: 0, role: "img", "aria-label": "Sizes over the next 24 hours: use the arrow keys to step through time" }, svg);
  let cursor = t0;
  const show = (t, cx, cy) => {
    cursor = Math.min(t1 - 60e3, Math.max(t0, t));
    cross.setAttribute("x1", x(cursor)); cross.setAttribute("x2", x(cursor));
    cross.setAttribute("visibility", "visible");
    showTip((tt) => {
      const d = new Date(cursor);
      htmlEl("h3", null, `${DAYS[d.getDay()]} ${hhmm(cursor)}${cursor === t0 ? " (now)" : ""}`, tt);
      let total = 0;
      services.forEach((s) => {
        const cu = cuAt(s, cursor);
        total += cu;
        tipRow(tt, s.color, `${cu} CU`, `${s.name} · ${statusAt(s, cursor)}`);
      });
      tipRow(tt, null, `${total} CU`, `in use · ${Math.max(0, data.total - total)} CU free`).classList.add("odv-total");
    }, cx, cy);
  };
  const toTime = (e) => {
    const r = svg.getBoundingClientRect();
    const px = (e.clientX - r.left) * (W / r.width);
    const t = t0 + (px - m.l) / (W - m.l - m.r) * (t1 - t0);
    return Math.round(t / 60e3) * 60e3;
  };
  hit.addEventListener("pointermove", (e) => show(toTime(e), e.clientX, e.clientY));
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  const keyAnchor = () => { const r = svg.getBoundingClientRect(); return [r.left + x(cursor) * r.width / W, r.top + 40]; };
  hit.addEventListener("focus", () => { const [cx, cy] = keyAnchor(); show(cursor, cx, cy); });
  hit.addEventListener("blur", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  hit.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 15, ArrowLeft: -15, PageUp: 180, PageDown: -180 }[e.key];
    if (step === undefined) return;
    e.preventDefault();
    cursor += step * 60e3;
    const [cx, cy] = keyAnchor();
    show(cursor, cx, cy);
  });
}

/* ---- table view ------------------------------------------------------------------- */
function renderTable() {
  const body = root.querySelector("[data-table] tbody");
  body.replaceChildren();
  data.services.forEach((s, i) => {
    const tr = htmlEl("tr", s.secondary ? "odv-secondary" : "", null, body);
    swatch(s, `tb${i}`, htmlEl("td", null, null, tr));
    htmlEl("td", "odv-name", s.name, tr);
    htmlEl("td", "odv-num", `${s.now.cu} CU`, tr);
    htmlEl("td", "odv-nowrap", s.now.size, tr);
    htmlEl("td", null, s.now.status, tr);
    const values = s.timeline.map(([, cu]) => cu);
    const lo = Math.min(...values), hi = Math.max(...values);
    htmlEl("td", "odv-num", lo === hi ? `${hi} CU` : `${lo}–${hi} CU`, tr);
  });
  const freeRow = htmlEl("tr", null, null, body);
  swatch({ color: data.free_color }, "tfree", htmlEl("td", null, null, freeRow));
  htmlEl("td", "odv-name", "Free capacity", freeRow);
  htmlEl("td", "odv-num", `${data.free} CU`, freeRow);
  htmlEl("td", null, "", freeRow); htmlEl("td", null, "", freeRow); htmlEl("td", null, "", freeRow);
  const total = htmlEl("tr", "odv-total", null, body);
  htmlEl("td", null, "", total);
  htmlEl("td", "odv-name", "In use", total);
  htmlEl("td", "odv-num", `${data.used} of ${data.total} CU`, total);
  htmlEl("td", null, "", total); htmlEl("td", null, "", total); htmlEl("td", null, "", total);
}

function render() {
  renderLegend();
  renderPie();
  renderArea();
  renderTable();
}

/* Refresh: keep the current render until the new data is in. */
async function refresh() {
  try {
    const r = await fetch(`/api/visuals?mux=${encodeURIComponent(data.mux)}`, { cache: "no-store" });
    if (!r.ok) return;
    data = await r.json();
    if (tip.hidden) render();   // don't redraw under an open tooltip
  } catch (e) { /* keep the last render */ }
}

render();
setInterval(refresh, 15000);
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (tip.hidden) renderArea(); }, 150);
});
})();
