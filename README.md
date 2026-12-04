# Project Trading Machine

Multi-asset, near-24/7 systematic trading system executing through Interactive Brokers.
A deterministic alpha layer wrapped in a calibrated governance layer.

**Status: Phase 0 complete, Phase 1 substantially complete. Zero live orders. No broker
connection. Nothing is tradeable** — `spec_verified` is `no` for every instrument, which is a
hard gate until the registry is reconciled against IBKR `reqContractDetails`.

## Licence and nature of this software

MIT (see `LICENSE`). This is a research and simulation system: it contains no broker connection and
transmits no orders. Strategies are deterministic and operator-authored; no component calls a language
model. Nothing here constitutes financial advice or a recommendation to trade.

Read `CLAUDE.md` first. It is the doctrine log: the precedence stack, the pre-registered
thresholds, the hard rules and what each one's enforcing checker is, the venue facts, and every
dated decision with what it supersedes. It is the authority; this file is orientation.

---

## Quick start

```bash
# Nothing to install: numpy, pandas, pyarrow, scipy, sklearn, pyyaml, pydantic,
# fastapi, uvicorn and openpyxl are already present.
# Python 3.14 (the plan said 3.12; see doctrine conflict C3).

python -m pytest -q                              # 262 tests (261 pass, 1 env-dependent skip)
python tools/validate.py --self-test             # validate the validator
python tools/universe_audit.py --by-sleeve       # what is reachable at your capital
python -m tm.features.features --symbol MES --synthetic --asof last

# Dashboard. Prints a localhost URL with a one-time session token.
python tools/dashboard.py

# To see it populated before any real decisions exist:
TM_LEDGER_ROOT=./demo python tools/make_demo_data.py
python tools/dashboard.py --ledger ./demo
```

`PYTHONPATH=src` is needed for `python -m tm.*` (pytest reads it from `pyproject.toml`).

---

## The three findings that shaped this build

Each one invalidated something the plan assumed. All are in the doctrine log with dates.

**1. IBKR crypto spot cannot hold a stop.** The TWS API supports only Market (IOC, requires
`cashQty`) and Limit for crypto — no stop, no bracket, no OCA. On the one asset class that is
genuinely 24/7, the broker will not hold your protective order. Crypto therefore routes to
*futures* by default (Coinbase nano BTI/ETI at 24/7, CME MBT/MET at 23/5), and spot is capped at
8% of portfolio behind a watchdog with a 0.5x size multiplier. The residual gap risk is
irreducible and is stated rather than papered over (conflict C2).

**2. My pre-registered validation thresholds were on the wrong scale.** DSR >= 0.60 and
PBO <= 0.35 were written before the statistics existed. Measured against a null of 12 all-noise
panels: DSR ranged 0.33-0.62, PBO ranged 0.41-0.65 with a median of 0.5002 (exactly the
theoretical value). Both bars admitted pure noise. Corrected to DSR >= 0.95 and PBO <= 0.20, and
OOS retention >= 0.50 was added because it separated the cases far more cleanly.

**3. Stop timeframe drives the capital requirement, so the two sleeves cannot share a universe.**
Daily ATR is about 4.9x hourly ATR, so a trend sleeve needs roughly five times the equity per
contract that a mean-reversion sleeve needs on the same instrument. At USD 45,000: mean reversion
reaches 12 of 14 instruments across all 5 clusters; trend reaches 7 of 14 across crypto and FX
only. This partly inverts the plan's recommendation — the better-evidenced sleeve is the
capital-constrained one. Whether a crypto/FX-only trend sleeve has enough breadth is left to
Phase 3 validation rather than settled by argument.

A fourth finding set the capital assumption: at USD 20,000 a 0.40% risk budget is USD 80/trade,
below the risk of one micro contract at a 2.0x ATR stop for seven of ten instruments. Reference
equity is now USD 45,000, which keeps every pre-registered risk number intact.

---

## Architecture

