/* Trading machine dashboard.
 *
 * No dependencies, no build step, no network beyond this origin. Charts are hand-built SVG
 * following the mark specs: 2px lines, <=24px bars with 4px rounded data-ends, >=8px markers with
 * a 2px surface ring, hairline solid gridlines, selective direct labels.
 *
 * All text that originates in the ledger is inserted with textContent, never innerHTML. Ledger
 * cells are untrusted input: they carry operator comments and CSV-derived names.
 */

"use strict";

// ---------------------------------------------------------------- helpers

const $ = (id) => document.getElementById(id);
const SVG_NS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, text = null) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "class") n.className = v;
    else n.setAttribute(k, String(v));
  }
  if (text !== null) n.textContent = String(text);
  return n;
}

function svg(tag, attrs = {}) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    n.setAttribute(k, String(v));
  }
  return n;
}

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

const fmt = {
  n: (v, d = 0) => (v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })),
  pct: (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "—" : (Number(v) * 100).toFixed(d) + "%"),
  sig: (v, d = 3) => (v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(d)),
  usd: (v) => (v === null || v === undefined || Number.isNaN(v) ? "—" : "$" + Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })),
  r: (v) => (v === null || v === undefined || v === "" || Number.isNaN(Number(v)) ? "—" : (Number(v) >= 0 ? "+" : "") + Number(v).toFixed(2) + "R"),
  ts: (s) => {
    if (!s) return "—";
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return String(s);
    return d.toLocaleString(undefined, { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  },
};

const num = (s) => {
  if (s === null || s === undefined || s === "") return null;
  const v = Number(s);
  return Number.isFinite(v) ? v : null;
};

// ---------------------------------------------------------------- tooltip

const tip = $("tip");

function showTip(evt, rows, head) {
  tip.replaceChildren();
  if (head) tip.appendChild(el("div", { class: "t-head" }, head));
  for (const r of rows) {
    const line = el("div", { class: "t-row" });
    if (r.color) {
      const key = el("span", { class: "t-key" });
      key.style.background = r.color;
      line.appendChild(key);
    }
    line.appendChild(el("span", { class: "t-val" }, r.value));
    line.appendChild(el("span", { class: "t-name" }, r.name));
    tip.appendChild(line);
  }
  tip.hidden = false;
  const pad = 14;
  const w = tip.offsetWidth;
  const h = tip.offsetHeight;
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  if (x + w > window.innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > window.innerHeight - 8) y = evt.clientY - h - pad;
  tip.style.left = Math.max(8, x) + "px";
  tip.style.top = Math.max(8, y) + "px";
}

function hideTip() {
  tip.hidden = true;
}

/* The hit target is larger than the mark, and keyboard focus gets the same readout. */
function attachTip(node, rows, head) {
  node.addEventListener("pointermove", (e) => showTip(e, rows, head));
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("focus", (e) => {
    const b = node.getBoundingClientRect();
    showTip({ clientX: b.left + b.width / 2, clientY: b.top }, rows, head);
  });
  node.addEventListener("blur", hideTip);
}

// ---------------------------------------------------------------- charts

/* Reliability curve: observed outcome rate against stated probability.
 *
 * One data series plus a reference diagonal, so no legend box; the diagonal is direct-labelled
 * instead. Marker area is proportional to the bin count, because a bin holding two decisions
 * and one holding forty should not look equally authoritative. */
function reliabilityChart(mount, bins, slope, intercept) {
  mount.replaceChildren();
  const W = 460, H = 360;
  const m = { t: 14, r: 18, b: 42, l: 46 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  s.appendChild(svg("title")).textContent =
    "Reliability curve: observed outcome rate against stated probability";

  const x = (v) => m.l + v * pw;
  const y = (v) => m.t + (1 - v) * ph;

  // gridlines: hairline, solid, recessive
  for (let i = 0; i <= 5; i++) {
    const v = i / 5;
    s.appendChild(svg("line", { x1: m.l, x2: m.l + pw, y1: y(v), y2: y(v), stroke: css("--grid"), "stroke-width": 1 }));
    s.appendChild(svg("line", { x1: x(v), x2: x(v), y1: m.t, y2: m.t + ph, stroke: css("--grid"), "stroke-width": 1 }));
    const ty = svg("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end", fill: css("--text-muted"), "font-size": 11 });
    ty.textContent = (v * 100).toFixed(0) + "%";
    s.appendChild(ty);
    const tx = svg("text", { x: x(v), y: m.t + ph + 18, "text-anchor": "middle", fill: css("--text-muted"), "font-size": 11 });
    tx.textContent = (v * 100).toFixed(0) + "%";
    s.appendChild(tx);
  }

  // reference diagonal: perfect calibration, direct-labelled rather than legended
  s.appendChild(svg("line", {
    x1: x(0), y1: y(0), x2: x(1), y2: y(1),
    stroke: css("--axis"), "stroke-width": 1.5,
  }));
  const dl = svg("text", { x: x(0.80), y: y(0.80) - 9, fill: css("--text-muted"), "font-size": 11, "text-anchor": "middle" });
  dl.textContent = "perfect";
  s.appendChild(dl);

  // fitted calibration line, if a slope exists
  if (slope !== null && slope !== undefined && intercept !== null && intercept !== undefined) {
    const p0 = Math.max(0, Math.min(1, intercept));
    const p1 = Math.max(0, Math.min(1, slope + intercept));
    s.appendChild(svg("line", {
      x1: x(0), y1: y(p0), x2: x(1), y2: y(p1),
      stroke: css("--series-2"), "stroke-width": 2, "stroke-linecap": "round", opacity: 0.55,
    }));
  }

  if (bins.length) {
    const path = bins.map((b, i) => `${i ? "L" : "M"}${x(b.predicted)},${y(b.observed)}`).join(" ");
    s.appendChild(svg("path", {
      d: path, fill: "none", stroke: css("--series-1"),
      "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
    }));

    const maxN = Math.max(...bins.map((b) => b.n));
    for (const b of bins) {
      const r = 4 + 6 * Math.sqrt(b.n / maxN);
      // 2px surface ring keeps overlapping markers legible
      s.appendChild(svg("circle", {
        cx: x(b.predicted), cy: y(b.observed), r: r + 2, fill: css("--surface-1"),
      }));
      const dot = svg("circle", {
        cx: x(b.predicted), cy: y(b.observed), r, fill: css("--series-1"),
        tabindex: 0, role: "img",
      });
      dot.style.cursor = "pointer";
      attachTip(dot, [
        { value: fmt.pct(b.predicted, 1), name: "stated", color: css("--series-1") },
        { value: fmt.pct(b.observed, 1), name: "observed" },
        { value: (b.gap >= 0 ? "+" : "") + fmt.pct(b.gap, 1), name: "gap" },
        { value: String(b.n), name: "decisions" },
      ], "Band " + b.label);
      s.appendChild(dot);
    }
  }

  const ax = svg("text", { x: m.l + pw / 2, y: H - 6, "text-anchor": "middle", fill: css("--text-secondary"), "font-size": 11.5 });
  ax.textContent = "stated probability";
  s.appendChild(ax);
  const ay = svg("text", { x: 12, y: m.t + ph / 2, "text-anchor": "middle", fill: css("--text-secondary"), "font-size": 11.5, transform: `rotate(-90 12 ${m.t + ph / 2})` });
  ay.textContent = "observed rate";
  s.appendChild(ay);

  mount.appendChild(s);
}

/* Horizontal bars. One series, slot 1 for every bar unless a colorFn says otherwise.
 * Never a value ramp on nominal categories. */
function barChart(mount, items, opts = {}) {
  mount.replaceChildren();
  const rowH = opts.rowH || 26;
  const barH = Math.min(18, rowH - 8);
  const labelW = opts.labelW || 190;
  const W = 640;
  const H = Math.max(60, items.length * rowH + 16);
  const m = { t: 8, r: 54, b: 8, l: labelW };
  const pw = W - m.l - m.r;
  const max = Math.max(1, ...items.map((d) => d.value));
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", preserveAspectRatio: "xMinYMin meet" });
  if (opts.title) s.appendChild(svg("title")).textContent = opts.title;

  items.forEach((d, i) => {
    const cy = m.t + i * rowH + rowH / 2;
    const w = Math.max(1, (d.value / max) * pw);
    const color = d.color || css("--series-1");

    const lab = svg("text", { x: m.l - 10, y: cy + 4, "text-anchor": "end", fill: css("--text-secondary"), "font-size": 11.5 });
    lab.textContent = d.label;
    s.appendChild(lab);

    // 4px rounded data-end, square at the baseline
    const r = Math.min(4, w / 2);
    const bar = svg("path", {
      d: `M${m.l},${cy - barH / 2} H${m.l + w - r} a${r},${r} 0 0 1 ${r},${r} V${cy + barH / 2 - r} a${r},${r} 0 0 1 ${-r},${r} H${m.l} Z`,
      fill: color, tabindex: 0, role: "img",
    });
    bar.style.cursor = "pointer";
    attachTip(bar, [{ value: fmt.n(d.value), name: d.unit || "decisions", color }], d.label + (d.note ? " — " + d.note : ""));
    s.appendChild(bar);

    // Value at the tip, outside the bar: always fits, never clipped
    const vt = svg("text", { x: m.l + w + 8, y: cy + 4, fill: css("--text-primary"), "font-size": 11.5 });
    vt.setAttribute("font-variant-numeric", "tabular-nums");
    vt.textContent = fmt.n(d.value);
    s.appendChild(vt);
  });

  mount.appendChild(s);
}

/* Cumulative R line. Single series: no legend, the caption names it. */
function lineChart(mount, values, opts = {}) {
  mount.replaceChildren();
  if (!values.length) {
    mount.appendChild(el("p", { class: "cap" }, "No resolved trades yet."));
    return;
  }
  const W = 460, H = 220;
  const m = { t: 14, r: 16, b: 26, l: 44 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  const pad = (hi - lo) * 0.08 || 1;
  const y0 = lo - pad, y1 = hi + pad;
  const x = (i) => m.l + (values.length === 1 ? pw / 2 : (i / (values.length - 1)) * pw);
  const y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * ph;

  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  s.appendChild(svg("title")).textContent = opts.title || "Cumulative R";

  for (let i = 0; i <= 4; i++) {
    const v = y0 + (i / 4) * (y1 - y0);
    s.appendChild(svg("line", { x1: m.l, x2: m.l + pw, y1: y(v), y2: y(v), stroke: css("--grid"), "stroke-width": 1 }));
    const t = svg("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end", fill: css("--text-muted"), "font-size": 11 });
    t.textContent = v.toFixed(1);
    s.appendChild(t);
  }
  // zero baseline reads stronger than the grid
  if (y0 < 0 && y1 > 0) {
    s.appendChild(svg("line", { x1: m.l, x2: m.l + pw, y1: y(0), y2: y(0), stroke: css("--axis"), "stroke-width": 1 }));
  }

  const last = values[values.length - 1];
  const color = last >= 0 ? css("--series-1") : css("--series-2");
  s.appendChild(svg("path", {
    d: values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" "),
    fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
  }));

  // endpoint marker with a surface ring, plus the one direct label that matters
  s.appendChild(svg("circle", { cx: x(values.length - 1), cy: y(last), r: 6, fill: css("--surface-1") }));
  s.appendChild(svg("circle", { cx: x(values.length - 1), cy: y(last), r: 4, fill: color }));
  const lt = svg("text", { x: x(values.length - 1) - 8, y: y(last) - 10, "text-anchor": "end", fill: css("--text-primary"), "font-size": 11.5, "font-weight": 600 });
  lt.textContent = fmt.r(last);
  s.appendChild(lt);

  // crosshair finds the X: readers aim at a trade number, not a 2px line
  const hair = svg("line", { y1: m.t, y2: m.t + ph, stroke: css("--axis"), "stroke-width": 1, opacity: 0 });
  s.appendChild(hair);
  const hit = svg("rect", { x: m.l, y: m.t, width: pw, height: ph, fill: "transparent" });
  hit.style.cursor = "crosshair";
  hit.addEventListener("pointermove", (e) => {
    const b = s.getBoundingClientRect();
    const px = ((e.clientX - b.left) / b.width) * W;
    const i = Math.max(0, Math.min(values.length - 1, Math.round(((px - m.l) / pw) * (values.length - 1))));
    hair.setAttribute("x1", x(i));
    hair.setAttribute("x2", x(i));
    hair.setAttribute("opacity", 1);
    showTip(e, [
      { value: fmt.r(values[i]), name: "cumulative", color },
      { value: fmt.r(i ? values[i] - values[i - 1] : values[0]), name: "this trade" },
    ], "Trade " + (i + 1) + " of " + values.length);
  });
  hit.addEventListener("pointerleave", () => { hair.setAttribute("opacity", 0); hideTip(); });
  s.appendChild(hit);

  const ax = svg("text", { x: m.l + pw / 2, y: H - 4, "text-anchor": "middle", fill: css("--text-secondary"), "font-size": 11 });
  ax.textContent = "resolved trades in sequence";
  s.appendChild(ax);

  mount.appendChild(s);
}

