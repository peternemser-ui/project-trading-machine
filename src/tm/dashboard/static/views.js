/* Trade desk, Test lab and Admin views.
 *
 * Loaded as a module by app.js. Shares its DOM helpers through the small API app.js exports on
 * window.TM, rather than duplicating them.
 *
 * All ledger- and config-derived text goes in with textContent. The playbook spec is rendered
 * by a deliberately tiny markdown subset (see renderMarkdown) that builds DOM nodes rather than
 * assembling an HTML string, so a spec file can never inject markup.
 */

"use strict";

const { $, el, fmt, css } = window.TM;

let PLAYBOOKS = null;
let DESK = null;
let LAB = null;
let ADMIN = null;

// ---------------------------------------------------------------- shared

async function getJSON(url) {
  const r = await fetch(url, { credentials: "same-origin" });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail || detail;
    } catch { /* non-JSON error body */ }
    throw new Error(detail);
  }
  return r.json();
}

function chip(status) {
  const labels = { pass: "pass", stop: "refused", warn: "pass, with a warning", skipped: "not evaluated" };
  return el("span", { class: "chip " + status }, labels[status] || status);
}

/* A very small markdown subset, rendered to DOM nodes.
 *
 * Builds nodes instead of an HTML string so a playbook spec -- a file on disk that a future
 * version of this system might fetch from anywhere -- cannot inject markup. Handles only what
 * the specs actually use: headings, paragraphs, lists, tables, blockquotes, rules, and inline
 * bold/code. Anything else renders as plain text, which is the safe failure. */
function renderMarkdown(md, mount) {
  mount.replaceChildren();
  const lines = String(md || "").split(/\r?\n/);
  let i = 0;

  const inline = (text, parent) => {
    // **bold** and `code`; everything else is literal text.
    const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      const tok = m[0];
      if (tok.startsWith("**")) parent.appendChild(el("strong", {}, tok.slice(2, -2)));
      else parent.appendChild(el("code", {}, tok.slice(1, -1)));
      last = m.index + tok.length;
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
  };

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) { i++; continue; }

    if (/^-{3,}\s*$/.test(line)) { mount.appendChild(el("hr")); i++; continue; }

    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      const tag = "h" + Math.min(3, h[1].length);
      const node = el(tag);
      inline(h[2], node);
      mount.appendChild(node);
      i++;
      continue;
    }

    if (line.startsWith("> ")) {
      const bq = el("blockquote");
      while (i < lines.length && lines[i].startsWith("> ")) {
        const p = el("p");
        inline(lines[i].slice(2), p);
        bq.appendChild(p);
        i++;
      }
      mount.appendChild(bq);
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const ul = el("ul");
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const li = el("li");
        inline(lines[i].replace(/^\s*[-*]\s+/, ""), li);
        ul.appendChild(li);
        i++;
      }
      mount.appendChild(ul);
      continue;
    }

    if (line.trim().startsWith("|")) {
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(lines[i]);
        i++;
      }
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const t = el("table");
      const body = el("tbody");
      rows.forEach((r, ri) => {
        if (/^\s*\|[\s:|-]+\|\s*$/.test(r)) return; // the separator row
        const tr = el("tr");
        for (const c of cells(r)) {
          const cell = el(ri === 0 ? "th" : "td");
          inline(c, cell);
          tr.appendChild(cell);
        }
        (ri === 0 ? t.appendChild(el("thead")).appendChild(tr) : body.appendChild(tr));
      });
      t.appendChild(body);
      const wrap = el("div", { class: "table-wrap" });
      wrap.appendChild(t);
      mount.appendChild(wrap);
      continue;
    }

    const p = el("p");
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|\s*[-*]\s|>\s|\|)/.test(lines[i]) && !/^-{3,}\s*$/.test(lines[i])) {
      buf.push(lines[i]);
      i++;
    }
    inline(buf.join(" "), p);
    mount.appendChild(p);
  }
}

// ---------------------------------------------------------------- trade desk

export async function initDesk() {
  if (PLAYBOOKS) return;
  PLAYBOOKS = await getJSON("/api/playbooks");
  const sel = $("d-playbook");
  sel.replaceChildren();
  for (const p of PLAYBOOKS.playbooks) {
    sel.appendChild(el("option", { value: p.name }, `${p.name}  (${p.sleeve})`));
  }
  syncSymbols();
  sel.addEventListener("change", () => { syncSymbols(); runDesk(); });
  $("d-symbol").addEventListener("change", runDesk);
  $("d-regime").addEventListener("change", runDesk);
  $("d-simulate").addEventListener("change", runDesk);
  $("d-run").addEventListener("click", runDesk);
  $("d-find").addEventListener("click", findFiring);
  $("d-bar").addEventListener("change", runDesk);
  $("d-prev").addEventListener("click", () => stepBar(-25));
  $("d-next").addEventListener("click", () => stepBar(25));
  await runDesk();
}