```
LAYER A -- ALPHA (deterministic, code only, zero LLM)
  data ingest -> feature store -> playbook signals -> regime router
  -> portfolio construction -> vol-targeted sizing -> ticket
  Identical code in backtest and live. This is where edge lives.
                              |
                              v  every ticket, no exceptions
LAYER B -- GOVERNANCE
  gate panel -> decision form S1-S4 + assumption tags + falsifier
  -> five deterministic checkers  <== HARD BLOCK, no override
  -> calibration ledger -> doctrine log -> playbook registry
  -> staged autonomy -> operator dashboard
                              |
                              v
            IBKR router + synthetic-stop watchdog
```

Layer A is LLM-free by design: a short-term engine firing on 5-60 minute bars cannot route every
signal through a frontier-model chain, and determinism is a hard requirement because the
golden-replay test is what makes the backtest trustworthy. The LLM seats move to where they are
decisive — **blind verification governs playbook promotion**, not individual signals, because
that is the decision where confirmation bias is most expensive.

---

## What is built

| Area | Module | State |
|---|---|---|
| Doctrine, precedence, pre-registered thresholds | `CLAUDE.md` | complete |
| Capital envelope (the mandate) | `config/risk.yml` | complete, pre-registered |
| Instrument registry, 14 names, 5 clusters | `config/instruments.csv` | complete, **unverified specs** |
| Gate panels, 3 asset classes | `config/gates/*.yml` | taxonomy complete, evaluator pending |
| Error-pattern register, 41 numbered entries | `pitfalls.md` | seeded |
| Config loading, envelope invariants | `src/tm/config.py` | complete |
| Instruments, tick rounding, cost model | `src/tm/instruments.py` | complete |
| Sessions, rolls, holidays | `src/tm/data/calendars.py` | complete (2024-2027) |
| Parquet bar store, integrity checks | `src/tm/data/store.py` | complete |
| IBKR pacing throttle | `src/tm/data/throttle.py` | complete |
| Deterministic synthetic bars, 5 regimes | `src/tm/data/synthetic.py` | complete |
| Features, 28 with provenance, no lookahead | `src/tm/features/features.py` | complete |
| Position sizing, capital envelope in code | `src/tm/alpha/sizing.py` | complete |
| Sharpe / PSR / **Deflated Sharpe** / MinTRL | `src/tm/validate/metrics.py` | complete |
| **PBO via CSCV** | `src/tm/validate/pbo.py` | complete |
| Purged k-fold + embargo, walk-forward | `src/tm/validate/purged_cv.py` | complete |
| Trial counter (multiplicity defence) | `src/tm/validate/trials.py` | complete |
| Read-once holdout guard | `src/tm/validate/holdout.py` | complete |
| Ledger: 5 CSVs, 89-column decision schema | `src/tm/ledger/` | schemas frozen |
| Calibration scoring, 3 channels | `src/tm/ledger/score.py` | complete |
| AUTO TRADE terminal (4 workspaces + ops/readiness) | `src/tm/dashboard/` | complete |
| Five deterministic checkers (H1-H15) | `src/tm/checkers/` | complete |
| Sleeves S1/S2 + governance pipeline | `src/tm/alpha/sleeves/`, `src/tm/governance/` | complete, unvalidated |
| Paper broker, engine loop, sim feed | `src/tm/exec/`, `src/tm/data/feed.py` | complete, sim-only |
| Test suite | `tests/` | 262 tests, 261 passing, 1 skip |

## What is not built

Phase 2 onward, in dependency order:

- **IBKR connectivity** (`src/tm/exec/`) — `ib_async`, contract resolution, `tools/verify_specs.py`.
  Until this runs, `spec_verified` stays `no` and nothing is tradeable. **This is the next step.**
- **Backtest engine** (`src/tm/backtest/`) — event-driven, sharing `features.py` and `sizing.py`
  with live. Cost and fill models. Required for the spec's five-year evidence packages, together
  with an external historical provider (readiness item).
- **Watchdog** (`src/tm/watchdog/`) — synthetic stops for crypto spot, mutual deadman heartbeat.
- **Journal export** (`journal.xlsx`) — the round-trippable commented spreadsheet.