/* R-distribution histogram. Losses and wins are the two sides of one measure, so this is a
 * diverging read: slot 2 (warm) for losses, slot 1 (cool) for wins, with a neutral zero rule. */
function histogram(mount, values) {
  mount.replaceChildren();
  if (!values.length) {
    mount.appendChild(el("p", { class: "cap" }, "No resolved trades yet."));
    return;
  }
  const W = 460, H = 220;
  const m = { t: 14, r: 16, b: 38, l: 36 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  let lo = Math.floor(Math.min(...values) * 2) / 2;
  let hi = Math.ceil(Math.max(...values) * 2) / 2;
  const step = 0.5;
  // Every trade landed on the same R. Widen by one bin so the x-scale has extent and the
  // (v - lo) / (hi - lo) mappings below do not divide by zero into NaN coordinates.
  if (hi - lo < step) { lo -= step; hi += step; }
  const edges = [];
  for (let v = lo; v < hi + 1e-9; v += step) edges.push(Number(v.toFixed(2)));
  const counts = new Array(Math.max(1, edges.length - 1)).fill(0);
  for (const v of values) {
    let k = Math.floor((v - lo) / step);
    k = Math.max(0, Math.min(counts.length - 1, k));
    counts[k] += 1;
  }
  const maxC = Math.max(1, ...counts);
  const bw = pw / counts.length;

  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  s.appendChild(svg("title")).textContent = "Distribution of realised R";

  for (let i = 0; i <= 3; i++) {
    const v = (i / 3) * maxC;
    const yy = m.t + (1 - v / maxC) * ph;
    s.appendChild(svg("line", { x1: m.l, x2: m.l + pw, y1: yy, y2: yy, stroke: css("--grid"), "stroke-width": 1 }));
    const t = svg("text", { x: m.l - 7, y: yy + 4, "text-anchor": "end", fill: css("--text-muted"), "font-size": 11 });
    t.textContent = String(Math.round(v));
    s.appendChild(t);
  }

  counts.forEach((c, i) => {
    if (!c) return;
    const h = (c / maxC) * ph;
    // 2px surface gap between adjacent bars, not a stroke
    const x0 = m.l + i * bw + 1;
    const w = Math.max(1, Math.min(24, bw - 2));
    const yy = m.t + ph - h;
    const r = Math.min(4, w / 2, h);
    const mid = edges[i] + step / 2;
    const color = mid < 0 ? css("--series-2") : css("--series-1");
    const bar = svg("path", {
      d: `M${x0},${m.t + ph} V${yy + r} a${r},${r} 0 0 1 ${r},${-r} H${x0 + w - r} a${r},${r} 0 0 1 ${r},${r} V${m.t + ph} Z`,
      fill: color, tabindex: 0, role: "img",
    });
    bar.style.cursor = "pointer";
    attachTip(bar, [{ value: String(c), name: c === 1 ? "trade" : "trades", color }],
      `${edges[i].toFixed(1)}R to ${(edges[i] + step).toFixed(1)}R`);
    s.appendChild(bar);
  });

  // zero rule: the only place the sign changes
  const zx = m.l + ((0 - lo) / (hi - lo)) * pw;
  if (zx >= m.l && zx <= m.l + pw) {
    s.appendChild(svg("line", { x1: zx, x2: zx, y1: m.t, y2: m.t + ph, stroke: css("--axis"), "stroke-width": 1 }));
  }
  [lo, 0, hi].forEach((v) => {
    const xx = m.l + ((v - lo) / (hi - lo)) * pw;
    if (xx < m.l - 1 || xx > m.l + pw + 1) return;
    const t = svg("text", { x: xx, y: m.t + ph + 16, "text-anchor": "middle", fill: css("--text-muted"), "font-size": 11 });
    t.textContent = v.toFixed(1) + "R";
    s.appendChild(t);
  });

  const ax = svg("text", { x: m.l + pw / 2, y: H - 4, "text-anchor": "middle", fill: css("--text-secondary"), "font-size": 11 });
  ax.textContent = "realised R per trade";
  s.appendChild(ax);

  mount.appendChild(s);
}

function legend(mount, entries) {
  const lg = el("div", { class: "legend" });
  for (const e of entries) {
    const item = el("span", { class: "lg" });
    const key = el("span", { class: e.line ? "ln" : "sw" });
    key.style.background = e.color;
    item.appendChild(key);
    item.appendChild(el("span", {}, e.label));
    lg.appendChild(item);
  }
  mount.prepend(lg);
}

// ---------------------------------------------------------------- render

let STATE = null;

/* ----------------------------------------------------------- app shell
 * Header, operations strip, summary strip and footer. AUTO_TRADE_SPEC 4.1/7.2.
 * Everything here is server-computed state; the UI never invents a value. */

function renderShell(sh) {
  if (!sh) return;

  const badge = $("env-badge");
  badge.textContent = sh.environment;
  badge.className = "env-badge " + sh.environment.toLowerCase();
  badge.title = sh.environment_reason || "";

  $("account-alias").textContent = sh.account_alias;

  const ap = $("approvals-chip");
  ap.textContent = "Approvals: " + sh.approvals_pending;
  ap.title = sh.approvals_note || "";

  // Pause entries stays visible and honest: no typed pause control exists yet (Phase 4), so
  // the control is present but disabled with the reason, never hidden and never faked.
  const pause = $("pause-btn");
  pause.disabled = true;
  pause.title =
    "No typed pause control exists yet (Phase 4). Entries are already " +
    sh.entry_mode.state + ": " + sh.entry_mode.reasons.join("; ") + ".";

  // operations strip
  const strip = $("opsstrip");
  strip.replaceChildren();
  const order = [
    ["broker", "Broker"], ["market_data", "Data"], ["execution", "Execution"],
    ["risk", "Risk"], ["claude", "Claude"], ["engine", "Engine"],
  ];
  for (const [key, label] of order) {
    const s = sh.services[key];
    if (!s) continue;
    const n = el("span", { class: "svc", tabindex: 0, role: "img" });
    n.appendChild(el("span", { class: "lamp " + s.state, "aria-hidden": "true" }));
    n.appendChild(el("span", { class: "s-name" }, label));
    n.appendChild(el("span", {}, s.state));
    attachTip(n, [{ value: s.state, name: s.detail }], label);
    strip.appendChild(n);
  }
  const em = sh.entry_mode;
  const emode = el("span", {
    class: "entrymode " + (em.state === "ALLOWED" ? "allowed" : em.state === "REDUCE_ONLY" ? "reduce" : "blocked"),
    tabindex: 0, role: "img",
  }, "ENTRY " + em.state);
  attachTip(emode, em.reasons.map((r) => ({ value: "", name: r })), "Why entries are " + em.state.toLowerCase());
  strip.appendChild(emode);
  const fr = sh.friday;
  strip.appendChild(el("span", { class: "deadline", title: fr.note },
    `next deadline: ${fr.label} ${fr.next_boundary_local} (proposed, unconfirmed)`));

  // Friday banner only inside the proposed window, clearly marked as proposed.
  const fb = $("friday-banner");
  fb.hidden = !fr.in_window;
  if (fr.in_window) {
    $("friday-detail").textContent =
      ` ${fr.policy} has passed for this week. No new exposure under the proposed policy; ` +
      "reductions remain available. Confirm the boundary in Production Readiness.";
  }

  // footer
  $("foot-context").textContent = `ledger ${STATE.ledger_root}`;
  $("foot-age").textContent = "snapshot " + fmt.ts(STATE.generated_utc);
  $("foot-tz").textContent = Intl.DateTimeFormat().resolvedOptions().timeZone + " (display) · UTC (storage)";
  $("foot-version").textContent = sh.version;
}

/* Summary strip. Unknown is rendered as unknown, never as zero (spec 6.4). */
function renderSummary(sh, cap, out) {
  const mount = $("summary-strip");
  mount.replaceChildren();

  const sum = (name, val, opts = {}) => {
    const d = el("div", { class: "sum" });
    const v = el("div", { class: "s-val" + (opts.unknown ? " unknown" : "") + (opts.cls ? " " + opts.cls : "") });
    v.textContent = val;
    d.appendChild(v);
    d.appendChild(el("div", { class: "s-name" }, name));
    if (opts.note) d.appendChild(el("div", { class: "s-note" }, opts.note));
    mount.appendChild(d);
  };

  sum("Account equity", fmt.usd(cap.equity), {
    note: "Reference equity from the mandate. No broker account is connected; this is not a live NLV.",
  });
  sum("Trading pool (deployment cap)", fmt.usd(cap.deployment_cap), {
    note: `${fmt.usd(cap.deployed)} deployed. Mandate cap ${fmt.pct(cap.deployment_cap_pct, 0)}; spec's 5% policy is readiness item C4.`,
  });
  sum("Reserve", fmt.usd(cap.reserve), {
    note: `${fmt.pct(cap.reserve_pct, 0)} of equity the engine may never touch.`,
  });
  const n = out && out.n;
  sum("Net result (resolved, aggregate)", n ? fmt.r(out.total_r) : "Unavailable", {
    unknown: !n,
    cls: n ? (out.total_r >= 0 ? "pos" : "neg") : "",
    note: n
      ? `${n} resolved trades, pool-denominated R. ${STATE.is_demo ? "Includes synthetic demo rows." : ""}`
      : "No resolved trades. A zero-trade system has no observed P&L; it does not have $0 P&L.",
  });
  sum("Drawdown", n ? fmt.r(out.max_drawdown_r) : "Unavailable", {
    unknown: !n, cls: n ? "neg" : "",
    note: n ? "Maximum peak-to-trough of cumulative R." : "No resolved trades.",
  });
  sum("Protection", "No snapshot", {
    unknown: true,
    note: "0 positions known. No broker session, so protection is unverifiable rather than healthy.",
  });
}

/* Broker connection card on the Command Center. The full table lives in System Operations;
 * this is the at-a-glance version the opening page needs. */
function renderConnection(conn, brokerSvc) {
  const mount = $("conn-card");
  mount.replaceChildren();
  if (!conn) {
    mount.appendChild(el("div", { class: "an-detail" },
      (brokerSvc && brokerSvc.detail) || "Connection status unavailable."));
    return;
  }
  const head = el("div", { class: "conn-head" });
  head.appendChild(el("span", { class: "lamp " + (conn.socket_open ? "ok" : "down"), "aria-hidden": "true" }));
  head.appendChild(el("span", { class: conn.socket_open ? "" : "conn-down" },
    conn.socket_open ? "socket open" : "disconnected"));
  mount.appendChild(head);
  mount.appendChild(el("div", { class: "an-detail" }, conn.headline));

  const kv = el("div", { class: "keyval" });
  const rows = [
    ["Endpoint", `${conn.host}:${conn.port}`],
    ["Mode (configured)", conn.mode_configured],
    ["Mode (from port)", conn.mode_inferred_from_port + (conn.mode_mismatch ? " — MISMATCH" : "")],
    ["Gateway", conn.gateway],
    ["Read-only", conn.readonly ? "yes" : "no"],
    ["ib_async", conn.ib_async_installed ? "installed" : "not installed"],
  ];
  for (const [k, v] of rows) {
    const r = el("div", { class: "kv" });
    r.appendChild(el("span", { class: "k" }, k));
    r.appendChild(el("span", { class: "v" }, v));
    kv.appendChild(r);
  }
  mount.appendChild(kv);
  for (const w of conn.warnings || []) {
    mount.appendChild(el("div", { class: "conn-warn" }, w));
  }
  const link = el("button", { type: "button", class: "btn-quiet" }, "Full details in System Operations →");
  link.addEventListener("click", () => showView("ops"));
  mount.appendChild(link);
}

/* Compact one-line-per-item system state; the detail rides in a tooltip.
 * The actionable subset of these drives the attention queue in the header. */
function renderSysstate(items) {
  const ul = $("sysstate");
  ul.replaceChildren();
  const rank = { critical: 0, serious: 1, warning: 2, good: 3 };
  items = [...items].sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9));
  for (const a of items) {
    const li = el("li", { tabindex: 0 });
    li.appendChild(el("span", { class: "lamp " + a.status, "aria-hidden": "true" }));
    li.appendChild(el("span", { class: "ss-label" }, a.label));
    li.appendChild(el("span", { class: "ss-value" + (a.status === "critical" ? " is-critical" : "") },
      (a.status === "critical" ? "blocked — " : "") + a.value));
    if (a.detail) attachTip(li, [{ value: "", name: a.detail }], a.label);
    ul.appendChild(li);
  }
}