function currentPlaybook() {
  return PLAYBOOKS.playbooks.find((p) => p.name === $("d-playbook").value);
}

function syncSymbols() {
  const pb = currentPlaybook();
  const sel = $("d-symbol");
  const prev = sel.value;
  sel.replaceChildren();
  for (const s of pb.universe) sel.appendChild(el("option", { value: s }, s));
  sel.value = pb.universe.includes(prev) ? prev : pb.universe[0];
  // A trend playbook reaches only crypto and FX at this capital level; the option list is the
  // honest place for that to show up rather than a footnote.
  $("d-regime").value = pb.sleeve === "S1_trend" ? "trending" : "mean_reverting";
}

function deskQuery(bar) {
  const p = new URLSearchParams({
    playbook: $("d-playbook").value,
    symbol: $("d-symbol").value,
    regime: $("d-regime").value,
    simulate: $("d-simulate").checked ? "true" : "false",
    bar: String(bar === undefined ? $("d-bar").value : bar),
  });
  return "/api/tradedesk?" + p.toString();
}

function stepBar(delta) {
  const r = $("d-bar");
  r.value = String(Math.max(Number(r.min), Math.min(Number(r.max), Number(r.value) + delta)));
  runDesk();
}

async function runDesk(barOverride) {
  const mount = $("d-stages");
  mount.replaceChildren(el("p", { class: "cap" }, "running the pipeline..."));
  let d;
  try {
    d = await getJSON(deskQuery(barOverride));
  } catch (e) {
    mount.replaceChildren(el("div", { class: "empty" }, "Could not run: " + e.message));
    return;
  }
  DESK = d;

  const r = $("d-bar");
  r.max = String(d.n_bars - 1);
  r.value = String(d.bar_index);
  $("d-barlabel").textContent = `bar ${d.bar_index} of ${d.n_bars - 1} · ${fmt.ts(d.bar_ts)}`;

  const src = $("d-source");
  src.replaceChildren();
  if (d.simulate) {
    src.appendChild(el("span", { class: "sim" }, "SIMULATE"));
    src.appendChild(document.createTextNode(
      "unverified contract specs are downgraded from blocking to a warning so the whole " +
      "pipeline can be inspected. Nothing produced this way is transmissible. "
    ));
  }
  src.appendChild(document.createTextNode(
    `Data: ${d.data_source}. Timeframes: context ${d.timeframes.context}, setup ` +
    `${d.timeframes.setup}, trigger ${d.timeframes.trigger} (context bar ${fmt.ts(d.context_bar_ts)}).`
  ));

  const v = $("d-verdict");
  v.className = "verdict " + d.action;
  v.replaceChildren();
  v.appendChild(el("div", { class: "v-head" }, d.explain));
  v.appendChild(el("div", { class: "v-meta" },
    `Ruling ${d.s2.replace(/_/g, " ")} · stated probability ` +
    (d.probability === null ? "none" : fmt.pct(d.probability, 0)) +
    (d.side ? ` · direction candidate ${d.side}` : " · no direction candidate")
  ));

  mount.replaceChildren();
  for (const s of d.stages) {
    const row = el("div", { class: "stage " + s.status });
    row.appendChild(el("div", { class: "s-num" }, String(s.order)));
    const body = el("div");
    const title = el("div", { class: "s-title" });
    title.appendChild(el("span", {}, s.title));
    title.appendChild(chip(s.status));
    for (const g of s.gates) title.appendChild(el("span", { class: "chip stop" }, g.replace(/_/g, " ")));
    body.appendChild(title);
    body.appendChild(el("div", { class: "s-head" }, s.headline));
    if (s.detail.length) {
      const det = el("div", { class: "s-detail" });
      for (const line of s.detail) if (line.trim()) det.appendChild(el("div", {}, line));
      body.appendChild(det);
    }
    row.appendChild(body);
    mount.appendChild(row);
  }

  renderConditions(d);
  renderTicket(d);
  renderMarkdown(currentPlaybook().spec_markdown, $("d-spec"));
}

/* Walk forward until the pipeline reaches the end. Explicitly bounded and reports how far it
 * looked, because "found nothing" and "gave up" are different answers. */