---

## Phase 1 acceptance tests

| # | Criterion | State |
|---|---|---|
| 1 | `features.py --symbol X --asof D` emits feature JSON; three values hand-checked against a broker chart | CLI **done**; hand-check **blocked** — needs IB Gateway |
| 2 | Determinism replay byte-identical | **done** — `tests/golden/`, including cross-process with differing `PYTHONHASHSEED` |
| 3 | Validator correctly rejects a deliberately overfit toy strategy | **done** — `tools/validate.py --self-test` |
| 4 | Cost model reproduces IBKR's published crypto minimum and micro-futures round turn | **done** — `tests/unit/test_core.py` |

Acceptance test 1 is the only one that cannot be completed without a broker connection, and it is
deliberately the one that matters most: it is the check that the data layer is telling the truth.

---

## AUTO TRADE terminal (the operator dashboard)

`python tools/dashboard.py` serves the terminal and prints a URL carrying a session token
generated fresh for that process.

The interface follows `AUTO_TRADE_SPEC.md` (adopted 2026-10-14; see the doctrine entry and
`REPOSITORY_AUDIT.md` for the Phase 0 audit and feature migration map). Four primary workspaces —
**Command Center** (`#/command`), **Trading Desk** (`#/desk`), **Strategy Lab** (`#/lab`),
**Design Center** (`#/design`) — plus **System Operations** (`#/ops`) and **Production
Readiness** (`#/readiness`) as utility destinations, reachable through the `Ctrl+K` palette.
The shell is a 44 px header (product, explicit `DEMO` environment badge computed server-side,
account alias, workspaces, safety controls), a 28 px operations strip (per-service health,
`ENTRY BLOCKED` with named reasons, next proposed deadline), and a 24 px footer (ledger,
snapshot age, timezone, version). Dark terminal is the default; tokens live in
`design-tokens.css`.

Two spec-versus-doctrine conflicts are deliberately unresolved and visible on the readiness
screen rather than silently decided: C4 (spec R13's 5%/95% capital split vs the mandate's
25%/75%) and C5 (weekend-flat, commodities/indexes emphasis vs the 24/7 crypto/FX sleeve).

### Native Windows shell (Tauri 2 / Rust)

`src-tauri/` wraps the terminal in a native WebView2 window — no address bar, own taskbar
identity, window position persisted and restored. It is a supervisor, not an app rewrite
(audit ADR-5): it spawns the Python backend on a free loopback port with a token it injects
via `TM_SESSION_TOKEN`, navigates to it when ready, and kills it on exit. The access model is
unchanged. Trading logic never enters the shell.

```bash
# prerequisites (one-time): rustup + VS Build Tools C++ workload; WebView2 ships with Windows 11
cd src-tauri
cargo run                 # development
cargo build --release     # produces target/release/auto-trade-shell.exe
```

Launch the release exe from anywhere (it finds the repo via its own path, the working
directory, or `TM_PROJECT_ROOT`); set `TM_LEDGER_ROOT` first to view a different ledger.
`python tools/dashboard.py` remains the reversible browser fallback.

**Access.** Three independent checks, because the page shows position state, P&L and the whole
decision ledger: the socket binds `127.0.0.1` only; every request's client address must be a
loopback address; every request must carry the token. No data leaves the machine — there is no
outbound request in the module and the page loads no external script, style or font. A strict CSP,
`no-store`, `no-referrer` and `X-Frame-Options: DENY` are set on every response.

**It does not lead with P&L.** The doctrine says realised profit is a delayed, noisy and
actively misleading per-decision label, so the hero is **calibration** — *does your 0.70 mean
70%?* — followed by the miss-direction split and the gate wall. Realised R sits lower down,
aggregated only, as Module 8 requires. Inverting the usual hierarchy is the point, not an
oversight.