/* ----------------------------------------------------------- attention queue
 * One item at a time, worked in severity order, from the header chip. Showing an item never
 * resolves it: the queue re-derives from server state on every refresh. */

let ATTN = { items: [], i: 0 };

function renderAttention(items) {
  const rank = { critical: 0, serious: 1, warning: 2 };
  ATTN.items = items
    .filter((a) => a.status in rank)
    .sort((a, b) => rank[a.status] - rank[b.status]);
  ATTN.i = Math.min(ATTN.i, Math.max(0, ATTN.items.length - 1));
  const chip = $("attn-chip");
  chip.textContent = "Attention: " + ATTN.items.length;
  chip.classList.toggle("has-items", ATTN.items.length > 0);
  if (!$("attn-pop").hidden) showAttnItem(ATTN.i);
}

function showAttnItem(i) {
  const body = $("attn-body");
  body.replaceChildren();
  if (!ATTN.items.length) {
    $("attn-pos").textContent = "Nothing needs attention";
    body.appendChild(el("div", { class: "an-detail" },
      "No critical or warning states. The System state list on the Command Center shows the healthy items."));
    $("attn-prev").disabled = true;
    $("attn-next").disabled = true;
    return;
  }
  ATTN.i = Math.max(0, Math.min(i, ATTN.items.length - 1));
  const a = ATTN.items[ATTN.i];
  $("attn-pos").textContent = `Item ${ATTN.i + 1} of ${ATTN.items.length} — severity order`;
  const head = el("div", { class: "attn-item-head" });
  head.appendChild(el("span", { class: "lamp " + a.status, "aria-hidden": "true" }));
  head.appendChild(el("strong", {}, a.label));
  head.appendChild(el("span", { class: "attn-sev" }, a.status));
  body.appendChild(head);
  body.appendChild(el("div", { class: "attn-val" }, a.value));
  body.appendChild(el("div", { class: "attn-fix" }, a.detail || ""));
  $("attn-prev").disabled = ATTN.i === 0;
  $("attn-next").disabled = ATTN.i >= ATTN.items.length - 1;
}