async function findFiring() {
  const btn = $("d-find");
  btn.disabled = true;
  const original = btn.textContent;
  const start = Number($("d-bar").value);
  const max = Number($("d-bar").max);
  let found = null;
  let scanned = 0;
  for (let b = Math.max(330, start + 1); b <= max && scanned < 120; b += 7, scanned++) {
    btn.textContent = `searching... bar ${b}`;
    let d;
    try {
      d = await getJSON(deskQuery(b));
    } catch { break; }
    if (d.stopped_at === null) { found = b; break; }
  }
  btn.disabled = false;
  btn.textContent = original;
  if (found !== null) {
    await runDesk(found);
  } else {
    $("d-source").appendChild(el("div", {},
      ` No bar in the next ${scanned} sampled reached the end of the pipeline. ` +
      `Try a different market shape, or leave Simulate on: with specs unverified the gate ` +
      `panel refuses everything at stage 4.`
    ));
  }
}

function renderConditions(d) {
  const mount = $("d-conditions");
  mount.replaceChildren();
  if (!d.conditions.length) {
    mount.appendChild(el("p", { class: "cap" }, "The pipeline stopped before the signal stage, so no conditions were evaluated."));
    return;
  }
  const t = el("table");
  const thead = el("thead");
  const hr = el("tr");
  for (const h of ["Condition", "Feature", "Observed", "Test", "Verdict", "Why this condition exists"]) {
    hr.appendChild(el("th", { class: h === "Observed" ? "num" : "" }, h));
  }
  thead.appendChild(hr);
  t.appendChild(thead);
  const tb = el("tbody");
  let tier = null;
  for (const c of d.conditions) {
    if (c.tier !== tier) {
      tier = c.tier;
      const tr = el("tr");
      const td = el("td", { colspan: 6, class: "cond-tier" });
      const labels = {
        context: "Context — can only permit, never command",
        setup: "Setup — forms the signal",
        trigger: "Trigger — times the entry",
      };
      td.textContent = labels[tier] || tier;
      tr.appendChild(td);
      tb.appendChild(tr);
    }
    const tr = el("tr");
    tr.appendChild(el("td", {}, c.name));
    tr.appendChild(el("td", {}, c.feature));
    tr.appendChild(el("td", { class: "num mono" }, c.observed));
    tr.appendChild(el("td", { class: "mono" }, `${c.op} ${c.threshold}`));
    const vd = el("td");
    vd.appendChild(el("span", { class: "chip " + (c.passed ? "pass" : "stop") }, c.passed ? "pass" : "fail"));
    tr.appendChild(vd);
    tr.appendChild(el("td", { class: "cond-why" }, c.rationale || ""));
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  mount.appendChild(t);
}

function renderTicket(d) {
  const mount = $("d-ticket");
  mount.replaceChildren();
  if (!d.ticket) {
    const why = d.sizing
      ? `Sizing refused: ${d.sizing.explain}`
      : "The pipeline stopped before a ticket was assembled.";
    mount.appendChild(el("div", { class: "empty" }, why));
    if (d.sizing) {
      const g = el("div", { class: "kv-grid" });
      for (const [k, val] of [
        ["Computed size", d.sizing.raw_size.toFixed(4)],
        ["Risk per contract", fmt.usd(d.sizing.risk_per_contract)],
        ["Stop distance", d.sizing.stop_distance.toFixed(4)],
        ["Vol scalar", d.sizing.vol_scalar.toFixed(3)],
      ]) {
        const i = el("div", { class: "kvi" });
        i.appendChild(el("div", { class: "k" }, k));
        i.appendChild(el("div", { class: "v" }, val));
        g.appendChild(i);
      }
      mount.appendChild(g);
    }
    return;
  }

  const tk = d.ticket;
  const head = el("div", { class: "kv-grid" });
  for (const [k, val, cls] of [
    ["Order", `${tk.side} ${tk.size} ${d.symbol} @ ${tk.entry_price} ${tk.entry_type}`, ""],
    ["Risk", `${fmt.usd(tk.risk_currency)} (${fmt.pct(tk.risk_pct, 3)})`, ""],
    ["Modelled cost", fmt.usd(tk.modelled_cost), ""],
    ["Edge : cost", tk.edge_to_cost === null ? "—" : tk.edge_to_cost.toFixed(2) + "x", tk.edge_to_cost >= 2 ? "good" : "bad"],
    ["Time in force", tk.tif, ""],
    ["Contract month", tk.contract_month || "n/a", ""],
  ]) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v " + cls }, val));
    head.appendChild(i);
  }
  mount.appendChild(head);

  const parts = el("div", { class: "exit-parts" });
  const spec = [
    ["1", "Hard stop", tk.stop_price === null ? null : String(tk.stop_price)],
    ["2", "Target or trail", tk.target_price !== null ? `${tk.target_price} (${tk.trail_rule || "fixed"})` : (tk.trail_rule || null)],
    ["3", "Time stop", tk.time_stop_utc ? `${fmt.ts(tk.time_stop_utc)} · max ${tk.max_hold_minutes} min` : null],
    ["4", "Falsifier", tk.falsifier_observable ? `${tk.falsifier_observable}${tk.falsifier_level !== null ? " at " + tk.falsifier_level : ""}` : null],
  ];
  for (const [n, label, val] of spec) {
    const row = el("div", { class: "exit-part" + (val ? "" : " missing") });
    row.appendChild(el("div", { class: "e-n" }, n));
    const b = el("div");
    b.appendChild(el("div", { class: "e-label" }, label));
    b.appendChild(el("div", { class: "e-val" }, val || "MISSING — this order would be refused by H2"));
    row.appendChild(b);
    parts.appendChild(row);
  }
  mount.appendChild(parts);

  if (d.checks) {
    const h = el("h3", {}, `Checkers: ${d.checks.summary}`);
    h.style.marginTop = "1.3rem";
    mount.appendChild(h);
    if (d.checks.findings.length) {
      const wl = el("div", { class: "warnlist" });
      for (const f of d.checks.findings) {
        const w = el("div", { class: "wl" + (f.severity === "critical" ? " hard" : "") });
        w.appendChild(el("strong", {}, `[${f.rule}] ${f.field}: `));
        w.appendChild(document.createTextNode(f.message));
        wl.appendChild(w);
      }
      mount.appendChild(wl);
    } else {
      mount.appendChild(el("p", { class: "cap" }, "No findings. All five checkers clear."));
    }
  }
}

