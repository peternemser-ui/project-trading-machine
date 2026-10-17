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
 *
 * Drafts are canonical, versioned documents (candidates/<id>/) that run through the exact
 * same pipeline, checkers and simulator as the built-in playbooks. Everything here edits a
 * DRAFT only: nothing in this view can make a strategy executable for production, and every
 * applied parameter change — human or AI-proposed — is logged as a trial (H12). */

let GD = null;          // /api/design payload
let GSEL = null;        // { kind: "draft" | "builtin", id }
let GWIRED = false;
let AI_PROPOSAL = null;

async function postJSON(url, body) {
  const r = await fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}

export async function initDesign() {
  GD = await getJSON("/api/design");
  if (!PLAYBOOKS) PLAYBOOKS = await getJSON("/api/playbooks");
  wireDesign();
  renderTrees();
  $("ai-status").textContent = GD.ai.available
    ? `Model ${GD.ai.model}. ${GD.ai.credentials_hint || ""}`
    : GD.ai.reason;
  if (GSEL && findDoc(GSEL)) selectG(GSEL.kind, GSEL.id);
  else if (GD.drafts.length) selectG("draft", GD.drafts[0].id);
  else selectG("builtin", PLAYBOOKS.playbooks.find((p) => !p.draft).name);
}

function findDoc(sel) {
  return sel.kind === "draft"
    ? GD.drafts.find((d) => d.id === sel.id)
    : PLAYBOOKS.playbooks.find((p) => p.name === sel.id && !p.draft);
}

function wireDesign() {
  if (GWIRED) return;
  GWIRED = true;
  for (const b of document.querySelectorAll(".vbtn")) {
    b.addEventListener("click", () => showGView(b.dataset.gview));
  }
  $("g-new").addEventListener("click", openNewStrat);
  $("ns-cancel").addEventListener("click", closeNewStrat);
  $("newstrat-backdrop").addEventListener("click", closeNewStrat);
  $("ns-create").addEventListener("click", createStrat);
  $("g-save").addEventListener("click", saveDraft);
  $("g-test").addEventListener("click", runScanTest);
  $("g-sim").addEventListener("click", runSimTest);
  $("g-desk").addEventListener("click", openInDesk);
  $("g-export").addEventListener("click", exportDraft);
  $("g-archive").addEventListener("click", archiveDraft);
  $("g-delete").addEventListener("click", deleteDraft);
  $("g-import").addEventListener("click", () => $("g-import-file").click());
  $("g-import-file").addEventListener("change", importStrategyFile);
  $("ai-send").addEventListener("click", askClaude);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeNewStrat();
  });
}

// ----- tree

function renderTrees() {
  const drafts = $("g-tree-drafts");
  drafts.replaceChildren();
  if (!GD.drafts.length) {
    const li = el("li");
    li.appendChild(el("span", { class: "d-sub" }, "None yet. “New strategy” creates one."));
    drafts.appendChild(li);
  }
  for (const d of GD.drafts) {
    const li = el("li");
    const btn = el("button", { type: "button", "data-kind": "draft", "data-id": d.id });
    btn.appendChild(el("span", {}, d.title));
    btn.appendChild(el("span", { class: "d-sub" },
      `${d.engine} · ${d.context_tf} permits, ${d.trigger_tf} enters · rev ${d.rev} · ${d.universe.length} instruments`));
    btn.addEventListener("click", () => selectG("draft", d.id));
    li.appendChild(btn);
    drafts.appendChild(li);
  }
  const tree = $("g-tree");
  tree.replaceChildren();
  for (const p of PLAYBOOKS.playbooks.filter((x) => !x.draft)) {
    const li = el("li");
    const btn = el("button", { type: "button", "data-kind": "builtin", "data-id": p.name });
    btn.appendChild(el("span", {}, p.name));
    btn.appendChild(el("span", { class: "d-sub" },
      `${p.sleeve} · ${p.context_tf} permits, ${p.trigger_tf} enters · read-only`));
    btn.addEventListener("click", () => selectG("builtin", p.name));
    li.appendChild(btn);
    tree.appendChild(li);
  }
  markTree();
}

function markTree() {
  for (const b of document.querySelectorAll("#g-tree button, #g-tree-drafts button")) {
    b.classList.toggle("is-on",
      Boolean(GSEL) && b.dataset.kind === GSEL.kind && b.dataset.id === GSEL.id);
  }
}

// ----- selection and views

function selectG(kind, id) {
  GSEL = { kind, id };
  AI_PROPOSAL = null;
  $("ai-out").replaceChildren();
  $("g-errors").hidden = true;
  $("g-results").hidden = true;
  markTree();

  const isDraft = kind === "draft";
  const doc = findDoc(GSEL);
  if (!doc) return;

  $("g-h").textContent = isDraft ? doc.title : doc.name;
  const tfs = `timeframes: ${doc.context_tf} context permits → ${doc.setup_tf} setup forms → ` +
    `${doc.trigger_tf} trigger enters (completed bars only; change on Configure)`;
  $("g-meta").textContent = isDraft
    ? `candidates/${doc.id}/ · ${doc.engine} engine · rev ${doc.rev} · ${tfs} · ` +
      "a draft is runnable through the Desk, the scan and the simulator, and nothing more."
    : `${doc.spec_path} · ${doc.sleeve} · ${tfs} · read-only built-in. Create a new strategy ` +
      "with this engine to get an editable copy of its defaults.";

  // Describe
  const ro = $("g-describe-ro");
  const ed = $("g-spec-edit");
  if (isDraft) {
    ro.hidden = true;
    ed.hidden = false;
    ed.value = doc.spec_markdown || "";
  } else {
    ed.hidden = true;
    ro.hidden = false;
    renderMarkdown(doc.spec_markdown, ro);
  }

  renderConfigure(doc, isDraft);
  renderCode(doc, isDraft);
  $("g-visual").replaceChildren(el("p", { class: "cap" },
    "Open this tab to derive the rule table from a live pipeline run."));
  $("g-visual").dataset.loaded = "";
  const gc = $("g-chart");
  gc.replaceChildren(el("p", { class: "cap" },
    "Open this tab to chart the strategy's own indicators and signal markers."));
  gc.dataset.loaded = "";
  delete gc.dataset.symbol;
  delete gc.dataset.regime;
  stopSweepPoll();
  const go = $("g-optimize");
  go.replaceChildren(el("p", { class: "cap" },
    "Open this tab to search threshold combinations with real computation — every variant logged as a trial (H12)."));
  go.dataset.loaded = "";

  // Actions only make sense on drafts; they stay visible and say why otherwise.
  for (const [bid, why] of [
    ["g-save", "Built-ins are read-only"], ["g-test", ""], ["g-sim", ""],
    ["g-archive", "Built-ins cannot be archived"],
    ["g-export", "Built-ins live in the codebase, not in files"],
    ["g-delete", "Built-ins cannot be deleted"],
  ]) {
    const b = $(bid);
    if (bid === "g-test" || bid === "g-sim") {
      b.disabled = false; // scans and sims work for built-ins too
    } else {
      b.disabled = !isDraft;
      b.title = isDraft ? "" : why + " — select or create a draft.";
    }
  }
  const aiReady = GD.ai && GD.ai.available;
  $("ai-request").disabled = !isDraft;
  $("ai-send").disabled = !isDraft || !aiReady;
  if (!aiReady) $("ai-send").title = GD.ai.reason || "Collaborator unavailable.";
  $("ai-request").placeholder = isDraft
    ? "e.g. Make this stricter about volatility so it only fades quiet markets. Or: review my mechanism section and poke holes in it."
    : "Select or create a draft — built-in playbooks are read-only.";
}