function toggleAttn(open) {
  const pop = $("attn-pop");
  const show = open === undefined ? pop.hidden : open;
  pop.hidden = !show;
  $("attn-chip").setAttribute("aria-expanded", show ? "true" : "false");
  if (show) showAttnItem(ATTN.i);
}

/* ----------------------------------------------------------- trades blotter
 * The main interface: every trade the engine took, live sim or demo, newest first.
 * Rows open the full decision card. An empty blotter says how to start one. */

function renderTrades() {
  const trades = STATE.decisions
    .filter((r) => r.action === "trade")
    .sort((a, b) => (b.ts_utc || "").localeCompare(a.ts_utc || ""));
  const open = trades.filter((r) => !(r.process_label || "").trim() && num(r.outcome_r) === null);

  $("trades-sub").textContent = STATE.is_demo
    ? "Synthetic demo trades, labelled as such — the panels working, not evidence of anything."
    : trades.length
      ? "Simulated trades from this ledger. No broker execution path exists."
      : "No trades in this ledger yet.";

  const stats = $("trades-stats");
  stats.replaceChildren();
  const sumRisk = open.reduce((s, r) => s + (num(r.risk_currency) || 0), 0);
  const resolved = trades.filter((r) => num(r.outcome_r) !== null);
  const totR = resolved.reduce((s, r) => s + num(r.outcome_r), 0);
  for (const [k, v, cls] of [
    ["Open positions", String(open.length), ""],
    ["Risk at work", open.length ? fmt.usd(sumRisk) : "$0", ""],
    ["Closed trades", String(resolved.length), ""],
    ["Net result", resolved.length ? fmt.r(totR) : "—", resolved.length ? (totR >= 0 ? "good" : "bad") : ""],
  ]) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v " + cls }, v));
    stats.appendChild(i);
  }

  const cols = [
    { label: "When", render: (r) => fmt.ts(r.ts_utc) },
    { label: "Symbol", key: "symbol" },
    { label: "Playbook", key: "playbook" },
    { label: "Size", num: true, key: "size" },
    { label: "Entry", num: true, key: "entry_price" },
    { label: "Stop", num: true, key: "stop_price" },
    { label: "Target", num: true, key: "target_price" },
    { label: "Risk", num: true, render: (r) => (num(r.risk_currency) === null ? "—" : fmt.usd(num(r.risk_currency))) },
    { label: "Status", render: (r) => {
      const o = num(r.outcome_r);
      if (o !== null) return fmt.r(o);
      return (r.process_label || "").trim() ? (r.process_label || "") : "open";
    } },
  ];
  $("trades").replaceChildren(table(cols, trades.slice(0, 200), {
    onClick: (r) => openCard(r.decision_id),
    empty: "No trades yet. Start a simulation (python tools/simulate.py --ledger <dir> --bars 1500) " +
      "or open the demo ledger to see the blotter working.",
  }));
}

function meter(name, value, label, segments, note) {
  const row = el("div", { class: "meter-row" });
  const head = el("div", { class: "m-head" });
  head.appendChild(el("span", { class: "m-name" }, name));
  head.appendChild(el("span", { class: "m-val" }, label));
  row.appendChild(head);
  const bar = el("div", { class: "meter" });
  for (const sg of segments) {
    const span = el("span");
    span.style.width = Math.max(0, Math.min(100, sg.pct)) + "%";
    span.style.background = sg.color;
    bar.appendChild(span);
  }
  row.appendChild(bar);
  if (note) row.appendChild(el("div", { class: "m-note" }, note));
  return row;
}

function renderCapital(c) {
  const mount = $("capital");
  mount.replaceChildren();

  mount.appendChild(meter(
    "Equity", c.equity, fmt.usd(c.equity),
    [
      { pct: c.reserve_pct * 100, color: css("--axis") },
      { pct: c.deployment_cap_pct * 100, color: css("--series-1") },
    ],
    `${fmt.pct(c.reserve_pct, 0)} reserve (${fmt.usd(c.reserve)}) the engine may never touch`
  ));

  const usedPct = c.deployment_cap > 0 ? (c.deployed / c.deployment_cap) * 100 : 0;
  mount.appendChild(meter(
    "Deployed", c.deployed, `${fmt.usd(c.deployed)} of ${fmt.usd(c.deployment_cap)}`,
    [{ pct: usedPct, color: css("--series-1") }],
    "Margin plus crypto notional, against the deployment cap"
  ));

  const kv = el("div", { class: "keyval" });
  const rows = [
    ["Risk per trade", `${fmt.usd(c.risk_per_trade)} (${fmt.pct(c.risk_base_pct, 2)})`],
    ["Hard ceiling", fmt.pct(c.risk_max_pct, 2)],
    ["Open heat cap", fmt.usd(c.open_heat_cap)],
    ["Cluster heat cap", fmt.usd(c.cluster_heat_cap)],
    ["Max positions", String(c.max_positions)],
    ["Daily loss limit", fmt.usd(c.daily_loss_limit)],
    ["Weekly", fmt.usd(c.weekly_loss_limit)],
    ["Monthly", fmt.usd(c.monthly_loss_limit)],
    ["Target vol", fmt.pct(c.target_annual_vol, 0)],
    ["Mandate hash", c.config_hash],
  ];
  for (const [k, v] of rows) {
    const r = el("div", { class: "kv" });
    r.appendChild(el("span", { class: "k" }, k));
    r.appendChild(el("span", { class: "v" }, v));
    kv.appendChild(r);
  }
  mount.appendChild(kv);
}