// ---------------------------------------------------------------- test lab

export async function initLab() {
  if (LAB) return;
  LAB = await getJSON("/api/testlab");
  const grid = $("lab-actions");
  grid.replaceChildren();
  for (const a of LAB.actions) {
    const card = el("div", { class: "labcard", id: "lab-" + a.key });
    card.appendChild(el("h3", {}, a.label));
    card.appendChild(el("p", {}, a.detail));
    const foot = el("div", { class: "l-foot" });
    const btn = el("button", { type: "button", class: "btn" }, "Run");
    btn.addEventListener("click", () => runLab(a.key, btn, card));
    foot.appendChild(btn);
    foot.appendChild(el("span", { class: "l-hint" }, a.duration_hint));
    card.appendChild(foot);
    grid.appendChild(card);
  }

  const bl = $("lab-blocked");
  bl.replaceChildren();
  bl.appendChild(el("h3", {}, "Cannot be run yet"));
  for (const b of LAB.not_runnable) {
    const row = el("div", { class: "bl" });
    row.appendChild(el("div", { class: "bl-n" }, b.label));
    row.appendChild(el("div", { class: "bl-r" }, b.reason));
    bl.appendChild(row);
  }
}

async function runLab(key, btn, card) {
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "Running...";
  card.className = "labcard running";
  $("lab-output").textContent = `Running ${key}...`;
  try {
    const r = await fetch("/api/testlab/run?action=" + encodeURIComponent(key), {
      method: "POST", credentials: "same-origin",
    });
    const d = await r.json();
    card.className = "labcard " + (d.passed ? "ok" : "bad");
    $("lab-output").textContent =
      `$ ${d.command}\nexit code ${d.exit_code} — ${d.passed ? "PASSED" : "FAILED"}\n` +
      "-".repeat(70) + "\n" + d.output;
  } catch (e) {
    card.className = "labcard bad";
    $("lab-output").textContent = "Could not run: " + e.message;
  }
  btn.disabled = false;
  btn.textContent = label;
}

// ---------------------------------------------------------------- admin

