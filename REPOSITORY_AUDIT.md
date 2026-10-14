# Repository audit — AUTO TRADE refactor, Phase 0

Date: 2026-10-14. Branch: `auto-trade` (reversible; `master` untouched).
Spec: `AUTO_TRADE_SPEC.md` v1.0. Doctrine: `CLAUDE.md` (precedence level above this document
for anything touching the mandate or pre-registered thresholds).

This is the Phase 0 deliverable required by spec §21: inventory, feature migration map,
architecture decision record, risk/unknown register, baseline tests, demo-isolation statement.
No live account exists. No broker connection exists. Nothing here changes that.

---

## 1. Inventory

### 1.1 Backend (Python 3.14, FastAPI, pandas/pyarrow stack — all local)

| Area | Module | State |
|---|---|---|
| Config + capital envelope invariants | `src/tm/config.py`, `config/risk.yml` | working, pre-registered |
| Instrument registry (14 names, 5 clusters) | `src/tm/instruments.py`, `config/instruments.csv` | working, **all specs unverified → hard-gated** |
| Session calendars, rolls, holidays 2024–2027 | `src/tm/data/calendars.py` | working |
| Parquet bar store + integrity checks | `src/tm/data/store.py` | working |
| IBKR pacing throttle | `src/tm/data/throttle.py` | working |
| Deterministic synthetic bars, 5 regimes | `src/tm/data/synthetic.py` | working |
| Realtime simulated feed | `src/tm/data/feed.py` | working |
| Features (28, provenance, no lookahead) | `src/tm/features/features.py` | working |
| Sizing (capital envelope in code) | `src/tm/alpha/sizing.py` | working |
| Sleeves S1 trend / S2 range fade | `src/tm/alpha/sleeves/` | working, unvalidated (no claim of edge) |
| Governance decision pipeline (8 stages) | `src/tm/governance/pipeline.py` | working |
| Five deterministic checkers (H1–H15) | `src/tm/checkers/` | working |
| Validation: DSR, PBO/CSCV, purged CV, trials, holdout | `src/tm/validate/` | working, self-tested against a measured null |
| Ledger (5 CSVs, 89-col decision schema) + scoring | `src/tm/ledger/` | working |
| Paper broker + engine loop (simulation only) | `src/tm/exec/simulator.py`, `engine.py` | working, sim-only |
| IBKR connection status/probe (no orders) | `src/tm/exec/connection.py` | working, read-only probe |
| Operator dashboard server (loopback + token) | `src/tm/dashboard/app.py` | working |
| Dashboard payloads | `src/tm/dashboard/views.py` | working |
| Backtest engine | `src/tm/backtest/` | **not built** |
| Watchdog (crypto-spot synthetic stops) | `src/tm/watchdog/` | **not built** |

### 1.2 Frontend (vanilla JS + hand-built SVG, no dependencies, no CDN)

Four views in `src/tm/dashboard/static/`: **Measure** (annunciators, capital, calibration hero,
miss direction, gate wall, decisions, outcomes, validation, chase, universe), **Trade desk**
(pipeline stage trace, conditions by tier, ticket + four-part exit, playbook spec), **Test lab**
(runnable test actions as subprocesses, blocked actions with reasons), **Admin** (broker
connection, first-order preconditions, hard-rule enforcement table, instrument registry, mandate).

### 1.3 Tools and tests

`tools/`: dashboard, simulate, validate (--self-test), universe_audit, make_demo_data.
`tests/`: 158 passing, 1 skip (unit / negative / golden / chaos / fixtures). This is the
Phase 0 baseline; it passes on this branch before any refactor commit.

### 1.4 Secrets

None found in the repository. `config/connection.yml` (if created) holds host/port only —
no credentials; IBKR auth lives in TWS/Gateway. Nothing to redact from this report.

## 2. Feature migration map (spec T01: no silent deletion)

| Existing feature | Destination in AUTO TRADE | Notes |
|---|---|---|
| Measure: annunciator rail | Command Center — operations strip + attention queue | Binary states become per-service states + ranked attention items |
| Measure: capital envelope panel | Command Center — summary strip + Capital & Risk panel | Mandate numbers unchanged (see risk R-1) |
| Measure: calibration hero, miss direction, gate wall | Command Center — production evidence region | Kept intact; calibration remains above realised P&L by doctrine |
| Measure: decisions table + decision card | Command Center — bottom blotter, "Decision history" | Deep-linkable by decision id |
| Measure: outcomes (aggregate) | Command Center — equity/drawdown panel | Pool-denominated R, aggregate only |
| Measure: simulation run panel | Command Center — AI/engine activity panel | Labeled DEMO; honest about being a simulation |
| Measure: validation + holdout, chase | Strategy Lab | Evidence belongs in the Lab per spec §10 |
| Measure: universe table | Instrument Universe (utility destination, in Lab shell) | Eligibility recalculated from data, not asset class |
| Trade desk (stages, conditions, ticket, spec) | Trading Desk | Kept whole |
| Test lab (actions, blocked list, output) | Strategy Lab — engineering tests section | Spec §10.3: engineering tests distinct from strategy evidence |
| Admin: connection, preconditions, hard rules, registry, mandate | System Operations (utility destination) | Read-only mandate stays read-only |
| — (new) | Trading System Design Center | Playbook specs become the Describe view; Configure from sleeve params; Visual rules / Code views marked not built |
| — (new) | Production Readiness | Spec §3 live-configuration gates, honest unset/unconfigured/unverified states |
| Theme toggle, token access model, CSP/loopback | Retained | Dark becomes the default per spec §6; access model unchanged |