function renderCalibration(cal, th) {
  const empty = $("hero-empty");
  const body = $("hero-body");

  if (!cal.sufficient) {
    body.hidden = true;
    empty.hidden = false;
    empty.replaceChildren();
    empty.appendChild(el("strong", {}, `Not enough resolved decisions yet — ${cal.n_resolved} of ${cal.min_required} needed.`));
    empty.appendChild(el("div", {}, "Until then there is nothing honest to say about whether your stated probabilities mean anything, so this panel says nothing. What has to happen first:"));
    const ul = el("ul");
    for (const t of [
      "Verify contract specs against IBKR, which unblocks everything downstream.",
      "Run decisions through the chain so rulings accumulate, including the no-trades.",
      "Adjudicate each falsifier at its horizon, and shadow-track every abstention.",
    ]) ul.appendChild(el("li", {}, t));
    empty.appendChild(ul);
    if (cal.n_unresolved) {
      empty.appendChild(el("div", {}, `${cal.n_unresolved} decision(s) are logged but still awaiting a label.`));
    }
    return;
  }

  empty.hidden = true;
  body.hidden = false;

  reliabilityChart($("reliability"), cal.bins, cal.slope, cal.intercept);
  legend($("reliability"), [
    { color: css("--series-1"), label: "observed, by band", line: true },
    { color: css("--series-2"), label: "fitted calibration", line: true },
    { color: css("--axis"), label: "perfect", line: true },
  ]);
  $("reliability-cap").textContent =
    `Marker area is proportional to the number of decisions in the band, so a band holding two does not look as authoritative as one holding forty. ${cal.n_resolved} resolved, ${cal.n_unresolved} awaiting a label.`;

  const slopeNote = cal.slope === null ? ""
    : cal.slope < th.slope_promote[0] ? "Below the promotion band: too extreme."
    : cal.slope > th.slope_promote[1] ? "Above the promotion band: too timid."
    : "Inside the promotion band.";

  const ro = $("cal-readout");
  ro.replaceChildren();
  const items = [
    { val: fmt.sig(cal.brier, 4), name: "Brier score", note: `Lower is better. Predicting the base rate alone would score ${fmt.sig(cal.brier_reference, 4)}.`, cls: "" },
    // Guard the null case explicitly: `null >= 0` is true in JS, so an unmeasurable
    // skill score would otherwise render as "+—" with a confident green tint.
    { val: cal.skill_score === null || cal.skill_score === undefined ? "—"
        : (cal.skill_score >= 0 ? "+" : "") + fmt.sig(cal.skill_score, 3),
      name: "Skill score",
      note: cal.skill_score === null || cal.skill_score === undefined
        ? "Not measurable: every outcome fell on one side, so there is no base rate to beat."
        : cal.skill_score > 0 ? "Positive: the forecasts add information beyond the base rate."
        : "Not positive: the forecasts do not beat the base rate.",
      cls: cal.skill_score === null || cal.skill_score === undefined ? "" : (cal.skill_score > 0 ? "pos" : "neg") },
    { val: fmt.sig(cal.slope, 3), name: "Calibration slope", note: `1.00 is perfect. ${slopeNote}`, cls: "" },
    { val: fmt.pct(cal.base_rate, 1), name: "Base rate", note: `Mean stated probability was ${fmt.pct(cal.mean_probability, 1)}.`, cls: "" },
  ];
  for (const it of items) {
    const d = el("div", { class: "r-item" });
    const v = el("div", { class: "r-val" });
    if (it.cls) {
      v.appendChild(el("span", { class: it.cls }, it.val));
    } else {
      v.textContent = it.val;
    }
    d.appendChild(v);
    d.appendChild(el("div", { class: "r-name" }, it.name));
    d.appendChild(el("div", { class: "r-note" }, it.note));
    ro.appendChild(d);
  }
  $("hero-sub").textContent = cal.verdict.charAt(0).toUpperCase() + cal.verdict.slice(1) + ". The primary scoring channel: realised profit is a delayed and misleading per-decision label, so it is not the headline here.";

  // table view, so no value is gated behind a hover
  const t = el("table");
  const thead = el("thead");
  const hr = el("tr");
  for (const h of ["Band", "Decisions", "Mean stated", "Observed", "Gap"]) {
    hr.appendChild(el("th", { class: h === "Band" ? "" : "num" }, h));
  }
  thead.appendChild(hr);
  t.appendChild(thead);
  const tb = el("tbody");
  for (const b of cal.bins) {
    const tr = el("tr");
    tr.appendChild(el("td", {}, b.label));
    tr.appendChild(el("td", { class: "num" }, String(b.n)));
    tr.appendChild(el("td", { class: "num" }, fmt.pct(b.predicted, 1)));
    tr.appendChild(el("td", { class: "num" }, fmt.pct(b.observed, 1)));
    tr.appendChild(el("td", { class: "num" }, (b.gap >= 0 ? "+" : "") + fmt.pct(b.gap, 1)));
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  $("cal-table").replaceChildren(t);
}

function renderMiss(m) {
  barChart($("missdir"), [
    { label: "Took a bad trade", value: m.took_bad_trade, color: css("--series-2"), note: "entry-side error" },
    { label: "Skipped a good trade", value: m.skipped_good_trade, color: css("--series-1"), note: "abstention-side error" },
    { label: "Correct trade", value: m.correct_trade, color: css("--axis") },
    { label: "Correct abstention", value: m.correct_abstention, color: css("--axis") },
  ], { labelW: 170, title: "Error direction", rowH: 30 });
  legend($("missdir"), [
    { color: css("--series-2"), label: "entry error" },
    { color: css("--series-1"), label: "abstention error" },
    { color: css("--axis"), label: "correct" },
  ]);
  $("missdir-cap").textContent =
    `Entry error rate ${fmt.pct(m.entry_error_rate, 0)} of trades taken; abstention error rate ${fmt.pct(m.abstention_error_rate, 0)} of abstentions. ${m.unresolved} decision(s) unresolved.`;
  $("miss-reading").textContent = m.reading.charAt(0).toUpperCase() + m.reading.slice(1) + ".";
}

function renderGates(s) {
  barChart($("gatewall"), s.gate_wall.map((g) => ({
    label: g.gate.replace(/_/g, " "),
    value: g.count,
    color: g.hard_stop ? css("--series-2") : css("--series-1"),
    note: g.hard_stop ? "hard stop" : null,
  })), { labelW: 230, title: "Gate wall" });
  legend($("gatewall"), [
    { color: css("--series-1"), label: "gate" },
    { color: css("--series-2"), label: "hard stop (short-circuits at triage)" },
  ]);

  const mk = (mount, obj, total) => {
    const n = $(mount);
    n.replaceChildren();
    for (const [k, v] of Object.entries(obj)) {
      const r = el("div", { class: "kv" });
      r.appendChild(el("span", { class: "k" }, k.replace(/_/g, " ")));
      r.appendChild(el("span", { class: "v" }, `${v}  (${fmt.pct(v / total, 0)})`));
      n.appendChild(r);
    }
  };
  const totR = Object.values(s.rulings).reduce((a, b) => a + b, 0) || 1;
  const totA = Object.values(s.actions).reduce((a, b) => a + b, 0) || 1;
  mk("rulings", s.rulings, totR);
  mk("actions", s.actions, totA);
}

function renderOutcomes(o) {
  const ro = $("out-readout");
  ro.className = "readout grid4";
  ro.replaceChildren();
  const items = [
    { val: fmt.r(o.expectancy_r), name: "Expectancy per trade", cls: o.expectancy_r >= 0 ? "pos" : "neg" },
    { val: fmt.pct(o.win_rate, 0), name: "Win rate", note: "Not the objective. Read it beside the left tail." },
    { val: fmt.r(o.max_drawdown_r), name: "Max drawdown", cls: "neg" },
    { val: fmt.r(o.worst_r), name: "Worst single trade", cls: "neg" },
    { val: o.profit_factor === null ? "—" : fmt.sig(o.profit_factor, 2), name: "Profit factor" },
    { val: String(o.n), name: "Resolved trades" },
    { val: fmt.r(o.avg_win_r), name: "Average win" },
    { val: fmt.r(o.avg_loss_r), name: "Average loss", cls: "neg" },
  ];
  for (const it of items) {
    const d = el("div", { class: "r-item" });
    const v = el("div", { class: "r-val sm" });
    if (it.cls) v.appendChild(el("span", { class: it.cls }, it.val));
    else v.textContent = it.val;
    d.appendChild(v);
    d.appendChild(el("div", { class: "r-name" }, it.name));
    if (it.note) d.appendChild(el("div", { class: "r-note" }, it.note));
    ro.appendChild(d);
  }
  lineChart($("equity"), o.equity_r, { title: "Cumulative R" });
  const perTrade = o.equity_r.map((v, i) => (i ? v - o.equity_r[i - 1] : v));
  histogram($("rdist"), perTrade);
  $("out-reading").textContent = o.reading.charAt(0).toUpperCase() + o.reading.slice(1) + ".";
}

function table(cols, rows, opts = {}) {
  const t = el("table");
  const thead = el("thead");
  const hr = el("tr");
  for (const c of cols) hr.appendChild(el("th", { class: c.num ? "num" : "" }, c.label));
  thead.appendChild(hr);
  t.appendChild(thead);
  const tb = el("tbody");
  if (!rows.length) {
    const tr = el("tr");
    const td = el("td", { colspan: cols.length, class: "wrap" }, opts.empty || "Nothing yet.");
    td.style.color = css("--text-muted");
    tr.appendChild(td);
    tb.appendChild(tr);
  }
  for (const r of rows) {
    const tr = el("tr");
    if (opts.onClick) {
      tr.className = "clickable";
      tr.tabIndex = 0;
      tr.addEventListener("click", () => opts.onClick(r));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); opts.onClick(r); } });
    }
    for (const c of cols) {
      const td = el("td", { class: (c.num ? "num" : "") + (c.wrap ? " wrap" : "") });
      const v = c.render ? c.render(r) : r[c.key];
      if (v instanceof Node) td.appendChild(v);
      else td.textContent = v === null || v === undefined || v === "" ? "—" : String(v);
      tr.appendChild(td);
    }
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  return t;
}