export async function initAdmin() {
  ADMIN = await getJSON("/api/admin");
  const a = ADMIN;

  const c = a.connection;
  const conn = $("a-conn");
  conn.replaceChildren();
  conn.appendChild(el("div", { class: "verdict " + (c.socket_open ? "trade" : "gate_blocked") },
  ));
  conn.firstChild.appendChild(el("div", { class: "v-head" }, c.headline));
  conn.firstChild.appendChild(el("div", { class: "v-meta" }, c.probe_detail));

  const g = el("div", { class: "kv-grid" });
  g.style.marginTop = "1.1rem";
  const mismatch = c.mode_configured !== c.mode_inferred_from_port;
  for (const [k, v, cls] of [
    ["Host", c.host, c.host === "127.0.0.1" ? "good" : "bad"],
    ["Port", String(c.port), ""],
    ["Mode (configured)", c.mode_configured, ""],
    ["Mode (from port)", c.mode_inferred_from_port, mismatch ? "bad" : (c.mode_inferred_from_port === "live" ? "bad" : "good")],
    ["Gateway", c.gateway, ""],
    ["Client id", String(c.client_id), ""],
    ["Read-only", c.readonly ? "yes" : "no", c.readonly ? "good" : "bad"],
    ["ib_async", c.ib_async_installed ? "installed" : "not installed", c.ib_async_installed ? "good" : "bad"],
    ["IBC auto-restart", c.use_ibc ? "enabled" : "disabled", c.use_ibc ? "good" : ""],
    ["Nightly reset (ET)", c.nightly_reset_window_et, c.in_nightly_reset ? "bad" : ""],
  ]) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v " + cls }, v));
    g.appendChild(i);
  }
  conn.appendChild(g);

  if (c.warnings.length) {
    const wl = el("div", { class: "warnlist" });
    for (const w of c.warnings) {
      wl.appendChild(el("div", { class: "wl" + (/MISMATCH|LIVE/.test(w) ? " hard" : "") }, w));
    }
    conn.appendChild(wl);
  }
  conn.appendChild(el("p", { class: "cap" },
    `Config file: ${c.config_path}${c.config_exists ? "" : " (does not exist; defaults in use)"}. ` +
    "Standard ports — " + Object.entries(c.standard_ports).map(([k, v]) => `${k} ${v}`).join(", ") + "."
  ));

  const pre = $("a-pre");
  pre.replaceChildren();
  const list = el("div", { class: "prelist" });
  for (const p of a.preconditions) {
    const row = el("div", { class: "pr" });
    row.appendChild(el("div", { class: "p-mark " + (p.satisfied ? "yes" : "no") }, p.satisfied ? "yes" : "no"));
    row.appendChild(el("div", { class: "p-label" }, p.label));
    row.appendChild(el("div", { class: "p-detail" }, p.detail));
    list.appendChild(row);
  }
  pre.appendChild(list);
  const n = a.preconditions.filter((p) => p.satisfied).length;
  pre.appendChild(el("p", { class: "reading" },
    `${n} of ${a.preconditions.length} satisfied. Orders ${a.can_transmit ? "could" : "cannot"} be transmitted.`
  ));

  const rt = el("table");
  const rh = el("tr");
  for (const h of ["Rule", "What it requires", "Enforced by", "Status"]) rh.appendChild(el("th", {}, h));
  rt.appendChild(el("thead")).appendChild(rh);
  const rb = el("tbody");
  for (const r of a.hard_rules) {
    const tr = el("tr");
    tr.appendChild(el("td", {}, r.rule));
    tr.appendChild(el("td", { class: "wrap" }, r.description));
    tr.appendChild(el("td", {}, r.enforced_by.join(", ") || "—"));
    const td = el("td");
    td.appendChild(el("span", { class: "chip " + (r.enforced ? "pass" : "stop") }, r.enforced ? "enforced" : "prose only"));
    tr.appendChild(td);
    rb.appendChild(tr);
  }
  rt.appendChild(rb);
  $("a-rules").replaceChildren(rt);

  const st = el("table");
  const sh = el("tr");
  for (const h of ["Symbol", "Cluster", "Type", "Exchange", "Tick", "Tick value", "Mult", "Spread", "Comm/side", "Stops", "Spec"]) {
    sh.appendChild(el("th", { class: ["Tick", "Tick value", "Mult", "Spread", "Comm/side"].includes(h) ? "num" : "" }, h));
  }
  st.appendChild(el("thead")).appendChild(sh);
  const sb = el("tbody");
  for (const i of a.instruments) {
    const tr = el("tr");
    tr.appendChild(el("td", {}, i.symbol));
    tr.appendChild(el("td", {}, i.cluster));
    tr.appendChild(el("td", {}, i.sec_type));
    tr.appendChild(el("td", {}, i.exchange));
    tr.appendChild(el("td", { class: "num mono" }, String(i.tick_size)));
    tr.appendChild(el("td", { class: "num mono" }, String(i.tick_value)));
    tr.appendChild(el("td", { class: "num mono" }, String(i.multiplier)));
    tr.appendChild(el("td", { class: "num mono" }, String(i.typical_spread_ticks)));
    tr.appendChild(el("td", { class: "num mono" }, String(i.commission_per_side)));
    tr.appendChild(el("td", {}, i.native_stops ? "native" : "synthetic only"));
    const td = el("td");
    td.appendChild(el("span", { class: "chip " + (i.spec_verified ? "pass" : "stop") }, i.spec_verified ? "verified" : "unverified"));
    tr.appendChild(td);
    sb.appendChild(tr);
  }
  st.appendChild(sb);
  $("a-specs").replaceChildren(st);

  $("a-mandate-note").textContent =
    `${a.mandate.path} · content hash ${a.mandate.hash}. ${a.mandate.change_requires}`;
  $("a-mandate").textContent = a.mandate.yaml;
}