| Panel | What it answers |
|---|---|
| Annunciator rail | Which binary system states are wrong right now |
| Capital envelope | Reserve vs deployable, and the two risk numbers kept separate |
| **Calibration (hero)** | Reliability curve, Brier, skill score, slope, band table |
| Miss direction | Took a bad trade vs skipped a good one, never netted |
| Gate wall | What the system refused, and how often |
| Decisions | Every ruling including no-trades, filterable, with a full decision card |
| Outcome, aggregate | Cumulative R, R distribution, expectancy beside the win rate |
| Validation | Trial counts feeding the DSR bar, holdout status |
| Owed a label | Unadjudicated falsifiers and counterfactuals |
| Universe | Live session state and whether one position is even affordable |

The decision card renders S1-S4, the assumption ledger with load-bearing CONVENTION and
MODEL-DEFAULT tags reading as an instant visual no-trade, the discrimination result, the
four-part exit, and the blind-verifier mismatch — each with the hard rule it triggers spelled out.

Charts are hand-built SVG: no dependencies, no build step, no CDN. Colours come from a
CVD-validated palette (checked with the data-viz validator in both light and dark modes), every
chart has a legend or direct labels, hover and keyboard focus give the same readout, and the
calibration panel ships a table view so no value is gated behind a pointer.

**On an empty ledger the panels say so** rather than rendering blank frames, and the hero
explains what has to happen first. That is the screen you will actually see on day one.

---

## Discipline mechanisms, and why each exists

These are the parts that are easy to skip and expensive to add later.

- **`trials.csv`** logs every parameter set ever evaluated, including abandoned ones. That count
  feeds the Deflated Sharpe threshold, so looking harder provably raises the bar. It cannot be
  reconstructed after the fact — nobody remembers the forty variants they discarded in week two.
- **`data/holdout/`** is a physically separate tree, read once per playbook, every read logged to
  `HOLDOUT_READS.md` with a stated reason. A second read voids the playbook.
- **`decisions.csv`** has an empty `falsifier_outcome` column. That empty column is what converts
  opinions into a track record.
- **Every no-trade is logged** with its hypothetical ticket and shadow-tracked. Without that
  channel over-abstention is invisible, and over-abstention is a real error, not a safe default.
- **`pitfalls.md`** is append-only and numbered, cited by number. Entries are patterns, not
  incidents.
- **Tests write to an isolated ledger** (`TM_LEDGER_ROOT`). Without it, test rows would inflate
  the trial count and silently raise the DSR bar for every future real evaluation.

---

## Honest caveats

1. **No alpha is demonstrated.** Nothing in this repository shows that any strategy makes money.
   The validation harness exists first precisely because the honest answer may be "not yet", and
   Phase 3 may kill both sleeves. That would be the system working.
2. **Every instrument spec is unverified.** The numbers in `config/instruments.csv` are a baseline
   for comparison against IBKR, not an authority. Trusting a tick value typed from memory is the
   exact hallucination failure this architecture exists to catch.
3. **Coinbase nano specs (BTI, ETI) are guesses** and marked `pending`. Their bracket behaviour
   must be verified empirically, not assumed — and they are the only genuinely 24/7 instruments
   with native stop support, so this matters more than it looks.
4. **The spread proxy is a proxy.** Corwin-Schultz conflates volatility with spread on volatile
   bars. Gate replay uses the calibrated `typical_spread_ticks` from the registry instead;
   C-S is a relative indicator only.
5. **Roll dates are approximated** as the third Friday of a contract month. Right for the
   equity-index and FX micros, wrong for several commodity contracts. Replaced by
   `reqContractDetails` expiry dates in Phase 2.
6. **The holiday calendar runs out on 2027-12-31** and raises `CalendarRangeError` past it rather
   than guessing. Extending it is a two-minute edit; a silently wrong holiday can corrupt a year
   of backtest results.
7. **Metals are unreachable** at reference equity (MGC needs about USD 70,000). The universe is
   four effective clusters, not five.
8. **The terminal has not been visually reviewed by its author.** The Chrome extension was not
   connected during either build (checked again at the AUTO TRADE refactor), so it is verified
   by test, endpoint smoke tests and code review, not by looking at it. Report anything that
   renders wrong.