function actionTag(a) {
  const s = el("span", { class: "tag" });
  s.appendChild(el("span", { class: "dot dot-" + (a || "no_trade") }));
  s.appendChild(el("span", {}, (a || "").replace(/_/g, " ")));
  return s;
}

function flags(r) {
  const w = el("span");
  if (r.load_bearing_convention === "true") w.appendChild(el("span", { class: "flag hard" }, "H1 convention"));
  if (r.load_bearing_model_default === "true") w.appendChild(el("span", { class: "flag hard" }, "H1 default"));
  if (r.undiscriminable === "true") w.appendChild(el("span", { class: "flag" }, "undiscriminable"));
  if (r.operator_comment) w.appendChild(el("span", { class: "flag" }, "comment"));
  if (!w.childNodes.length) w.textContent = "—";
  return w;
}

function isFlagged(r) {
  return r.load_bearing_convention === "true" || r.load_bearing_model_default === "true" ||
    r.undiscriminable === "true" || Boolean(r.operator_comment);
}

function renderDecisions() {
  const all = STATE.decisions;
  const fa = $("f-action").value, fp = $("f-playbook").value, fs = $("f-symbol").value;
  const flagged = $("f-flagged").checked;
  const rows = all.filter((r) =>
    (!fa || r.action === fa) && (!fp || r.playbook === fp) && (!fs || r.symbol === fs) &&
    (!flagged || isFlagged(r))
  );
  $("f-count").textContent = `${rows.length} of ${all.length} shown`;

  const cols = [
    { label: "When", key: "ts_utc", render: (r) => fmt.ts(r.ts_utc) },
    { label: "Action", render: (r) => actionTag(r.action) },
    { label: "Symbol", key: "symbol" },
    { label: "Playbook", key: "playbook" },
    { label: "Ruling", render: (r) => (r.s2_tradeability || "").replace(/_/g, " ") },
    { label: "Prob", num: true, render: (r) => (num(r.probability) === null ? "—" : fmt.pct(num(r.probability), 0)) },
    { label: "Size", num: true, key: "size" },
    { label: "Risk", num: true, render: (r) => (num(r.risk_currency) === null ? "—" : fmt.usd(num(r.risk_currency))) },
    { label: "Result", num: true, render: (r) => {
      const o = num(r.outcome_r), c = num(r.counterfactual_r);
      if (o !== null) return fmt.r(o);
      if (c !== null) return fmt.r(c) + " cf";
      return "—";
    } },
    { label: "Gates", wrap: true, render: (r) => (r.gates_fired || "").replace(/;/g, ", ").replace(/_/g, " ") },
    { label: "Flags", wrap: true, render: flags },
  ];
  $("decisions").replaceChildren(table(cols, rows, {
    onClick: (r) => openCard(r.decision_id),
    empty: "No decisions match these filters.",
  }));
}

function renderValidation(v, th) {
  const cols = [
    { label: "Playbook", key: "playbook" },
    { label: "Spec", render: (r) => (r.has_spec ? "yes" : "missing") },
    { label: "Autonomy", key: "autonomy" },
    { label: "Trials", num: true, key: "n_trials" },
    { label: "Distinct params", num: true, key: "n_distinct" },
    { label: "Trial SR variance", num: true, render: (r) => fmt.sig(r.sr_variance, 5) },
    { label: "DSR", num: true, render: () => "not run" },
    { label: "PBO", num: true, render: () => "not run" },
  ];
  $("validation").replaceChildren(table(cols, v.per_playbook, {
    empty: "No trials logged. Nothing has been searched yet.",
  }));

  const h = $("holdout");
  h.replaceChildren();
  h.appendChild(el("div", {}, v.holdout_status));
  h.appendChild(el("div", {}, `${v.n_trials_total} trial(s) logged in total. Promotion needs DSR ≥ ${th.dsr_promote} and PBO ≤ ${th.pbo_promote}, measured at 2× modelled cost. No playbook has been validated yet: the sleeves are Phase 3.`));
}

function renderChase(items, n) {
  const cols = [
    { label: "Owed", render: (r) => (r.kind === "unresolved_falsifier" ? "falsifier" : "counterfactual") },
    { label: "Symbol", key: "symbol" },
    { label: "Action", render: (r) => actionTag(r.action) },
    { label: "Observable", key: "observable" },
    { label: "Horizon", render: (r) => fmt.ts(r.horizon) },
    { label: "Overdue", num: true, render: (r) => (r.overdue_hours === null ? "—" : (r.overdue_hours > 0 ? `${r.overdue_hours.toFixed(0)}h` : "not due")) },
  ];
  $("chase").replaceChildren(table(cols, items, {
    onClick: (r) => openCard(r.decision_id),
    empty: "Nothing outstanding. Every decision has been adjudicated.",
  }));
}

function renderUniverse(rows) {
  const cols = [
    { label: "Symbol", key: "symbol" },
    { label: "Cluster", key: "cluster" },
    { label: "Session", render: (r) => {
      const s = el("span", { class: "tag" });
      const d = el("span", { class: "dot" });
      d.style.background = r.session_open ? css("--good") : css("--text-muted");
      s.appendChild(d);
      s.appendChild(el("span", {}, (r.session_open ? "open — " : "closed — ") + r.session_label.replace(/_/g, " ")));
      return s;
    } },
    { label: "24/7", render: (r) => (r.always_open ? "yes" : "no") },
    { label: "Broker stop", render: (r) => (r.native_stops ? "native" : "synthetic only") },
    { label: "Spec", render: (r) => (r.spec_verified ? "verified" : "unverified") },
    { label: "Risk / unit", num: true, render: (r) => (r.risk_per_unit === null ? "—" : fmt.usd(r.risk_per_unit)) },
    { label: "Affordable", num: true, key: "affordable" },
    { label: "Cost of notional", num: true, render: (r) => (r.cost_pct_notional === null ? "—" : fmt.pct(r.cost_pct_notional, 3)) },
  ];
  $("universe").replaceChildren(table(cols, rows));
}

// ---------------------------------------------------------------- card