// ---------------------------------------------------------------- design center

/* The Design Center defines the system; Strategy Lab evaluates it (spec section 9).
 * Today the canonical strategy document is the playbook spec plus the sleeve's typed
 * parameters, both read-only. The four views edit nothing yet: authoring, drafts and
 * diffs are Phase 3, and the view says so instead of simulating an editor. */

let DESIGN_SEL = null;

export async function initDesign() {
  if (!PLAYBOOKS) PLAYBOOKS = await getJSON("/api/playbooks");
  const tree = $("g-tree");
  if (!tree.childNodes.length) {
    for (const p of PLAYBOOKS.playbooks) {
      const li = el("li");
      const btn = el("button", { type: "button", "data-pb": p.name });
      btn.appendChild(el("span", {}, p.name));
      btn.appendChild(el("span", { class: "d-sub" }, `${p.sleeve} · autonomy: ${p.autonomy} · v1 (unversioned until Phase 3)`));
      btn.addEventListener("click", () => selectDesign(p.name));
      li.appendChild(btn);
      tree.appendChild(li);
    }
    for (const b of document.querySelectorAll(".vbtn")) {
      b.addEventListener("click", () => showGView(b.dataset.gview));
    }
  }
  if (!DESIGN_SEL) selectDesign(PLAYBOOKS.playbooks[0].name);
}