function showGView(name) {
  for (const b of document.querySelectorAll(".vbtn")) {
    const on = b.dataset.gview === name;
    b.classList.toggle("is-on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  }
  for (const v of ["describe", "configure", "chart", "optimize", "visual", "code"]) {
    $("g-" + v).hidden = v !== name;
  }
  if (name === "visual" && !$("g-visual").dataset.loaded) renderVisual();
  if (name === "chart" && !$("g-chart").dataset.loaded) renderChart();
  if (name === "optimize" && !$("g-optimize").dataset.loaded) renderOptimize();
}

function engineOf(doc) {
  return GD.engines.find((e) => e.key === (doc.engine ||
    (doc.sleeve && doc.sleeve.startsWith("S1") ? "trend_follow" : "range_fade")));
}

function renderConfigure(doc, isDraft) {
  const cfg = $("g-configure");
  cfg.replaceChildren();
  const eng = engineOf(doc);

  if (!isDraft) {
    const t = el("table");
    const hr = el("tr");
    for (const h of ["Parameter", "Value"]) hr.appendChild(el("th", {}, h));
    t.appendChild(el("thead")).appendChild(hr);
    const tb = el("tbody");
    const rows = [
      ["Sleeve", doc.sleeve], ["Context timeframe", doc.context_tf],
      ["Setup timeframe", doc.setup_tf], ["Trigger timeframe", doc.trigger_tf],
      ["Universe", doc.universe.join(", ")],
      ["ATR stop multiple", String(doc.atr_stop_multiple)],
      ["Max hold (minutes)", String(doc.max_hold_minutes)],
    ];
    for (const p of (eng ? eng.params : [])) rows.push([p.key, String(p.default)]);
    for (const [k, v] of rows) {
      const tr = el("tr");
      tr.appendChild(el("td", {}, k));
      tr.appendChild(el("td", { class: "mono" }, v));
      tb.appendChild(tr);
    }
    t.appendChild(tb);
    const wrap = el("div", { class: "table-wrap" });
    wrap.appendChild(t);
    cfg.appendChild(wrap);
    return;
  }

  const form = el("div", { class: "pform" });

  const fTitle = el("label", { class: "pf-row" });
  fTitle.appendChild(el("span", { class: "pf-k" }, "Title"));
  const inTitle = el("input", { id: "pf-title", type: "text", maxlength: 60, value: doc.title });
  fTitle.appendChild(inTitle);
  form.appendChild(fTitle);

  // universe checkboxes, grouped visually by cluster order from the registry
  const uniBox = el("div", { class: "pf-row" });
  uniBox.appendChild(el("span", { class: "pf-k" }, "Universe"));
  const grid = el("div", { class: "uni-grid", id: "pf-universe" });
  for (const inst of GD.instruments) {
    const lab = el("label", { class: "uni-item" });
    const cb = el("input", { type: "checkbox", value: inst.symbol });
    cb.checked = doc.universe.includes(inst.symbol);
    lab.appendChild(cb);
    lab.appendChild(el("span", {}, inst.symbol));
    lab.appendChild(el("span", { class: "uni-cluster" },
      inst.cluster + (inst.spec_verified ? "" : " · unverified")));
    grid.appendChild(lab);
  }
  uniBox.appendChild(grid);
  form.appendChild(uniBox);

  const tfRow = el("div", { class: "pf-row" });
  tfRow.appendChild(el("span", { class: "pf-k" }, "Timeframes"));
  const tfWrap = el("div", { class: "tf-wrap" });
  for (const [key, label] of [["context_tf", "context"], ["setup_tf", "setup"], ["trigger_tf", "trigger"]]) {
    const l = el("label", {}, label + " ");
    const sel = el("select", { id: "pf-" + key });
    for (const tf of GD.allowed_tfs) sel.appendChild(el("option", { value: tf }, tf));
    sel.value = doc[key];
    l.appendChild(sel);
    tfWrap.appendChild(l);
  }
  tfRow.appendChild(tfWrap);
  form.appendChild(tfRow);

  for (const [key, label, step] of [
    ["atr_stop_multiple", "ATR stop multiple", "0.1"],
    ["max_hold_minutes", "Max hold (minutes)", "5"],
  ]) {
    const row = el("label", { class: "pf-row" });
    row.appendChild(el("span", { class: "pf-k" }, label));
    row.appendChild(el("input", { id: "pf-" + key, type: "number", step, value: doc[key] }));
    form.appendChild(row);
  }

  form.appendChild(el("h3", {}, "Engine thresholds"));
  form.appendChild(el("p", { class: "cap" },
    "Every change you save is a new trial (H12) and raises the statistical bar this strategy " +
    "must later clear. Tune with a reason, not a sweep."));
  const pt = el("table", { class: "ptable" });
  const phr = el("tr");
  for (const h of ["Threshold", "Value", "Default", "What it means"]) phr.appendChild(el("th", {}, h));
  pt.appendChild(el("thead")).appendChild(phr);
  const ptb = el("tbody");
  for (const p of eng.params) {
    const tr = el("tr");
    tr.appendChild(el("td", { class: "mono" }, p.key));
    const td = el("td");
    td.appendChild(el("input", {
      type: "number", step: "any", "data-param": p.key,
      value: doc.params[p.key] !== undefined ? doc.params[p.key] : p.default,
    }));
    tr.appendChild(td);
    tr.appendChild(el("td", { class: "num mono" }, String(p.default)));
    tr.appendChild(el("td", { class: "wrap cond-why" }, p.note));
    ptb.appendChild(tr);
  }
  pt.appendChild(ptb);
  const wrap = el("div", { class: "table-wrap" });
  wrap.appendChild(pt);
  form.appendChild(wrap);
  cfg.appendChild(form);
}

function renderCode(doc, isDraft) {
  const code = $("g-code");
  if (isDraft) {
    const clean = { ...doc };
    delete clean.spec_markdown;
    code.textContent =
      `// canonical strategy document — candidates/${doc.id}/strategy.json\n` +
      JSON.stringify(clean, null, 2) +
      `\n\n// Executable engine: src/tm/alpha/sleeves/${doc.engine}.py` +
      `\n// The document above parameterizes that engine; condition logic itself is typed,` +
      `\n// tested code, which is why a draft is always runnable and always explainable.`;
  } else {
    code.textContent =
      `# ${doc.name} — read-only built-in\n` +
      `#   engine: src/tm/alpha/sleeves/\n` +
      `#   mechanism: ${doc.spec_path}`;
  }
}

/* Visual rules: not a mock graph — the actual condition table the engine evaluates, derived
 * from one live pipeline run with the current thresholds, grouped by tier. */
async function renderVisual() {
  const vis = $("g-visual");
  vis.replaceChildren(el("p", { class: "cap" }, "Running the pipeline to derive the rules…"));
  const doc = findDoc(GSEL);
  const name = GSEL.kind === "draft" ? doc.id : doc.name;
  const symbol = doc.universe[0];
  let d;
  try {
    d = await getJSON(`/api/tradedesk?playbook=${encodeURIComponent(name)}&symbol=${encodeURIComponent(symbol)}&bar=-1&simulate=true`);
  } catch (e) {
    vis.replaceChildren(el("div", { class: "empty" }, "Could not derive rules: " + e.message));
    return;
  }
  vis.replaceChildren();
  vis.dataset.loaded = "1";
  vis.appendChild(el("p", { class: "cap" },
    `Derived from a live evaluation on ${symbol} (${d.data_source}). These are the real ` +
    "conditions with your current thresholds — change them in Configure, not here. " +
    "Global safety policies (gates, sizing, checkers) apply after this logic and are not removable."));

  // Device rack: one compact device per feature the engine read in this evaluation, with the
  // timeframe it was read on, the value it saw, and whether its test passed. Values come from
  // the pipeline run above — a device never computes its own number (H8).
  const tfOf = { context: doc.context_tf || (d.timeframes || {}).context,
                 setup: doc.setup_tf || (d.timeframes || {}).setup,
                 trigger: doc.trigger_tf || (d.timeframes || {}).trigger };
  const seen = new Map();
  for (const c of d.conditions) {
    const key = `${c.tier}:${c.feature}`;
    if (!seen.has(key)) seen.set(key, { feature: c.feature, tier: c.tier, observed: c.observed, tests: [] });
    seen.get(key).tests.push(c);
  }
  if (seen.size) {
    const rack = el("div", { class: "device-rack", role: "list", "aria-label": "Indicator devices" });
    for (const dev of seen.values()) {
      const card = el("div", { class: "device", role: "listitem" });
      const head = el("div", { class: "dev-head" });
      head.appendChild(el("span", { class: "dev-k mono" }, dev.feature));
      head.appendChild(el("span", { class: "dev-tf" }, tfOf[dev.tier] || dev.tier));
      card.appendChild(head);
      card.appendChild(el("div", { class: "dev-v mono" }, String(dev.observed)));
      const ok = dev.tests.every((t) => t.passed);
      card.appendChild(chip(ok ? "pass" : "stop"));
      rack.appendChild(card);
    }
    vis.appendChild(rack);
  }

  const tiers = { context: [], setup: [], trigger: [] };
  for (const c of d.conditions) (tiers[c.tier] || tiers.setup).push(c);
  const labels = {
    context: "CONTEXT — can only permit, never command",
    setup: "SETUP — forms the signal",
    trigger: "TRIGGER — times the entry",
  };
  for (const [tier, conds] of Object.entries(tiers)) {
    if (!conds.length) continue;
    const box = el("div", { class: "rulebox" });
    box.appendChild(el("div", { class: "rule-tier" }, labels[tier]));
    for (const c of conds) {
      const row = el("div", { class: "rule" });
      row.appendChild(el("span", { class: "rule-name" }, c.name));
      row.appendChild(el("span", { class: "mono rule-expr" }, `${c.feature} ${c.op} ${c.threshold}`));
      if (c.rationale) row.appendChild(el("span", { class: "rule-why" }, c.rationale));
      box.appendChild(row);
    }
    vis.appendChild(box);
  }
  const ex = el("div", { class: "rulebox" });
  ex.appendChild(el("div", { class: "rule-tier" }, "EXIT — all four parts required (H2)"));
  for (const [n, v] of [
    ["Hard stop", `${doc.atr_stop_multiple} × ATR`],
    ["Target / trail", "engine-defined (see ticket on the Trading Desk)"],
    ["Time stop", `${doc.max_hold_minutes} minutes`],
    ["Falsifier", "pre-registered observable, adjudicated at its horizon"],
  ]) {
    const row = el("div", { class: "rule" });
    row.appendChild(el("span", { class: "rule-name" }, n));
    row.appendChild(el("span", { class: "mono rule-expr" }, v));
    ex.appendChild(row);
  }
  vis.appendChild(ex);
}

/* Chart preview: candles, the strategy's OWN indicator series, and pre-gate signal markers,
 * all computed server-side from the same deterministic feature frames the pipeline reads.
 * Explicitly synthetic; a marker means "the conditions passed here", never "a trade happened".
 * Studio package V01/V03/V04 at the P1 (synthetic fixtures) level. */

let GCHART = null; // last preview payload, kept so a theme flip can redraw with fresh colors

async function renderChart() {
  const mount = $("g-chart");
  const doc = findDoc(GSEL);
  if (!doc) return;
  const name = GSEL.kind === "draft" ? doc.id : doc.name;
  const symbol = mount.dataset.symbol && doc.universe.includes(mount.dataset.symbol)
    ? mount.dataset.symbol : doc.universe[0];
  const regime = mount.dataset.regime || "";
  mount.replaceChildren(el("p", { class: "cap" }, "Computing the synthetic preview…"));
  let d;
  try {
    d = await postJSON("/api/design/preview", { id: name, symbol, regime });
  } catch (e) {
    mount.replaceChildren(el("div", { class: "empty" }, "Preview failed: " + e.message));
    return;
  }
  mount.dataset.loaded = "1";
  GCHART = d;
  drawPreview(mount, d, doc);
}

function redrawDesignCharts() {
  const mount = $("g-chart");
  if (mount && GCHART && mount.dataset.loaded && GSEL) {
    const doc = findDoc(GSEL);
    if (doc) drawPreview(mount, GCHART, doc);
  }
}

function drawPreview(mount, d, doc) {
  mount.replaceChildren();

  // Controls: viewing preferences only — they re-run the synthetic preview, nothing else.
  const ctl = el("div", { class: "chart-controls" });
  const symSel = el("select", { "aria-label": "Preview instrument" });
  for (const s of doc.universe) {
    const o = el("option", { value: s }, s);
    if (s === d.symbol) o.selected = true;
    symSel.appendChild(o);
  }
  const regSel = el("select", { "aria-label": "Synthetic regime" });
  for (const r of ["trending", "mean_reverting", "regime_switching", "noise"]) {
    const o = el("option", { value: r }, r.replace("_", " "));
    if (r === d.regime) o.selected = true;
    regSel.appendChild(o);
  }
  symSel.addEventListener("change", () => { mount.dataset.symbol = symSel.value; renderChart(); });
  regSel.addEventListener("change", () => { mount.dataset.regime = regSel.value; renderChart(); });
  ctl.appendChild(symSel);
  if (d.synthetic) ctl.appendChild(regSel); // the regime only shapes generated data
  ctl.appendChild(el("span", { class: d.synthetic ? "chip warn" : "chip pass" },
    d.synthetic ? "SYNTHETIC" : "REAL DATA"));
  ctl.appendChild(el("span", { class: "cap" },
    `${d.timeframes.setup} bars · context ${d.timeframes.context} from completed bars only` +
    (d.synthetic ? ` · seed ${d.seed}` : "")));
  mount.appendChild(ctl);

  const bars = d.bars;
  const n = bars.length;
  if (!n) {
    mount.appendChild(el("div", { class: "empty" }, "No bars to draw."));
    return;
  }

  const SVG = "http://www.w3.org/2000/svg";
  const W = 880, PRICE_H = 280, PANE_H = 96, AXIS = 54, GAP = 26, BOT = 22;
  const H = PRICE_H + GAP + PANE_H + BOT;
  const pw = W - AXIS - 8;
  const x = (i) => AXIS + (i + 0.5) * (pw / n);

  // Price scale covers highs/lows plus every visible overlay value.
  let lo = Infinity, hi = -Infinity;
  for (const b of bars) { if (b.l !== null) lo = Math.min(lo, b.l); if (b.h !== null) hi = Math.max(hi, b.h); }
  for (const ov of d.overlays) for (const v of ov.values) if (v !== null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  const pad = (hi - lo) * 0.05 || 1;
  lo -= pad; hi += pad;
  const y = (v) => PRICE_H - ((v - lo) / (hi - lo)) * (PRICE_H - 8) - 4;

  const svgEl = document.createElementNS(SVG, "svg");
  svgEl.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svgEl.setAttribute("role", "img");
  svgEl.setAttribute("aria-label",
    `${d.synthetic ? "Synthetic " + d.regime : "Real-data"} preview of ${d.playbook} on ${d.symbol}: ` +
    `${n} ${d.timeframes.setup} candles, ${d.markers.length} pre-gate signal markers. ` +
    `Marker details are in the table below the chart.`);

  const txt = (xx, yy, s, anchor, color) => {
    const t = document.createElementNS(SVG, "text");
    t.setAttribute("x", xx); t.setAttribute("y", yy);
    t.setAttribute("font-size", "11"); t.setAttribute("fill", color || css("--text-muted"));
    if (anchor) t.setAttribute("text-anchor", anchor);
    t.setAttribute("font-variant-numeric", "tabular-nums");
    t.textContent = s;
    return t;
  };
  const line = (x1, y1, x2, y2, stroke, wpx, dash) => {
    const l = document.createElementNS(SVG, "line");
    l.setAttribute("x1", x1); l.setAttribute("y1", y1);
    l.setAttribute("x2", x2); l.setAttribute("y2", y2);
    l.setAttribute("stroke", stroke); l.setAttribute("stroke-width", wpx || 1);
    if (dash) l.setAttribute("stroke-dasharray", dash);
    return l;
  };

  // Gridlines + y labels (price).
  for (let g = 0; g <= 4; g++) {
    const v = lo + ((hi - lo) * g) / 4;
    svgEl.appendChild(line(AXIS, y(v), W - 4, y(v), css("--hairline"), 1));
    svgEl.appendChild(txt(AXIS - 6, y(v) + 4, v.toPrecision(6), "end"));
  }
  // x labels: a handful of timestamps along the bottom.
  for (let g = 0; g < 4; g++) {
    const i = Math.floor((n - 1) * (g / 3));
    svgEl.appendChild(txt(x(i), H - 6, bars[i].ts.slice(5, 16).replace("T", " "), g === 0 ? "start" : g === 3 ? "end" : "middle"));
  }

  // Candles. Up and down differ by color AND by body fill (down bodies are solid, up bodies
  // keep a visible outline), so direction survives a monochrome rendering.
  const bw = Math.max(1.5, (pw / n) * 0.62);
  const up = css("--positive"), down = css("--negative");
  bars.forEach((b, i) => {
    if (b.o === null || b.c === null) return;
    const rising = b.c >= b.o;
    const col = rising ? up : down;
    svgEl.appendChild(line(x(i), y(b.h), x(i), y(b.l), col, 1));
    const r = document.createElementNS(SVG, "rect");
    const top = y(Math.max(b.o, b.c)), bot = y(Math.min(b.o, b.c));
    r.setAttribute("x", x(i) - bw / 2); r.setAttribute("y", top);
    r.setAttribute("width", bw); r.setAttribute("height", Math.max(1, bot - top));
    r.setAttribute("fill", rising ? css("--surface-panel") : col);
    r.setAttribute("stroke", col); r.setAttribute("stroke-width", "1");
    svgEl.appendChild(r);
  });

  // Overlays: the strategy's own series. Slot colors in fixed order; channel-style series
  // (prior-window Donchian levels) draw as muted steps so the breakout level reads as a level.
  const slotColors = [css("--series-1"), css("--axis"), css("--axis")];
  d.overlays.forEach((ov, oi) => {
    const isChannel = ov.id.startsWith("donchian_");
    const p = document.createElementNS(SVG, "path");
    let dstr = "", pen = false;
    ov.values.forEach((v, i) => {
      if (v === null) { pen = false; return; } // a gap stays a gap — never joined as observed
      dstr += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    p.setAttribute("d", dstr);
    p.setAttribute("fill", "none");
    p.setAttribute("stroke", isChannel ? css("--axis") : slotColors[Math.min(oi, 2)]);
    p.setAttribute("stroke-width", isChannel ? 1.25 : 2);
    if (isChannel) p.setAttribute("stroke-dasharray", "5,3");
    svgEl.appendChild(p);
  });

  // Signal markers: shape + position + color encode side (triangle below lows for long,
  // above highs for short), each with a native tooltip and a surface ring.
  for (const m of d.markers) {
    const b = bars[m.i];
    if (!b) continue;
    const isLong = m.side === "long";
    const my = isLong ? y(b.l) + 14 : y(b.h) - 14;
    const t = document.createElementNS(SVG, "path");
    const s = 7;
    t.setAttribute("d", isLong
      ? `M${x(m.i)},${my - s} L${x(m.i) - s},${my + s} L${x(m.i) + s},${my + s} Z`
      : `M${x(m.i)},${my + s} L${x(m.i) - s},${my - s} L${x(m.i) + s},${my - s} Z`);
    t.setAttribute("fill", isLong ? up : down);
    t.setAttribute("stroke", css("--surface-panel"));
    t.setAttribute("stroke-width", "2");
    const title = document.createElementNS(SVG, "title");
    title.textContent = `${m.side} signal (pre-gate) ${m.ts} · entry ${m.entry} · stop ${m.stop}`;
    t.appendChild(title);
    svgEl.appendChild(t);
  }

  // Indicator pane, sharing the x axis.
  const py0 = PRICE_H + GAP;
  let plo = Infinity, phi = -Infinity;
  for (const se of d.pane.series) for (const v of se.values) if (v !== null) { plo = Math.min(plo, v); phi = Math.max(phi, v); }
  if (plo !== Infinity) {
    const ppad = (phi - plo) * 0.08 || 1;
    plo -= ppad; phi += ppad;
    const py = (v) => py0 + PANE_H - ((v - plo) / (phi - plo)) * (PANE_H - 6) - 3;
    svgEl.appendChild(txt(AXIS, py0 - 6, d.pane.label, "start", css("--text-secondary")));
    svgEl.appendChild(line(AXIS, py0, W - 4, py0, css("--hairline"), 1));
    svgEl.appendChild(line(AXIS, py0 + PANE_H, W - 4, py0 + PANE_H, css("--hairline"), 1));
    if (plo < 0 && phi > 0) svgEl.appendChild(line(AXIS, py(0), W - 4, py(0), css("--axis"), 1, "2,3"));
    svgEl.appendChild(txt(AXIS - 6, py(phi) + 8, phi.toPrecision(3), "end"));
    svgEl.appendChild(txt(AXIS - 6, py(plo), plo.toPrecision(3), "end"));
    const paneColors = [css("--series-1"), css("--warning"), css("--text-muted")];
    d.pane.series.forEach((se, si) => {
      const p = document.createElementNS(SVG, "path");
      let dstr = "", pen = false;
      se.values.forEach((v, i) => {
        if (v === null) { pen = false; return; }
        dstr += `${pen ? "L" : "M"}${x(i).toFixed(1)},${py(v).toFixed(1)}`;
        pen = true;
      });
      p.setAttribute("d", dstr);
      p.setAttribute("fill", "none");
      p.setAttribute("stroke", paneColors[Math.min(si, 2)]);
      p.setAttribute("stroke-width", si === 0 ? 2 : 1.5);
      svgEl.appendChild(p);
    });
  }

  const wrap = el("div", { class: "gchart" });
  wrap.appendChild(svgEl);
  mount.appendChild(wrap);

  // Legend + provenance, in text — color is never the only channel.
  const leg = el("p", { class: "cap" });
  const parts = [];
  for (const ov of d.overlays) parts.push(ov.id);
  for (const se of d.pane.series) parts.push(se.id);
  leg.textContent =
    `Overlays: ${parts.join(", ") || "none"} — the series this engine actually reads, from the same ` +
    `feature frames the pipeline evaluates. ▲ below a bar = long signal, ▼ above = short, both pre-gate. ${d.note}`;
  mount.appendChild(leg);

  // Accessible/table alternative for the markers.
  const det = el("details");
  det.appendChild(el("summary", {}, `${d.markers.length} pre-gate signal markers (table)`));
  if (d.markers.length) {
    const cols = [
      { label: "Bar close (UTC)", key: "ts" },
      { label: "Side", key: "side" },
      { label: "Entry", render: (m) => String(m.entry) },
      { label: "Stop", render: (m) => String(m.stop) },
    ];
    det.appendChild(window.TM.table(cols, d.markers, { empty: "No signals in this window." }));
  } else {
    det.appendChild(el("p", { class: "cap" },
      "No signals fired in this window. A high no-trade rate is expected and is not a malfunction."));
  }
  mount.appendChild(det);
}

/* Optimize (Step 5): a parameter sweep through the real engine on stored data, run as a
 * backend job. The search cost is priced in — every variant is a logged trial (H12) — and the
 * leaderboard always shows in-sample AND out-of-sample, because an in-sample winner that
 * decays out of sample is the search finding noise, which is the normal outcome. */

let GSWEEP_TIMER = null;

function stopSweepPoll() {
  if (GSWEEP_TIMER) { clearInterval(GSWEEP_TIMER); GSWEEP_TIMER = null; }
}

async function renderOptimize() {
  const mount = $("g-optimize");
  const doc = findDoc(GSEL);
  if (!doc) return;
  mount.dataset.loaded = "1";
  mount.replaceChildren();
  if (GSEL.kind !== "draft") {
    mount.appendChild(el("div", { class: "empty" },
      "Built-ins are read-only. Create a draft with this engine (Step 1) to optimize it."));
    return;
  }
  const eng = engineOf(doc);

  mount.appendChild(el("p", { class: "cap" },
    "Search a grid of threshold combinations through the real engine on the stored data. " +
    "Honesty is built in: every variant is logged as a trial (H12) and raises this strategy's " +
    "promotion bar; ranking is in-sample and the out-of-sample columns are the verdict."));

  // 5a — instrument
  const rowA = el("div", { class: "opt-row" });
  rowA.appendChild(el("span", { class: "step-label" }, "5a · Instrument"));
  const symSel = el("select", { id: "opt-symbol", "aria-label": "Instrument to sweep on" });
  for (const s of doc.universe) symSel.appendChild(el("option", { value: s }, s));
  rowA.appendChild(symSel);
  mount.appendChild(rowA);

  // 5b — thresholds to sweep (1-4), with editable value lists suggested by the server
  mount.appendChild(el("p", { class: "step-label" },
    "5b · Pick one to four thresholds to search (values are editable, comma-separated)"));
  const pbox = el("div", { class: "opt-params" });
  for (const p of eng.params) {
    const lab = el("label", { class: "opt-param" });
    const cb = el("input", { type: "checkbox", value: p.key, "data-optparam": p.key });
    lab.appendChild(cb);
    const body = el("div");
    body.appendChild(el("strong", { class: "mono" }, p.key));
    body.appendChild(el("span", { class: "d-sub" }, ` default ${p.default}${p.note ? " — " + p.note : ""}`));
    const vals = el("input", {
      type: "text", class: "opt-values mono", "data-optvalues": p.key,
      "aria-label": `Values for ${p.key}`, placeholder: "pick to fill suggested values",
    });
    vals.disabled = true;
    body.appendChild(vals);
    lab.appendChild(body);
    pbox.appendChild(lab);
    cb.addEventListener("change", () => refreshGrid(doc));
    vals.addEventListener("input", () => updateVariantCount());
  }
  mount.appendChild(pbox);

  // 5c — launch
  const rowC = el("div", { class: "opt-row" });
  rowC.appendChild(el("span", { class: "step-label" }, "5c · Run the search"));
  const start = el("button", { type: "button", class: "btn", id: "opt-start" }, "Start sweep");
  start.disabled = true;
  start.addEventListener("click", () => startSweep(doc));
  rowC.appendChild(start);
  rowC.appendChild(el("span", { class: "cap", id: "opt-count" }, "No thresholds picked."));
  mount.appendChild(rowC);

  mount.appendChild(el("div", { id: "opt-progress", class: "opt-progress", hidden: "" }));
  mount.appendChild(el("div", { id: "opt-results" }));

  // A finished or running sweep from earlier survives tab switches; show it.
  pollSweep(doc, { once: true });
}

function sweepGrid() {
  const grid = {};
  for (const cb of document.querySelectorAll("input[data-optparam]:checked")) {
    const txt = (document.querySelector(`input[data-optvalues="${cb.value}"]`) || {}).value || "";
    const vals = txt.split(",").map((s) => Number(s.trim())).filter((v) => Number.isFinite(v));
    if (vals.length) grid[cb.value] = vals;
  }
  return grid;
}

function updateVariantCount() {
  const grid = sweepGrid();
  const ks = Object.keys(grid);
  let n = ks.length ? 1 : 0;
  for (const k of ks) n *= grid[k].length;
  const ok = ks.length >= 1 && ks.length <= 4 && n >= 2 && n <= 400;
  $("opt-start").disabled = !ok;
  $("opt-count").textContent = !ks.length
    ? "No thresholds picked."
    : `${n} variants = ${ks.map((k) => `${grid[k].length} ${k}`).join(" × ")}` +
      (n > 400 ? " — over the 400-variant cap; trim some values." : ". Each one is a logged trial.");
}

async function refreshGrid(doc) {
  const picked = [...document.querySelectorAll("input[data-optparam]:checked")].map((c) => c.value);
  for (const inp of document.querySelectorAll("input[data-optvalues]")) {
    const on = picked.includes(inp.dataset.optvalues);
    inp.disabled = !on;
    if (!on) inp.value = "";
  }
  if (picked.length) {
    try {
      const d = await postJSON("/api/design/sweep/suggest", { id: doc.id, params: picked });
      for (const [k, vals] of Object.entries(d.grid)) {
        const inp = document.querySelector(`input[data-optvalues="${k}"]`);
        if (inp && !inp.value) inp.value = vals.join(", ");
      }
    } catch (e) {
      alert_("Could not suggest ranges: " + e.message);
    }
  }
  updateVariantCount();
}

async function startSweep(doc) {
  const grid = sweepGrid();
  const symbol = $("opt-symbol").value;
  $("opt-start").disabled = true;
  try {
    const r = await postJSON("/api/design/sweep", { id: doc.id, symbol, grid });
    $("opt-progress").hidden = false;
    $("opt-progress").textContent = `${r.note} Preparing feature sets…`;
    $("opt-results").replaceChildren();
    pollSweep(doc);
  } catch (e) {
    alert_("Sweep not started: " + e.message);
    updateVariantCount();
  }
}

function pollSweep(doc, { once = false } = {}) {
  stopSweepPoll();
  const tick = async () => {
    let st;
    try {
      st = await getJSON(`/api/design/sweep/status?id=${encodeURIComponent(doc.id)}`);
    } catch {
      return;
    }
    if (!st.exists) return;
    const prog = $("opt-progress");
    if (st.running && st.progress) {
      prog.hidden = false;
      prog.textContent = `Sweeping: ${st.progress.done} / ${st.progress.total} variants (${st.progress.stage})…`;
      if (once) pollSweep(doc); // something is running — keep watching
      return;
    }
    stopSweepPoll();
    if (st.error) {
      prog.hidden = false;
      prog.textContent = "Sweep refused: " + st.error.error;
      updateVariantCount();
      return;
    }
    if (st.results) {
      prog.hidden = false;
      prog.textContent = `Finished ${st.results.variants} variants × ${st.results.bars_evaluated_per_variant} bars on ${st.results.symbol}.`;
      renderSweepResults(doc, st.results);
      if ($("opt-start")) updateVariantCount();
    }
  };
  tick();
  if (!once) GSWEEP_TIMER = setInterval(tick, 2000);
}

function renderSweepResults(doc, res) {
  const box = $("opt-results");
  box.replaceChildren();
  box.appendChild(el("p", { class: "cap" },
    `${res.synthetic ? "SYNTHETIC data — " : ""}${res.data_source} · split at ${res.split.split_ts} ` +
    `(first ${Math.round(res.split.is_fraction * 100)}% fits, the rest judges) · exit model: ${res.exit_model}`));

  const wrap = el("div", { class: "table-wrap" });
  const table = el("table");
  const thead = el("thead");
  const hr = el("tr");
  for (const h of ["#", "Parameters", "Signals", "IS n", "IS exp (R)", "IS win", "OOS n", "OOS exp (R)", "OOS win", "OOS keeps", ""]) {
    hr.appendChild(el("th", {}, h));
  }
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = el("tbody");
  for (const r of res.rows.slice(0, 40)) {
    const tr = el("tr");
    tr.appendChild(el("td", {}, String(r.rank)));
    tr.appendChild(el("td", { class: "mono" },
      Object.entries(r.params).map(([k, v]) => `${k}=${v}`).join("  ")));
    tr.appendChild(el("td", {}, String(r.signals)));
    tr.appendChild(el("td", {}, String(r.is_n)));
    const isExp = el("td", { class: r.is_expectancy_r > 0 ? "v good" : "" }, r.is_expectancy_r.toFixed(3));
    tr.appendChild(isExp);
    tr.appendChild(el("td", {}, (r.is_win_rate * 100).toFixed(0) + "%"));
    tr.appendChild(el("td", {}, String(r.oos_n)));
    const oosExp = el("td", { class: r.oos_expectancy_r > 0 ? "v good" : (r.oos_n ? "v bad" : "") },
      r.oos_n ? r.oos_expectancy_r.toFixed(3) : "—");
    tr.appendChild(oosExp);
    tr.appendChild(el("td", {}, r.oos_n ? (r.oos_win_rate * 100).toFixed(0) + "%" : "—"));
    tr.appendChild(el("td", {},
      !r.sufficient ? "insufficient sample"
        : r.oos_retention === null ? "—"
        : (r.oos_retention * 100).toFixed(0) + "%"));
    const act = el("td");
    const use = el("button", { type: "button", class: "btn-quiet" }, "Use in Configure");
    use.addEventListener("click", () => applySweepRow(r));
    act.appendChild(use);
    tr.appendChild(act);
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  wrap.appendChild(table);
  box.appendChild(wrap);
  if (res.rows.length > 40) {
    box.appendChild(el("p", { class: "cap" }, `Top 40 of ${res.rows.length} shown; all are in the logs.`));
  }
  box.appendChild(el("p", { class: "cap" }, res.honesty));

  const actions = el("div", { class: "opt-row" });
  const ask = el("button", { type: "button", class: "btn" }, "Ask Claude to interpret this sweep");
  ask.disabled = !(GD.ai && GD.ai.available);
  if (ask.disabled) ask.title = (GD.ai && GD.ai.reason) || "Collaborator unavailable.";
  ask.addEventListener("click", () => {
    const top = res.rows.slice(0, 8).map((r) =>
      `#${r.rank} ${Object.entries(r.params).map(([k, v]) => `${k}=${v}`).join(" ")} | ` +
      `IS n=${r.is_n} exp=${r.is_expectancy_r}R win=${(r.is_win_rate * 100).toFixed(0)}% | ` +
      `OOS n=${r.oos_n} exp=${r.oos_expectancy_r}R keeps=${r.oos_retention === null ? "n/a" : r.oos_retention}`
    ).join("\n");
    $("ai-request").value =
      `I swept ${res.variants} variants of ${res.params_swept.join(", ")} on ${res.symbol} ` +
      `(${res.synthetic ? "synthetic" : "real"} data, IS/OOS split at ${res.split.split_ts}). Top rows:\n${top}\n\n` +
      `Interpret this honestly: which rows look like a stable region rather than an isolated peak, ` +
      `how bad is the IS→OOS decay, and is there a parameter change worth proposing — or should I ` +
      `leave the defaults alone? If a change is justified, propose it as a patch.`;
    $("ai-request").focus();
  });
  actions.appendChild(ask);
  actions.appendChild(el("span", { class: "cap" },
    "Interpretation goes through Step 7; applying any change is your explicit Save on Step 3."));
  box.appendChild(actions);
}

function applySweepRow(row) {
  for (const [k, v] of Object.entries(row.params)) {
    const inp = document.querySelector(`#g-configure input[data-param="${k}"]`);
    if (inp) inp.value = String(v);
  }
  showGView("configure");
  const er = $("g-errors");
  er.hidden = false;
  er.className = "gerrors ok";
  er.textContent =
    "Sweep values filled into Configure (Step 3). Review them, then Save draft — the save logs a trial (H12). Nothing is applied until you save.";
  setTimeout(() => { er.hidden = true; er.className = "gerrors"; }, 8000);
}

// ----- new strategy dialog

function openNewStrat() {
  const tbox = $("ns-templates");
  tbox.replaceChildren();
  (GD.templates || []).forEach((t) => {
    const lab = el("label", { class: "ns-engine" });
    const r = el("input", { type: "radio", name: "ns-engine", value: "template:" + t.key });
    lab.appendChild(r);
    const body = el("div");
    body.appendChild(el("strong", {}, t.title));
    body.appendChild(el("div", { class: "d-sub" }, `${t.engine} engine · ${t.summary}`));
    lab.appendChild(body);
    tbox.appendChild(lab);
  });
  const box = $("ns-engines");
  box.replaceChildren();
  GD.engines.forEach((e, i) => {
    const lab = el("label", { class: "ns-engine" });
    const r = el("input", { type: "radio", name: "ns-engine", value: e.key });
    if (i === 0) r.checked = true;
    lab.appendChild(r);
    const body = el("div");
    body.appendChild(el("strong", {}, e.key));
    body.appendChild(el("div", { class: "d-sub" }, e.label));
    lab.appendChild(body);
    box.appendChild(lab);
  });
  $("ns-title").value = "";
  $("newstrat-pop").hidden = false;
  $("newstrat-backdrop").hidden = false;
  $("ns-title").focus();
}

function closeNewStrat() {
  $("newstrat-pop").hidden = true;
  $("newstrat-backdrop").hidden = true;
}

async function createStrat() {
  const title = $("ns-title").value.trim();
  const picked = (document.querySelector("input[name=ns-engine]:checked") || {}).value || "";
  const isTemplate = picked.startsWith("template:");
  if (!isTemplate && !title) { $("ns-title").focus(); return; }
  try {
    const doc = await postJSON("/api/design/create", isTemplate
      ? { template: picked.slice("template:".length) }
      : { title, engine: picked });
    closeNewStrat();
    PLAYBOOKS = null; // the Desk's playbook list must refetch to include the draft
    GD = await getJSON("/api/design");
    PLAYBOOKS = await getJSON("/api/playbooks");
    renderTrees();
    selectG("draft", doc.id);
    showGView("describe");
  } catch (e) {
    alert_(e.message);
  }
}

function alert_(msg) {
  const er = $("g-errors");
  er.hidden = false;
  er.textContent = msg;
}

// ----- draft actions

function collectPatch(doc) {
  const patch = { params: {} };
  patch.title = $("pf-title") ? $("pf-title").value.trim() : doc.title;
  if ($("pf-universe")) {
    patch.universe = [...document.querySelectorAll("#pf-universe input:checked")].map((c) => c.value);
  }
  for (const k of ["context_tf", "setup_tf", "trigger_tf"]) {
    const n = $("pf-" + k);
    if (n) patch[k] = n.value;
  }
  for (const k of ["atr_stop_multiple", "max_hold_minutes"]) {
    const n = $("pf-" + k);
    if (n) patch[k] = Number(n.value);
  }
  for (const inp of document.querySelectorAll("#g-configure input[data-param]")) {
    patch.params[inp.dataset.param] = Number(inp.value);
  }
  if (!$("g-spec-edit").hidden) patch.spec_markdown = $("g-spec-edit").value;
  return patch;
}

async function saveDraft() {
  if (!GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  $("g-errors").hidden = true;
  try {
    const updated = await postJSON("/api/design/save", { id: doc.id, patch: collectPatch(doc) });
    const i = GD.drafts.findIndex((d) => d.id === doc.id);
    GD.drafts[i] = updated;
    PLAYBOOKS = null;
    renderTrees();
    selectG("draft", updated.id);
    const er = $("g-errors");
    er.hidden = false;
    er.className = "gerrors ok";
    er.textContent = `Saved rev ${updated.rev}. Parameter changes were logged as a trial (H12).`;
    setTimeout(() => { er.hidden = true; er.className = "gerrors"; }, 4000);
  } catch (e) {
    const er = $("g-errors");
    er.hidden = false;
    er.className = "gerrors";
    er.textContent = "Not saved: " + e.message;
  }
}

/* Save/load as portable text files. The export is one JSON text file holding the canonical
 * document plus the mechanism spec; loading it creates a NEW draft through the same validation
 * and H12 trial logging as a human edit. Nothing is ever overwritten by a load. */

async function exportDraft() {
  if (!GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  try {
    const r = await fetch(`/api/design/export?id=${encodeURIComponent(doc.id)}`,
      { credentials: "same-origin" });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${doc.id}.strategy.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    const er = $("g-errors");
    er.hidden = false;
    er.className = "gerrors ok";
    er.textContent = `Saved ${doc.id}.strategy.json — a portable text file with the document and its mechanism spec.`;
    setTimeout(() => { er.hidden = true; er.className = "gerrors"; }, 4000);
  } catch (e) {
    alert_("Export failed: " + e.message);
  }
}

async function importStrategyFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  ev.target.value = ""; // same file can be picked again later
  if (!file) return;
  let text;
  try {
    text = await file.text();
  } catch {
    alert_("Could not read that file.");
    return;
  }
  try {
    const doc = await postJSON("/api/design/import", { text });
    PLAYBOOKS = null;
    GD = await getJSON("/api/design");
    PLAYBOOKS = await getJSON("/api/playbooks");
    renderTrees();
    selectG("draft", doc.id);
    showGView("describe");
    const er = $("g-errors");
    er.hidden = false;
    er.className = "gerrors ok";
    er.textContent = `Loaded "${doc.title}" as a new draft (rev ${doc.rev}). The file's parameters were validated and logged as a trial (H12).`;
    setTimeout(() => { er.hidden = true; er.className = "gerrors"; }, 6000);
  } catch (e) {
    alert_("Load failed: " + e.message);
  }
}

async function deleteDraft() {
  if (!GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  if (!window.confirm(
    `Delete "${doc.title}" permanently?\n\nThis removes candidates/${doc.id}/ including its ` +
    `mechanism spec and history — unlike Archive, no copy is kept. Trials already logged ` +
    `against it remain in the ledger (H12).\n\nConsider "Save to file" first.`)) return;
  try {
    await postJSON("/api/design/delete", { id: doc.id });
  } catch (e) {
    alert_("Delete failed: " + e.message);
    return;
  }
  GSEL = null;
  PLAYBOOKS = null;
  await initDesign();
}

async function archiveDraft() {
  if (!GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  if (!window.confirm(`Archive "${doc.title}"? It moves to candidates/_archive — nothing is deleted.`)) return;
  await postJSON("/api/design/archive", { id: doc.id });
  GSEL = null;
  PLAYBOOKS = null;
  await initDesign();
}

async function runScanTest() {
  const doc = findDoc(GSEL);
  const name = GSEL.kind === "draft" ? doc.id : doc.name;
  const out = $("g-results");
  out.hidden = false;
  out.replaceChildren(el("p", { class: "cap" }, "Scanning many bars through the pipeline…"));
  let d;
  try {
    d = GSEL.kind === "draft"
      ? await postJSON("/api/design/test", { id: name })
      : await getJSON(`/api/scan?playbook=${encodeURIComponent(name)}&symbol=${encodeURIComponent(doc.universe[0])}&simulate=true`);
  } catch (e) {
    out.replaceChildren(el("div", { class: "empty" }, "Scan failed: " + e.message));
    return;
  }
  out.replaceChildren();
  out.appendChild(el("h3", {}, `Signal scan — ${d.symbol}, ${d.regime} regime`));
  out.appendChild(el("p", { class: "cap" }, d.note ||
    "Synthetic-bar diagnostic: where the pipeline refuses the strategy, and how often it would fire."));
  const g = el("div", { class: "kv-grid" });
  for (const [k, v] of [
    ["Bars evaluated", String(d.evaluated)],
    ["Would fire", String(d.traded)],
    ["Fire rate", fmt.pct(d.hit_rate, 1)],
  ]) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v" }, v));
    g.appendChild(i);
  }
  out.appendChild(g);
  const mount = el("div");
  mount.style.marginTop = "0.9rem";
  out.appendChild(mount);
  barChartSimple(mount, d.stop_stages.map((s) => ({ label: s.stage, value: s.count })));
  out.appendChild(el("p", { class: "cap" },
    "Where evaluation stopped. Refused by its own conditions, by the gate panel, or by sizing " +
    "are three different problems."));
}

async function runSimTest() {
  if (!GSEL) return;
  const doc = findDoc(GSEL);
  const isDraft = GSEL.kind === "draft";
  const out = $("g-results");
  out.hidden = false;
  if (!isDraft) {
    out.replaceChildren(el("div", { class: "empty" },
      "Simulations from this panel run on drafts (they write a scratch ledger inside the " +
      "draft's folder). For built-ins use: python tools/simulate.py --playbook " + doc.name));
    return;
  }
  const bars = Number($("g-sim-bars").value);
  const btn = $("g-sim");
  btn.disabled = true;
  out.replaceChildren(el("p", { class: "cap" },
    `Running the engine loop for ${bars.toLocaleString()} bars — this is a real subprocess and can take a few minutes…`));
  let d;
  try {
    d = await postJSON("/api/design/simulate", { id: doc.id, bars });
  } catch (e) {
    btn.disabled = false;
    out.replaceChildren(el("div", { class: "empty" }, "Simulation failed: " + e.message));
    return;
  }
  btn.disabled = false;
  out.replaceChildren();
  if (!d.ok) {
    const box = el("div", { class: "empty" });
    box.appendChild(el("strong", {}, d.error));
    if (d.output) box.appendChild(el("pre", { class: "console small" }, d.output));
    out.appendChild(box);
    return;
  }
  const b = d.broker || {};
  out.appendChild(el("h3", {}, `Simulation — ${d.bars} bars, ${d.regime} regime`));
  out.appendChild(el("p", { class: "cap" }, d.note));
  const g = el("div", { class: "kv-grid" });
  for (const [k, v, cls] of [
    ["Decisions", fmt.n(d.decisions), ""],
    ["Trades", fmt.n(d.trades), ""],
    ["Closed trades", fmt.n(b.closed_trades || 0), ""],
    ["Realised PnL (sim)", fmt.usd(b.realised_pnl || 0), (b.realised_pnl || 0) >= 0 ? "good" : "bad"],
    ["Expectancy", b.expectancy_r === undefined ? "—" : fmt.r(b.expectancy_r),
      (b.expectancy_r || 0) >= 0 ? "good" : "bad"],
    ["Win rate", b.win_rate === undefined ? "—" : fmt.pct(b.win_rate, 1), ""],
    ["Costs paid", fmt.usd(b.total_costs || 0), ""],
    ["Halted", d.halted ? String(d.halt_reason) : "no", d.halted ? "bad" : ""],
  ]) {
    const i = el("div", { class: "kvi" });
    i.appendChild(el("div", { class: "k" }, k));
    i.appendChild(el("div", { class: "v " + cls }, v));
    g.appendChild(i);
  }
  out.appendChild(g);
  out.appendChild(el("p", { class: "cap" },
    `Scratch ledger: ${d.ledger}. View it populated with python tools/dashboard.py --ledger "${d.ledger}".`));
}

async function openInDesk() {
  if (!GSEL) return;
  const doc = findDoc(GSEL);
  const name = GSEL.kind === "draft" ? doc.id : doc.name;
  PLAYBOOKS = null; // force the Desk to refetch so new drafts appear in its dropdown
  await window.TM.showView("desk");
  const sel = $("d-playbook");
  if ([...sel.options].some((o) => o.value === name)) {
    sel.value = name;
    sel.dispatchEvent(new Event("change"));
  }
}

// ----- Claude collaborator

async function askClaude() {
  if (!GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  const req = $("ai-request").value.trim();
  const out = $("ai-out");
  if (!req) { $("ai-request").focus(); return; }
  $("ai-send").disabled = true;
  $("ai-busy").hidden = false;
  out.replaceChildren();
  let d;
  try {
    d = await postJSON("/api/design/ai", { id: doc.id, request: req });
  } catch (e) {
    d = { ok: false, error: e.message };
  }
  $("ai-send").disabled = false;
  $("ai-busy").hidden = true;

  if (!d.ok) {
    const box = el("div", { class: "empty" });
    box.appendChild(el("strong", {}, "No proposal. "));
    box.appendChild(document.createTextNode(d.error || "Unknown error."));
    if (d.raw) box.appendChild(el("pre", { class: "console small" }, d.raw));
    out.appendChild(box);
    return;
  }

  AI_PROPOSAL = d;
  out.appendChild(el("h3", {}, "Proposal"));
  out.appendChild(el("p", { class: "ai-expl" }, d.explanation || "(no explanation given)"));

  if (!d.diff.length) {
    out.appendChild(el("p", { class: "cap" }, "No changes proposed — the advice above is the whole answer."));
  } else {
    const t = el("table", { class: "difftable" });
    const hr = el("tr");
    for (const h of ["Field", "Current", "Proposed"]) hr.appendChild(el("th", {}, h));
    t.appendChild(el("thead")).appendChild(hr);
    const tb = el("tbody");
    for (const r of d.diff) {
      const tr = el("tr");
      tr.appendChild(el("td", { class: "mono" }, r.field));
      tr.appendChild(el("td", { class: "mono old" }, JSON.stringify(r.old)));
      tr.appendChild(el("td", { class: "mono new" }, JSON.stringify(r.new)));
      tb.appendChild(tr);
    }
    t.appendChild(tb);
    const wrap = el("div", { class: "table-wrap" });
    wrap.appendChild(t);
    out.appendChild(wrap);
  }

  for (const err of d.validation_errors || []) {
    out.appendChild(el("div", { class: "gerrors" }, "Blocked by validation: " + err));
  }

  const actions = el("div", { class: "ai-actions" });
  const apply = el("button", { type: "button", class: "btn" }, "Apply to draft");
  apply.disabled = !d.applicable;
  if (!d.applicable) {
    apply.title = d.diff.length ? "The proposal failed validation." : "Nothing to apply.";
  }
  apply.addEventListener("click", applyProposal);
  const discard = el("button", { type: "button", class: "btn-quiet" }, "Discard");
  discard.addEventListener("click", () => { AI_PROPOSAL = null; out.replaceChildren(); });
  actions.appendChild(apply);
  actions.appendChild(discard);
  out.appendChild(actions);
  out.appendChild(el("p", { class: "cap" },
    `Model ${d.model}. ${d.usage.input_tokens.toLocaleString()} tokens in, ` +
    `${d.usage.output_tokens.toLocaleString()} out. Applying logs a trial (H12).`));
}

async function applyProposal() {
  if (!AI_PROPOSAL || !GSEL || GSEL.kind !== "draft") return;
  const doc = findDoc(GSEL);
  try {
    const updated = await postJSON("/api/design/save", { id: doc.id, patch: AI_PROPOSAL.patch });
    const i = GD.drafts.findIndex((x) => x.id === doc.id);
    GD.drafts[i] = updated;
    PLAYBOOKS = null;
    AI_PROPOSAL = null;
    renderTrees();
    selectG("draft", updated.id);
    const er = $("g-errors");
    er.hidden = false;
    er.className = "gerrors ok";
    er.textContent = `Applied as rev ${updated.rev} and logged as a trial (H12).`;
    setTimeout(() => { er.hidden = true; er.className = "gerrors"; }, 5000);
  } catch (e) {
    alert_("Could not apply: " + e.message);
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

window.TM.views = { initDesk, initLab, initAdmin, initRun, initDesign, initReadiness, redrawDesignCharts };