async function openCard(id) {
  const res = await fetch("/api/decision/" + encodeURIComponent(id), { credentials: "same-origin" });
  if (!res.ok) return;
  const d = await res.json();
  const b = $("card-body");
  b.replaceChildren();

  const section = (title) => { b.appendChild(el("h3", {}, title)); };
  const fields = (pairs) => {
    const dl = el("dl", { class: "fields" });
    for (const [k, v, isText] of pairs) {
      dl.appendChild(el("dt", {}, k));
      dl.appendChild(el("dd", { class: isText ? "txt" : "" }, v === "" || v === null || v === undefined ? "—" : String(v)));
    }
    b.appendChild(dl);
  };

  $("card-h").textContent = `${d.symbol || "—"} — ${(d.action || "").replace(/_/g, " ")}`;

  section("The ruling");
  fields([
    ["Decided", fmt.ts(d.ts_utc)],
    ["Playbook", `${d.playbook || "—"} (${d.sleeve || "—"})`],
    ["Tier", d.tier],
    ["S1 provenance", d.s1_provenance],
    ["S2 tradeability", (d.s2_tradeability || "").replace(/_/g, " ")],
    ["S3 data dependent", d.s3_data_dependent],
    ["S4 structure", d.s4_structure_class],
    ["Stated probability", num(d.probability) === null ? "—" : fmt.pct(num(d.probability), 1) + " (" + (d.probability_source || "") + ")"],
  ]);

  section("Assumption ledger");
  const tr = el("div", { class: "tagrow" });
  const tags = [
    ["DATA-verified", d.n_data_verified, false],
    ["RULE-stated", d.n_rule_stated, false],
    ["CONVENTION", d.n_convention, d.load_bearing_convention === "true"],
    ["MODEL-DEFAULT", d.n_model_default, d.load_bearing_model_default === "true"],
  ];
  for (const [name, n, bad] of tags) {
    const t = el("span", { class: "atag " + (bad ? "bad" : Number(n) > 0 ? "ok" : "") });
    t.appendChild(el("span", { class: "n" }, String(n || 0)));
    t.appendChild(el("span", {}, name));
    if (bad) t.appendChild(el("span", {}, "— load-bearing"));
    tr.appendChild(t);
  }
  b.appendChild(tr);
  if (d.load_bearing_convention === "true" || d.load_bearing_model_default === "true") {
    b.appendChild(el("div", { class: "blocker" },
      "Hard rule H1: a load-bearing CONVENTION or MODEL-DEFAULT assumption is a no-trade, no weighing. Not discount it — no trade."));
  }
  fields([
    ["Obvious-answer inversion", d.obvious_answer_inversion, true],
    ["Model-default test", d.model_default_test, true],
    ["Inference limit", d.inference_limit, true],
  ]);

  section("Discrimination");
  fields([
    ["Competing hypotheses", d.n_hypotheses],
    ["Excluded by an observable", d.n_excluded_by_observable],
    ["Undiscriminable", d.undiscriminable],
  ]);
  if (d.undiscriminable === "true") {
    b.appendChild(el("div", { class: "blocker" },
      "An alternative is excluded only by a lower prior, not by an observable. The data does not discriminate, so this is a no-trade however far ahead the leading hypothesis sits."));
  }

  section("Multi-timeframe");
  fields([
    ["Context", d.mtf_context_state],
    ["Setup", d.mtf_setup_state],
    ["Trigger", d.mtf_trigger_state],
    ["Aligned", d.mtf_aligned],
    ["Regime", `${d.regime || "—"} (confidence ${d.regime_confidence || "—"})`],
    ["Session at decision", (d.session_state || "").replace(/_/g, " ")],
  ]);

  section("Ticket and the four-part exit");
  fields([
    ["Side", d.side],
    ["Entry", d.entry_price ? `${d.entry_price} (${d.entry_type || ""})` : "—"],
    ["Size", `${d.size || "—"} (computed ${d.size_computed_raw || "—"})`],
    ["1. Hard stop", d.stop_price],
    ["2. Target / trail", d.target_price ? `${d.target_price} — ${d.trail_rule || "no trail"}` : "—"],
    ["3. Time stop", d.time_stop_utc ? `${fmt.ts(d.time_stop_utc)} (max ${d.max_hold_minutes || "—"} min)` : "—"],
    ["4. Falsifier", d.falsifier_observable ? `${d.falsifier_observable} at ${d.falsifier_level} by ${fmt.ts(d.falsifier_horizon_utc)}` : "—", true],
    ["Risk", d.risk_currency ? `${fmt.usd(num(d.risk_currency))} (${fmt.pct(num(d.risk_pct_portfolio), 3)})` : "—"],
    ["Modelled cost", d.modelled_cost_currency ? `${fmt.usd(num(d.modelled_cost_currency))} — edge:cost ${d.edge_to_cost_ratio || "—"}` : "—"],
    ["Tolerance band", d.tolerance_band_low ? `${d.tolerance_band_low} – ${d.tolerance_band_high} (survives both edges: ${d.survives_both_edges})` : "—"],
  ]);

  section("Gates");
  fields([
    ["Fired", (d.gates_fired || "").replace(/;/g, ", ").replace(/_/g, " ") || "none", true],
    ["Blocking class", (d.gate_class_blocking || "").replace(/_/g, " ")],
  ]);

  section("Labels");
  fields([
    ["Process label", d.process_label],
    ["Falsifier outcome", d.falsifier_outcome],
    ["Realised R", d.outcome_r ? fmt.r(num(d.outcome_r)) : "—"],
    ["MAE / MFE", d.outcome_mae_r ? `${fmt.r(num(d.outcome_mae_r))} / ${fmt.r(num(d.outcome_mfe_r))}` : "—"],
    ["Slippage vs model", d.slippage_vs_model_ticks ? `${d.slippage_vs_model_ticks} ticks` : "—"],
    ["Counterfactual R", d.counterfactual_r ? fmt.r(num(d.counterfactual_r)) : "—"],
  ]);

  section("Blind verification");
  fields([
    ["Verifier direction", d.verifier_direction],
    ["Agreed", d.verifier_agreed],
    ["Model", d.verifier_model],
    ["Mismatch", d.mismatch_type],
  ]);
  if (d.mismatch_type === "direction") {
    b.appendChild(el("div", { class: "blocker" },
      "Directions disagree. That is affirmative evidence the data does not discriminate, so it is a no-trade — not a tie to break, and not a case for the more senior seat."));
  }

  section("Provenance and comments");
  fields([
    ["Decision id", d.decision_id],
    ["Scan", `${d.scan_id || "—"} (rank ${d.scan_rank || "—"} of ${d.scan_universe_size || "—"})`],
    ["Mandate hash", d.risk_config_hash],
    ["Code version", d.code_version],
    ["Operator comment", d.operator_comment, true],
    ["Review comment", d.review_comment, true],
    ["Pitfalls cited", d.pitfall_citations],
  ]);

  $("card").hidden = false;
  $("card-backdrop").hidden = false;
  $("card-close").focus();
}

function closeCard() {
  $("card").hidden = true;
  $("card-backdrop").hidden = true;
}

// ---------------------------------------------------------------- boot

function populateFilters() {
  const uniq = (key) => [...new Set(STATE.decisions.map((r) => r[key]).filter(Boolean))].sort();
  for (const [id, key] of [["f-action", "action"], ["f-playbook", "playbook"], ["f-symbol", "symbol"]]) {
    const sel = $(id);
    const current = sel.value;
    sel.replaceChildren(el("option", { value: "" }, "all"));
    for (const v of uniq(key)) sel.appendChild(el("option", { value: v }, String(v).replace(/_/g, " ")));
    sel.value = current;
  }
}

async function load() {
  const res = await fetch("/api/state", { credentials: "same-origin" });
  if (!res.ok) {
    document.body.prepend(el("div", { class: "banner" }, "Could not load state. Restart tools/dashboard.py and use the fresh URL it prints."));
    return;
  }
  STATE = await res.json();

  renderShell(STATE.shell);
  renderSummary(STATE.shell, STATE.capital, STATE.outcomes);
  $("stamp").textContent = "read " + fmt.ts(STATE.generated_utc);

  if (STATE.is_demo) {
    $("demo-banner").hidden = false;
    $("demo-detail").textContent = `${STATE.n_demo_rows} of the rows below were generated by tools/make_demo_data.py so the panels can be seen working.`;
  } else {
    $("demo-banner").hidden = true;
  }

  renderConnection(STATE.shell.connection, STATE.shell.services.broker);
  renderSysstate(STATE.annunciators);
  renderAttention(STATE.annunciators);
  renderTrades();
  renderCapital(STATE.capital);
  renderCalibration(STATE.calibration, STATE.thresholds);
  renderMiss(STATE.miss_direction);
  renderGates(STATE);
  populateFilters();
  renderDecisions();
  renderOutcomes(STATE.outcomes);
  renderValidation(STATE.validation, STATE.thresholds);
  renderChase(STATE.chase, STATE.n_chase);
  renderUniverse(STATE.universe);
}

function applyTheme(t) {
  if (t) document.documentElement.setAttribute("data-theme", t);
  else document.documentElement.removeAttribute("data-theme");
  try { t ? localStorage.setItem("tm_theme", t) : localStorage.removeItem("tm_theme"); } catch { /* private window */ }
  if (STATE) {
    // Charts read colours from CSS custom properties at draw time, so they need redrawing.
    renderCalibration(STATE.calibration, STATE.thresholds);
    renderMiss(STATE.miss_direction);
    renderGates(STATE);
    renderOutcomes(STATE.outcomes);
  }
  // The Design Center's preview chart resolves colours the same way.
  if (window.TM.views && window.TM.views.redrawDesignCharts) window.TM.views.redrawDesignCharts();
}

/* The guide: a static explainer, openable from anywhere. */
function toggleGuide(open) {
  $("guide-pop").hidden = !open;
  $("guide-backdrop").hidden = !open;
  if (open) $("guide-close").focus();
}
$("guide-open").addEventListener("click", () => toggleGuide(true));
$("guide-close").addEventListener("click", () => toggleGuide(false));
$("guide-backdrop").addEventListener("click", () => toggleGuide(false));