function selectDesign(name) {
  DESIGN_SEL = name;
  for (const b of document.querySelectorAll("#g-tree button")) {
    b.classList.toggle("is-on", b.dataset.pb === name);
  }
  const p = PLAYBOOKS.playbooks.find((x) => x.name === name);
  $("g-h").textContent = p.name;
  $("g-meta").textContent =
    `Canonical source: ${p.spec_path}${p.spec_exists ? "" : " (MISSING)"} · sleeve ${p.sleeve} · ` +
    "read-only. Saved drafts, versions and diffs arrive with the Phase 3 authoring layer; no " +
    "draft is eligible for execution by being saved.";

  renderMarkdown(p.spec_markdown, $("g-describe"));

  const cfg = $("g-configure");
  cfg.replaceChildren();
  const t = el("table");
  const thead = el("thead");
  const hr = el("tr");
  for (const h of ["Parameter", "Value", "Approved range"]) hr.appendChild(el("th", {}, h));
  thead.appendChild(hr);
  t.appendChild(thead);
  const tb = el("tbody");
  const rows = [
    ["Sleeve", p.sleeve],
    ["Context timeframe", p.context_tf],
    ["Setup timeframe", p.setup_tf],
    ["Trigger timeframe", p.trigger_tf],
    ["Instrument universe", p.universe.join(", ")],
    ["ATR stop multiple", String(p.atr_stop_multiple)],
    ["Max hold (minutes)", String(p.max_hold_minutes)],
    ["Autonomy stage", p.autonomy],
  ];
  for (const [k, v] of rows) {
    const tr = el("tr");
    tr.appendChild(el("td", {}, k));
    tr.appendChild(el("td", { class: "mono" }, v));
    tr.appendChild(el("td", {}, "Not defined — parameter envelopes are approved at deployment (Phase 3)"));
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  const wrap = el("div", { class: "table-wrap" });
  wrap.appendChild(t);
  cfg.appendChild(wrap);
  cfg.appendChild(el("p", { class: "cap" },
    "Values are read from the sleeve's typed definition. In-range tuning of a live deployment " +
    "and out-of-range rejection are runtime-policy features that require the approval registry."));

  const vis = $("g-visual");
  vis.replaceChildren();
  const ve = el("div", { class: "empty" });
  ve.appendChild(el("strong", {}, "Visual rule graph: not built."));
  ve.appendChild(el("div", {},
    "The spec requires typed nodes (instrument selector, timeframe, indicator, condition, " +
    "AND/OR grouping, entry intent, sizing, stop/trail, exit, schedule filter, risk constraint) " +
    "over the same canonical document the other views read. Until that exists this tab is " +
    "honest about its absence rather than showing a drawing that enforces nothing. The " +
    "conditions this strategy actually tests are visible per-bar on the Trading Desk."));
  vis.appendChild(ve);

  const code = $("g-code");
  code.className = "gview codeview";
  code.textContent =
    `# Code view (read-only pointer)\n` +
    `# The executable implementation of ${p.name} lives in:\n` +
    `#   src/tm/alpha/sleeves/  (typed sleeve definition: conditions, tiers, exits)\n` +
    `#   ${p.spec_path}  (mechanism specification, shown in Describe)\n` +
    `#\n` +
    `# Inline source display requires a read-only source endpoint; it is not faked here.\n` +
    `# Unsupported custom code would appear as a labelled custom-code node with its own\n` +
    `# tests and a code-only editing boundary (spec 9.3).`;
}

function showGView(name) {
  for (const b of document.querySelectorAll(".vbtn")) {
    const on = b.dataset.gview === name;
    b.classList.toggle("is-on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  }
  for (const v of ["describe", "configure", "visual", "code"]) {
    $("g-" + v).hidden = v !== name;
  }
}

// ---------------------------------------------------------------- readiness

export async function initReadiness() {
  const d = await getJSON("/api/readiness");
  $("rd-summary").textContent = d.summary +
    " Unknown, unconfigured, unverified, conflict and failed are different states; none of them means approved.";

  const mount = $("rd-items");
  mount.replaceChildren();
  for (const it of d.items) {
    const row = el("div", { class: "rd" });
    row.appendChild(el("span", { class: "rd-state " + it.state }, it.state));
    const body = el("div");
    body.appendChild(el("div", { class: "rd-label" }, it.label));
    body.appendChild(el("div", { class: "rd-value" }, it.value));
    row.appendChild(body);
    row.appendChild(el("div", { class: "rd-detail" }, it.detail));
    row.appendChild(el("div", { class: "rd-blocks" }, "Blocks: " + it.blocks));
    mount.appendChild(row);
  }

  const pre = $("rd-pre");
  pre.replaceChildren();
  const list = el("div", { class: "prelist" });
  for (const p of d.preconditions) {
    const row = el("div", { class: "pr" });
    row.appendChild(el("div", { class: "p-mark " + (p.satisfied ? "yes" : "no") }, p.satisfied ? "yes" : "no"));
    row.appendChild(el("div", { class: "p-label" }, p.label));
    row.appendChild(el("div", { class: "p-detail" }, p.detail));
    list.appendChild(row);
  }
  pre.appendChild(list);
}

// ---------------------------------------------------------------- live run

/* Renders the engine's run state. Polls while a run is in progress and stops once it finishes,
 * so a completed run does not keep hitting the endpoint forever. */
export async function initRun() {
  const panel = $("run-panel");
  let d;
  try {
    d = await getJSON("/api/run");
  } catch (e) {
    panel.hidden = true;
    return;
  }

  if (!d.present) {
    $("run-sub").textContent =
      "No run has been started against this ledger. The simulator walks bars forward, manages " +
      "what it opens, and writes the outcome labels back - which is what makes the calibration " +
      "panel below fill in at all.";
    $("run-body").replaceChildren(el("div", { class: "empty" }, d.hint || ""));
    $("run-recent").replaceChildren();
    return;
  }

  const b = d.broker || {};
  const live = !d.finished && !d.halted;
  $("run-sub").textContent =
    `${d.playbook} on ${(d.symbols || []).join(", ")} - ${d.source}. Pacing ${d.speed}. ` +
    `Every decision row is marked SIM.`;

  const body = $("run-body");
  body.replaceChildren();

  const status = el("div", { class: "runlive" + (d.halted ? " halted" : live ? "" : " done") });
  status.appendChild(el("span", { class: "dot" }));
  status.appendChild(el("span", {},
    d.halted ? `HALTED: ${d.halt_reason}` : live ? "running" : "finished"
  ));
  body.appendChild(status);

  const g = el("div", { class: "kv-grid" });
  g.style.marginTop = "0.8rem";
  const rows = [
    ["Bars processed", fmt.n(d.bars_processed), ""],
    ["Decisions", fmt.n(d.decisions), ""],
    ["Trades", `${fmt.n(d.trades)} of ${fmt.n(d.decisions)}`, ""],
    ["Abstention rate", d.decisions ? fmt.pct((d.decisions - d.trades) / d.decisions, 1) : "—", ""],
    ["Closed trades", fmt.n(b.closed_trades || 0), ""],
    ["Open positions", fmt.n(b.open_positions || 0), ""],
    ["Realised PnL", fmt.usd(b.realised_pnl || 0), (b.realised_pnl || 0) >= 0 ? "good" : "bad"],
    ["Costs paid", fmt.usd(b.total_costs || 0), ""],
    ["Cost share of activity", b.cost_pct_of_gross === undefined ? "—" : fmt.pct(b.cost_pct_of_gross, 1),
      (b.cost_pct_of_gross || 0) > 0.3 ? "bad" : ""],
    ["Expectancy", b.expectancy_r === undefined ? "—" : fmt.r(b.expectancy_r),
      (b.expectancy_r || 0) >= 0 ? "good" : "bad"],
    ["Win rate", b.win_rate === undefined ? "—" : fmt.pct(b.win_rate, 1), ""],
    ["Falsifiers fired", `${fmt.n(b.falsifiers_fired || 0)} of ${fmt.n(b.closed_trades || 0)}`, ""],
  ];
  for (const [k, v, cls] of rows) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v " + cls }, v));
    g.appendChild(i);
  }
  body.appendChild(g);

  if (b.exit_reasons && Object.keys(b.exit_reasons).length) {
    const mount = el("div");
    mount.style.marginTop = "1.2rem";
    body.appendChild(mount);
    barChartSimple(mount, Object.entries(b.exit_reasons)
      .sort((x, y) => y[1] - x[1])
      .map(([k, v]) => ({ label: k.replace(/_/g, " "), value: v })));
    body.appendChild(el("p", { class: "cap" },
      "How positions actually left. A stop or a gap through one is the left tail; a target is " +
      "the thesis completing."));
  }

  const recent = (d.recent || []).slice().reverse();
  const cols = [
    { label: "When", render: (r) => fmt.ts(r.ts) },
    { label: "Symbol", key: "symbol" },
    { label: "Action", render: (r) => {
      const s = el("span", { class: "tag" });
      s.appendChild(el("span", { class: "dot dot-" + (r.action || "no_trade") }));
      s.appendChild(el("span", {}, (r.action || "").replace(/_/g, " ")));
      return s;
    } },
    { label: "Prob", num: true, render: (r) => (r.probability === null ? "—" : fmt.pct(r.probability, 0)) },
    { label: "Stopped at", render: (r) => (r.stopped_at === null ? "reached the end" : `${r.stopped_at}. ${r.stage}`) },
    { label: "Why", wrap: true, key: "headline" },
  ];
  $("run-recent").replaceChildren(window.TM.table(cols, recent, { empty: "Nothing decided yet." }));

  if (live) setTimeout(initRun, 2000);
}

/* A minimal horizontal bar chart for the exit-reason mix. Same mark specs as the Measure view:
 * one series in slot 1, 4px rounded data-end, value outside the bar so it never clips. */
function barChartSimple(mount, items) {
  mount.replaceChildren();
  const SVG = "http://www.w3.org/2000/svg";
  const W = 560, rowH = 24, labelW = 150;
  const H = Math.max(40, items.length * rowH + 10);
  const pw = W - labelW - 50;
  const max = Math.max(1, ...items.map((d) => d.value));
  const svgEl = document.createElementNS(SVG, "svg");
  svgEl.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svgEl.setAttribute("role", "img");
  items.forEach((d, i) => {
    const cy = 8 + i * rowH + rowH / 2;
    const w = Math.max(1, (d.value / max) * pw);
    const r = Math.min(4, w / 2);
    const lab = document.createElementNS(SVG, "text");
    lab.setAttribute("x", labelW - 10); lab.setAttribute("y", cy + 4);
    lab.setAttribute("text-anchor", "end"); lab.setAttribute("font-size", "11.5");
    lab.setAttribute("fill", css("--text-secondary")); lab.textContent = d.label;
    svgEl.appendChild(lab);
    const bar = document.createElementNS(SVG, "path");
    bar.setAttribute("d",
      `M${labelW},${cy - 8} H${labelW + w - r} a${r},${r} 0 0 1 ${r},${r} V${cy + 8 - r} a${r},${r} 0 0 1 ${-r},${r} H${labelW} Z`);
    bar.setAttribute("fill", css("--series-1"));
    svgEl.appendChild(bar);
    const val = document.createElementNS(SVG, "text");
    val.setAttribute("x", labelW + w + 8); val.setAttribute("y", cy + 4);
    val.setAttribute("font-size", "11.5"); val.setAttribute("fill", css("--text-primary"));
    val.setAttribute("font-variant-numeric", "tabular-nums");
    val.textContent = String(d.value);
    svgEl.appendChild(val);
  });
  mount.appendChild(svgEl);
}

window.TM.views = { initDesk, initLab, initAdmin, initRun, initDesign, initReadiness };