Nothing is deleted. Panels move; their payload code in `views.py`/`score.py` is unchanged.

## 3. Architecture decision record

**ADR-1: Keep FastAPI + vanilla-JS/SVG frontend; no React/TypeScript rewrite.**
Spec §17.3: "Audit first. Preserve the current framework and working backend unless a documented
limitation requires a change" and "Do not replace a functioning stack merely to match a
speculative architecture." The current stack has zero dependencies, a strict CSP, a working
loopback+token access model, and 158 passing tests. No documented limitation requires React.
Revisit if detachable multi-window workspaces (spec §5) exceed what `window.open` on the same
origin can do.

**ADR-2: Environment is `DEMO` until a broker adapter exists.**
Spec §4.2 requires explicit `DEMO`/`PAPER`/`LIVE` labels and that DEMO be technically incapable
of transmitting an order. The current system satisfies the strongest form: there is no order
transmission code path at all. The environment badge is computed server-side, not a UI toggle.

**ADR-3: The spec's capital policy is recorded as a conflict, not applied.**
Spec R13 (5% combined pool, 95% reserve, half-pool per strategy) conflicts with the
pre-registered mandate (`config/risk.yml`: 25% deployment cap, 75% reserve). Doctrine precedence
puts the mandate above derived documents, and H12 makes every parameter change a logged trial.
The conflict is recorded as C4 in `CLAUDE.md` §5 and surfaced on the Production Readiness screen
as an unresolved live-configuration gate. Live risk-taking is blocked anyway (specs unverified),
so nothing is lost by resolving this deliberately rather than silently.

**ADR-5 (added 2026-10-14, after Phase 1): Native Windows shell via Tauri 2 (Rust), as a wrapper.**
Spec §3 calls packaging "an architecture decision after audit, not a reason to rewrite the app",
and §17.3 permits "a Windows shell ... without relocating trading logic into the UI". `src-tauri/`
is exactly that: a Rust process that picks a free loopback port, generates the session token,
spawns `tools/dashboard.py` with the token injected via `TM_SESSION_TOKEN`, waits for readiness,
points a WebView2 window at it, and kills the backend on exit. No trading logic, no IPC into the
page, no change to the loopback+token access model. The browser launch path remains fully
functional as the reversible fallback. WinUI/XAML rewrite was rejected (would discard the
working, tested UI); Electron rejected (heavier runtime, no benefit over the OS-shipped WebView2).

**ADR-4: Friday/weekend policy and universe emphasis are readiness items, not code defaults.**
Spec R09 (commodities/indexes emphasis, not crypto) and R11 (Friday exit-only, flat weekends)
conflict with the existing 24/7 crypto/FX-scoped trend sleeve. Recorded as C5; shown in
Production Readiness with the spec's proposed boundary (00:00 Friday, America/Denver) marked
**proposed, unconfirmed** exactly as spec §3 requires.

## 4. Risk / unknown register

| # | Risk or unknown | Handling |
|---|---|---|
| R-1 | Spec R13 capital policy vs pre-registered mandate | Conflict C4; readiness gate; no silent change |
| R-2 | Friday boundary civil-time semantics unconfirmed | Shown as proposed `00:00 Friday America/Denver`, unconfirmed |
| R-3 | Weekend flat vs 24/7 sleeve design | Conflict C5; Phase 3 validation decides sleeve fate, operator decides policy |
| R-4 | IBKR historical API cannot supply full 5-year futures archive (expired contracts >2y) | External/local historical-provider interface required before spec §10 five-year evidence is possible; coverage checks mandatory |
| R-5 | All instrument specs unverified | Existing hard gate stands; entry mode is BLOCKED with this reason |
| R-6 | Coinbase nano (BTI/ETI) specs are guesses | Already marked `pending`; bracket behaviour must be verified empirically |
| R-7 | Python 3.14 vs quant-package wheels (`ib_async`) | Existing conflict C3; revisit at broker-integration time |
| R-8 | No paper/live protection manager, no watchdog | Protection status renders as counts with `unverified`/`missing` states, never a green shield |
| R-9 | Email adapter, paid data provider | Not configured; adapters are readiness items; nothing sends or purchases during implementation |

## 5. Demo-mode isolation

- There is no broker order code path anywhere in the repository; `tm/exec/simulator.py` is a
  paper broker over synthetic/stored bars and cannot reach a network endpoint.
- The dashboard binds `127.0.0.1`, verifies loopback per request, and requires a per-process
  token; CSP forbids all external loads. No outbound request exists in the module.
- Tests and demos write to an isolated ledger via `TM_LEDGER_ROOT`, so demo rows cannot inflate
  the trial counter or the DSR bar. Demo decision rows carry `code_version=SYNTHETIC-DEMO` and
  the UI labels them.

## 6. Phase plan from here

Phase 1 (this branch): design tokens, app shell (header / operations strip / footer), four
primary workspaces + System Operations + Production Readiness, hash deep links, command palette,
honest empty/stale/unknown states. Phases 2–5 follow the spec and are not attempted until
Phase 1 is reviewed.