// With the sign-in gate off, Sign out would do nothing — hide it rather than lie.
fetch("/api/access", { credentials: "same-origin" })
  .then((r) => r.json())
  .then((d) => { if (d.open_access) $("signout").hidden = true; })
  .catch(() => { /* older server without the probe: leave the button */ });

$("refresh").addEventListener("click", load);
$("signout").addEventListener("click", async () => {
  // End this browser session only: clear the cookie server-side, land on the sign-in gate.
  // The server and anything it supervises keep running.
  try {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
  } catch { /* server gone — the gate will say so */ }
  window.location.replace("/");
});
$("card-close").addEventListener("click", closeCard);
$("card-backdrop").addEventListener("click", closeCard);
$("attn-chip").addEventListener("click", () => toggleAttn());
$("attn-close").addEventListener("click", () => toggleAttn(false));
$("attn-prev").addEventListener("click", () => showAttnItem(ATTN.i - 1));
$("attn-next").addEventListener("click", () => showAttnItem(ATTN.i + 1));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeCard(); toggleAttn(false); toggleGuide(false); }
});
for (const id of ["f-action", "f-playbook", "f-symbol", "f-flagged"]) {
  $(id).addEventListener("change", renderDecisions);
}
/* Dark terminal is the default (spec 6.1); the toggle flips to the light token set and back. */
$("theme").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme");
  applyTheme(cur === "light" ? null : "light");
});

try {
  const saved = localStorage.getItem("tm_theme");
  if (saved === "light") document.documentElement.setAttribute("data-theme", "light");
} catch { /* storage unavailable */ }

// ---------------------------------------------------------------- views

/* Shared helpers for views.js, exposed on one namespace rather than duplicated. */
window.TM = { $, el, svg, fmt, css, showTip, hideTip, attachTip, table };

/* Four primary workspaces plus utility destinations (spec section 4). Deep links are
 * hash routes so Back/Forward restore the previous selection. */
const VIEWS = ["command", "desk", "lab", "design", "ops", "readiness"];
const LEGACY_NAMES = { measure: "command", admin: "ops" };
/* The Strategy Studio is one unit with two sections: Design (view "design") and
 * Evidence & tests (view "lab"). The lab has no header tab of its own; both sections light
 * the same Strategy Studio tab and switch via the strip at the top of each. */
const TAB_OF = { lab: "design" };

/* One sentence per workspace, shown under the operations strip. The names are spec-mandated;
 * this line is what makes them legible to someone who did not write the spec. */
const VIEW_SUBTITLES = {
  command: "Supervise what is running: calibration, capital, and what needs you. Mostly empty until real decisions accumulate — that is honest, not broken.",
  desk: "Ask one strategy about one instrument right now: every rule it checked, the value it saw, every gate, and the exact ticket it would place.",
  lab: "Strategy Studio — Evidence & tests: the test suites and the validation harness. Promotion takes evidence from here, never a good-looking chart.",
  design: "Strategy Studio — Design: create a draft, set its timeframes and thresholds, chart it, test it, save it to a file. Start here.",
  ops: "Service health, data store contents, and operational jobs.",
  readiness: "Everything that still blocks live trading, by name. Live stays locked until each gate is configured.",
};

async function showView(name, { push = true } = {}) {
  name = LEGACY_NAMES[name] || name;
  if (!VIEWS.includes(name)) name = "command";
  for (const v of VIEWS) {
    const node = $("view-" + v);
    if (node) node.hidden = v !== name;
  }
  for (const b of document.querySelectorAll(".tab")) {
    const on = b.dataset.view === (TAB_OF[name] || name);
    b.classList.toggle("is-on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  }
  const sub = $("view-subtitle");
  if (sub) sub.textContent = VIEW_SUBTITLES[name] || "";
  try { localStorage.setItem("tm_view", name); } catch { /* private window */ }
  if (push && location.hash !== "#/" + name) {
    history.pushState(null, "", "#/" + name);
  }

  // Each view loads its own data the first time it is opened, so the initial page load stays
  // fast and a view that needs a subprocess does not run one until it is actually looked at.
  const v = window.TM.views;
  if (!v) return;
  try {
    if (name === "command" && v.initRun) { await v.initRun(); }
    if (name === "desk") { await v.initDesk(); }
    if (name === "lab") { await v.initLab(); }
    if (name === "design") { await v.initDesign(); }
    if (name === "ops") { await v.initAdmin(); }
    if (name === "readiness") { await v.initReadiness(); }
  } catch (e) {
    const mount = $("view-" + name);
    if (mount) mount.prepend(el("div", { class: "banner" }, "Could not load this view: " + e.message));
  }
}

function viewFromHash() {
  const m = /^#\/([a-z]+)/.exec(location.hash || "");
  return m ? m[1] : null;
}

window.TM.showView = showView; // views.js navigates (e.g. Design Center -> Trading Desk)

for (const b of document.querySelectorAll(".tab")) {
  b.addEventListener("click", () => showView(b.dataset.view));
}
for (const b of document.querySelectorAll(".studio-strip .vbtn")) {
  b.addEventListener("click", () => showView(b.dataset.studio));
}
window.addEventListener("hashchange", () => {
  const v = viewFromHash();
  if (v) showView(v, { push: false });
});

// ---------------------------------------------------------------- palette

/* Ctrl+K command palette. Navigation only: commands that change state are typed backend
 * calls behind their own controls, never free text (spec 7.5). */
const PALETTE_ITEMS = [
  { label: "Command Center", kind: "workspace", go: "command" },
  { label: "Trading Desk", kind: "workspace", go: "desk" },
  { label: "Strategy Studio — Design", kind: "workspace", go: "design" },
  { label: "Strategy Studio — Evidence & tests", kind: "workspace", go: "lab" },
  { label: "System Operations", kind: "destination", go: "ops" },
  { label: "Production Readiness", kind: "destination", go: "readiness" },
  { label: "Instrument universe", kind: "panel", go: "lab", anchor: "uni-h" },
  { label: "Hard rule enforcement", kind: "panel", go: "ops", anchor: "rules-h" },
  { label: "Mandate (read-only)", kind: "panel", go: "ops", anchor: "mand-h" },
  { label: "Decision history", kind: "panel", go: "command", anchor: "dec-h" },
];
let paletteIdx = 0;

function openPalette() {
  $("palette").hidden = false;
  $("palette-backdrop").hidden = false;
  $("palette-input").value = "";
  paletteIdx = 0;
  renderPalette("");
  $("palette-input").focus();
}

function closePalette() {
  $("palette").hidden = true;
  $("palette-backdrop").hidden = true;
}

function paletteMatches(q) {
  q = q.trim().toLowerCase();
  return PALETTE_ITEMS.filter((it) => !q || it.label.toLowerCase().includes(q));
}

function renderPalette(q) {
  const list = $("palette-list");
  list.replaceChildren();
  const items = paletteMatches(q);
  paletteIdx = Math.max(0, Math.min(paletteIdx, items.length - 1));
  items.forEach((it, i) => {
    const li = el("li", { class: i === paletteIdx ? "is-active" : "", role: "option" });
    li.appendChild(el("span", {}, it.label));
    li.appendChild(el("span", { class: "p-kind" }, it.kind));
    li.addEventListener("click", () => goPalette(it));
    list.appendChild(li);
  });
  if (!items.length) list.appendChild(el("li", {}, "No match."));
}

async function goPalette(it) {
  closePalette();
  await showView(it.go);
  if (it.anchor) {
    const n = $(it.anchor);
    if (n) n.scrollIntoView({ block: "start" });
  }
}

$("palette-open").addEventListener("click", openPalette);
$("palette-backdrop").addEventListener("click", closePalette);
$("palette-input").addEventListener("input", (e) => renderPalette(e.target.value));
$("palette-input").addEventListener("keydown", (e) => {
  const items = paletteMatches($("palette-input").value);
  if (e.key === "ArrowDown") { e.preventDefault(); paletteIdx++; renderPalette($("palette-input").value); }
  else if (e.key === "ArrowUp") { e.preventDefault(); paletteIdx--; renderPalette($("palette-input").value); }
  else if (e.key === "Enter" && items.length) { e.preventDefault(); goPalette(items[paletteIdx] || items[0]); }
});
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    $("palette").hidden ? openPalette() : closePalette();
  }
  if (e.key === "Escape" && !$("palette").hidden) closePalette();
});

// ---------------------------------------------------------------- boot

load().then(() => {
  let start = viewFromHash();
  if (!start) {
    try { start = localStorage.getItem("tm_view") || "command"; } catch { start = "command"; }
  }
  // views.js registers window.TM.views as a module, which may land after this line.
  setTimeout(() => showView(start, { push: false }), 0);
});
