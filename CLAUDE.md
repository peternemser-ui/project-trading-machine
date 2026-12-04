# Doctrine Log — Project Trading Machine

Append-only. Dated entries, newest appended at the bottom of each section. Superseded rules are
**marked, never deleted** — that is what makes performance attribution across rule versions possible.

---

## 0. Precedence stack

Conflicts resolve mechanically, top wins. Never by argument.

1. **Live venue / broker rules** (IBKR order-type limits, exchange sessions, position limits)
2. **Mandate** (`config/risk.yml` capital envelope — the hard ceilings)
3. **Playbook spec** (`playbooks/<name>.md`)
4. **Derived doctrine** (entries in this file)
5. **Intuition** (never overrides 1-4; may only propose a new dated entry)

A rule that lives only in prose will be violated. Every rule below that *can* be enforced by a
deterministic checker **must** name the checker that enforces it. Rules with no enforcing checker are
marked `[PROSE-ONLY]` and are treated as aspirational until a checker exists.

---

## 1. The asymmetric loss function

Stated out loud, because every downstream default derives from it:

> **We are willing to miss good trades. We are not willing to take one bad trade with confident size.**

Therefore:
- No-trade is the default on a coin flip.
- A high no-trade rate is expected and is not a malfunction.
- **But over-abstention is a real error, not a safe default.** It is measured as its own channel
  (`counterfactual` label, Module 8). A system that abstains on everything is as broken as one that
  trades everything; it just fails invisibly.

---

## 2. Pre-registered thresholds

**Written 2026-10-11, before any data exists.** Changing any number here requires a new dated entry in
section 6 naming what it supersedes, and increments the trial counter for every affected playbook.

### 2.1 Playbook promotion criteria (Module 10)

A playbook may be promoted `research` -> `paper` -> `live_min` -> `live_scaled` -> `auto` only on
meeting **all** criteria for the target stage. Promotion is per-playbook. There is no global switch.

| Criterion | research->paper | paper->live_min | live_min->live_scaled | live_scaled->auto |
|---|---|---|---|---|
| Resolved out-of-sample decisions | 100 | 30 paper | 50 live | 100 live |
| Deflated Sharpe Ratio (at 2x modelled cost) | >= 0.95 | >= 0.95 | >= 0.90 | >= 0.90 |
| PBO (CSCV) | <= 0.20 | <= 0.20 | <= 0.25 | <= 0.25 |
| OOS performance retention (CSCV) | >= 0.50 | >= 0.50 | >= 0.40 | >= 0.40 |
| Brier score | — | <= 0.24 | <= 0.22 | <= 0.20 |
| Calibration slope in operating band | — | [0.80, 1.20] | [0.85, 1.15] | [0.90, 1.10] |
| Checker failures in last N decisions | 0 of 100 | 0 of 50 | 0 of 50 | 0 of 100 |
| Live-vs-model slippage | — | within 1.5 sigma | within 1.5 sigma | within 1.0 sigma |
| Mechanism documented here **before** the statistics | required | required | required | required |
| Untouched holdout result | required, read once | — | — | — |
| **Blind verifier** verdict on the promotion packet | required | required | required | required |

### 2.2 Automatic demotion (asymmetric, mirrors section 1)

Demotion is immediate and automatic. Restoration requires the **full** promotion criteria again.

| Trigger | Action |
|---|---|
| Rolling-50 Brier > promotion threshold + 0.04 | demote one stage |
| Rolling DSR < 0.70 on nightly re-validation | demote to `paper` |
| PBO > 0.35 on nightly re-validation | demote to `paper` |
| Calibration slope outside [0.70, 1.30] | demote to `paper` |
| Any checker failure on a live decision | demote to `paper`, halt playbook |
| Slippage > 2 sigma vs model over 20 fills | demote one stage |
| Re-validation date passed without re-validation | demote to `manual` |
| Mechanism invalidated (regime/structural change) | demote to `research` |

### 2.3 Re-validation cadence (the decay clause)

Trading rules decay; biology rules do not. Every playbook carries both:
- **Re-validation date**: 90 days from last validation, maximum.
- **Sample-size trigger**: every 50 new resolved decisions, whichever comes first.

### 2.4 Statistical minimums

- Per-playbook or per-seat calibration is reported as **"insufficient sample"** below **10** resolved
  rows. Never read noise as signal.
- Minimum backtest span per playbook: **3 years** of its native timeframe, or 500 trades, whichever is
  longer.
- Holdout: most recent **18 months**, physically separated in `data/holdout/`, **read once per playbook
  at promotion**. A second read voids it and the playbook returns to `research`.

---

## 3. Hard rules (each names its enforcing checker)

| # | Rule | Enforced by |
|---|---|---|
| H1 | Any load-bearing `CONVENTION` or `MODEL-DEFAULT` assumption -> **no trade, no weighing** | `check_decision.py` |
| H2 | No order transmits without all four exit parts: hard stop, target/trail, time stop, falsifier | `check_ticket.py` |
| H3 | A `no_trade` ruling may never carry an order | `check_decision.py` |
| H4 | Size must equal the computed value exactly; never rounded up | `check_ticket.py` |
| H5 | If size rounds to zero -> `no_trade`, logged with the reason | `sizing.py` + `check_decision.py` |
| H6 | A fired gate produces no order **and a logged row naming the gate** — never a silent skip | `check_gates.py` |
| H7 | Two vendors disagreeing on the same series -> no trade | `check_gates.py` |
| H8 | Seats never estimate a number from a chart; all numerics come from `features.py` | `check_thesis.py` |
| H9 | A verifier brief containing a direction word, PnL state, position state, or a lean-encoding slug is **refused, not warned** | `check_brief.py` |
| H10 | A blind no-trade / do-not-promote is **never** reversed by learning the other seats agree. Reversal is permitted only for a demonstrated misread of a verifiable fact (a number, a date, a level) | `[PROSE-ONLY]` — reviewer seat; logged reversals audited weekly |
| H11 | A falsifier must name an observable present in the feature set and a level present in the ticket | `check_thesis.py`, `check_decision.py` |
| H12 | Every parameter or rule change is a new trial: increments `trials.csv` and raises the DSR bar | `trials.py` |
| H13 | Deployment cap, open heat, cluster heat, max positions, margin headroom — any breach -> no trade | `check_gates.py` |
| H14 | A crypto spot position may not exist without a watchdog synthetic-stop record. Found without one -> **flatten, not adopt** | `watchdog.py` |
| H15 | Edge must be >= 2x modelled round-trip cost | `check_gates.py` |

**No override path exists that does not write a logged row.**

---

## 4. Known venue facts (precedence level 1 — verified 2026-10-11)

| Fact | Consequence |
|---|---|
| IBKR crypto **spot** supports only Market (IOC, requires `cashQty`) and Limit (IOC or cancel-in-5-min). No stop, no bracket, no OCA. | Crypto exposure routes to **futures** by default. Spot requires the watchdog, 0.5x size, 8% notional cap. |
| IBKR crypto commission 0.12-0.18%, **USD 1.75 minimum per order**, capped at 1% of trade value. | Minimum sensible crypto spot order is about **USD 1,500 notional**. |
| Coinbase Derivatives nano BTC/ETH futures: 24/7 except Fri 17:00-18:00 ET maintenance. | The only genuinely 24/7 instrument with native stop support. **Bracket behaviour must be verified empirically in Phase 4, not assumed.** |
| CME Globex micro futures: Sun 18:00 ET -> Fri 17:00 ET with a daily 60-minute halt. | Near-24/5, not 24/7. Session calendar is load-bearing. |
| IB Gateway requires a **daily restart**; IBKR nightly reset is about 23:45-00:45 ET. | A 24/7 book must treat its own broker vanishing nightly as an expected event. IBC handles relogin. |
| TWS API pacing: about 50 req/sec (market data lines / 2), max 50 concurrent historical requests, an identical historical request within 15s is a violation, about 60 historical req per 10 min. | Token-bucket throttle plus disk cache in the ingest layer from day one. |
| Micro futures are exempt from PDT. Equities under USD 25k are not. | **Intraday equities excluded from the Phase 1 universe.** |

---

## 5. Named open conflicts

Recorded rather than silently resolved. Each carries a provisional stance defensible under both readings.

**C1 — "High probability" is ambiguous.**
The operator stated the goal as "short term high probability low risk trades" and selected both trend
(win rate about 35-45%, positive skew) and mean reversion (about 60-70%, negative skew). These conflict.
*Provisional stance:* the objective is **expectancy with calibration**, not win rate. Both sleeves run,
routed by regime. Revisit once at least 50 resolved decisions exist per sleeve.

**C2 — Crypto spot gap risk is irreducible.**
No broker-held stop is possible. The watchdog reduces but cannot eliminate the exposure: if both
processes and the machine die together, the position is unprotected.
*Provisional stance:* route to futures by default, cap spot at 8% of portfolio, state the risk plainly
rather than papering over it. Revisit if IBKR adds crypto stop support.

**C3 — Python 3.14 vs the planned 3.12.**
Only 3.14.0 is installed on this machine. Some quant packages may lack wheels.
*Provisional stance:* build on 3.14 with the already-installed scientific stack (numpy, pandas, pyarrow,
scipy, sklearn). Avoid `hypothesis` and `duckdb` for now — seeded deterministic randomized tests replace
property tests, and pyarrow replaces DuckDB. Revisit at Phase 4 when `ib_async` is required.

**C4 — The AUTO TRADE spec's capital policy vs the pre-registered mandate (added 2026-10-14).**
`AUTO_TRADE_SPEC.md` R13 specifies a 5% combined trading-capital cap with 95% reserved and at
most half the pool per strategy. The mandate (`config/risk.yml`) pre-registers a 25% deployment
cap and 75% reserve. These are different numbers constraining a possibly different capital
measure (the spec itself says the measure is undefined until live configuration).
*Provisional stance:* the mandate stands unchanged (precedence level 2; H12). The conflict is a
named unresolved item on the Production Readiness screen and blocks live capital configuration.
Resolving it requires an explicit operator decision recorded as a dated entry here, defining
which capital measure each percentage constrains.

**C5 — Weekend-flat / commodities-and-indexes emphasis vs the 24/7 crypto/FX design (added 2026-10-14).**
Spec R09 emphasises commodities and indexes, not crypto; R11 mandates Friday exit-only and flat
weekends. The existing S1 trend sleeve is scoped to crypto/FX precisely because those are the
instruments reachable at reference equity, and four of them trade 24/7.
*Provisional stance:* both constraints are schedule/universe policy, not alpha questions. The
Friday boundary is displayed as proposed `00:00 Friday, America/Denver`, unconfirmed. Whether a
weekend-flat trend sleeve on crypto/FX retains enough breadth folds into the existing Phase 3
question. No automatic Sunday resume until the operator confirms the week boundary.

---

## 6. Dated entries

### 2026-12-03 — The AI-operation requirement is withdrawn; rules-only is now doctrine
Supersedes AUTO_TRADE_SPEC R05, spec section 12 (AI-directed money management) and spec section 17
(Architecture and Claude integration). Those sections are withdrawn in full.

The system is **rules-only**. Every strategy is deterministic and operator-authored. No component may
call a language model, research, self-improve, or make a production decision. The design collaborator
(`src/tm/design/ai.py`), its dashboard route, and its interface panel are deleted; no model call of any
kind remains in the codebase, and the operations strip now reports the AI service as `absent` rather
than `unconfigured`, so the interface cannot imply a capability that does not exist.

Rationale, and why this is a strengthening rather than a loss: the 2026-10-11 entry already removed LLM
seats from the per-signal hot path, on the reasoning that a frontier-model chain is too slow, too
costly, non-deterministic and **unbacktestable**, and that determinism is what makes golden replay and
the audit trail trustworthy. R05 survived that decision only as unimplemented aspiration, and it
contradicted the layer architecture actually built. Carrying a requirement the code deliberately does
not satisfy is precisely the `[PROSE-ONLY]` failure mode section 3 exists to prevent. The honest move is
to withdraw it rather than leave it standing as an unenforced rule.

`scikit-learn` remains in the dependency set for purged cross-validation only — detecting overfitting,
never fitting a model. Calibration (`calibration.csv`) scores pre-registered probability forecasts after
the fact with Brier and log-loss contributions; it updates nothing.

### 2026-10-11 — Initial doctrine
Established section 0 precedence stack, section 1 loss function, section 2 pre-registered thresholds,
section 3 hard rules H1-H15, section 4 venue facts, section 5 open conflicts C1-C3. Supersedes nothing.

Architecture decision: the eleven decision-pipeline modules are adopted as a **governance layer**
(Layer B) wrapped around a **deterministic alpha layer** (Layer A). LLM seats are relocated out of the
per-signal hot path. Blind verification (Module 5) now governs **playbook promotion** rather than
individual signals, on the reasoning that this is the decision where confirmation bias is most expensive
and where a frontier-model seat cost is justified. H10 transfers to it intact.

Rationale for Layer A being LLM-free: a short-term engine firing on 5-60 minute bars cannot route every
signal through a frontier-model chain — too slow, too costly, non-deterministic, and **unbacktestable**.
Determinism is a hard requirement because the golden-replay test is what makes the backtest and the
audit trail trustworthy.

### 2026-10-11 — Capital envelope pre-registered
`config/risk.yml` committed with reserve 75% / deployment cap 25%, per-trade risk 0.40% of portfolio
(0.60% hard ceiling), open heat 2.0%, cluster heat 1.0%, max 6 positions, 10% target annual vol,
quarter-Kelly ceiling. Daily / weekly / monthly loss limits 1.0% / 2.5% / 5.0%.

The per-trade **risk basis** (fraction of total portfolio) and the **deployment cap** (fraction of
portfolio exposable as margin plus notional) are deliberately separate numbers doing separate jobs.
Conflating them is a known small-account failure — see `pitfalls.md` P-004.

### 2026-10-11 — Validation thresholds corrected against a measured null distribution
**Supersedes** the DSR and PBO rows in section 2.1 and the DSR row in section 2.2, both written
earlier today. The original numbers (DSR >= 0.60, PBO <= 0.35) were set before the statistics were
implemented and were on the wrong scale.

Two errors, both found by the Phase 1 "validate the validator" acceptance test:

1. **The DSR is a probability**, not a ratio. A bar of 0.60 is near the centre of its null
   distribution, not in the tail. Measured across 12 independent all-noise panels (100 variants,
   2,000 observations each), the DSR of the in-sample winner ranged 0.33-0.62 with a median of
   0.48 — so the original 0.60 bar would have admitted pure noise roughly half the time.
   Corrected to **>= 0.95**, the conventional significance level, which sits well clear of the
   measured null maximum of 0.624.

2. **PBO centres on 0.50 under the null**, as the theory requires. Measured range across the same
   12 panels: 0.411-0.646, median 0.5002. A promote bar of 0.35 was therefore inside the null's
   left tail. Corrected to **<= 0.20**, with demotion above 0.35.

3. **Added OOS performance retention as a promotion criterion.** It separated the cases more
   cleanly than PBO did: pure noise retained -14% to +8% of its in-sample performance out of
   sample (median 0.2%), while a genuine persistent edge retained 100%. A statistic that
   discriminates this sharply belongs in the gate, not only in the diagnostics.

Method note: the thresholds are now set *from* the measured null rather than chosen a priori.
This is still pre-registration — the null was measured on synthetic noise with no reference to any
real instrument, playbook or candidate strategy, and no strategy has yet been evaluated. What is
forbidden is moving a threshold after seeing a *candidate's* score; calibrating a statistic against
its own null before any candidate exists is how the bar becomes meaningful in the first place.

The corrected numbers are mirrored in `config/risk.yml` under `validation`.

### 2026-10-11 — Reference equity set to USD 45,000; envelope unchanged
**Supersedes nothing.** Adds `capital.reference_equity_usd` to the mandate. Every pre-registered
risk number in section 2 and in `config/risk.yml` is **unchanged** by this decision.

Finding that prompted it. Sizing was implemented and immediately showed that at USD 20,000 a
0.40% risk budget is USD 80/trade, which is below the risk of one micro contract at a 2.0x ATR
stop for seven of the ten instruments in the Phase 1 universe:

| instrument | risk of 1 contract @ 2.0x ATR | min equity at 0.40% |
|---|---|---|
| MET  | USD 19   | USD 4,750 |
| M6A  | USD 80   | USD 20,000 |
| M6E  | USD 101  | USD 25,300 |
| M2K  | USD 120  | USD 30,000 |
| MCL  | USD 150  | USD 37,500 |
| MES  | USD 180  | USD 45,000 |
| MGC  | USD 280  | USD 70,000 |
| MNQ  | USD 380  | USD 95,000 |
| MBT  | USD 440  | USD 110,000 |
| SIL  | USD 1,100 | USD 275,000 |

At USD 20,000 only M6A and MET were reachable — FX and micro-ether, two clusters — which
collapses the diversification the regime router depends on and leaves both sleeves without the
instruments they were designed for.

Three resolutions existed: raise per-trade risk to ~0.90% (which makes one losing trade consume
90% of the daily loss limit and changes what "low risk" means), tighten stops below 1.5x ATR
(which buys sizing viability by placing the stop inside normal noise — a bad trade), or fund to
the level the envelope was designed for. **The operator chose to fund to ~USD 45,000.**

Consequence: at USD 45,000 the reachable universe is **MES, M2K, MCL, M6E, M6A, MET** — six
instruments across four clusters (equity index, energy, FX, crypto). MGC, MNQ, MBT and SIL remain
in the registry as designed-for but out of reach; they are not marked `deferred` because the
sizing gate already refuses them with a named reason and a logged row (H5/H6), which is the
correct mechanism. `tools/universe_audit.py` reports reachability explicitly so this is visible
before a decision rather than discovered during one.

Standing caveat: metals exposure is unavailable at this capital level (MGC needs USD 70,000).
A four-cluster universe is adequate but thinner than the five the gate taxonomy anticipates.

### 2026-10-11 — Stop timeframe drives capital requirement; sleeve allocation revised
**Supersedes** the implicit assumption in the build plan that both sleeves could run on the same
universe. It cannot, and the reason is arithmetic rather than strategic.

A stop is sized in ATR of the timeframe the trade is held over. Daily ATR is roughly
`sqrt(24)` ~ 4.9x hourly ATR, so a trend sleeve holding for days needs a stop about five times
wider than a mean-reversion sleeve holding for hours, and therefore about five times the equity
to hold one contract of the same instrument.

Measured at USD 45,000 with 0.40% risk and a 2.0x ATR stop (`tools/universe_audit.py --by-sleeve`):

| sleeve | stop timeframe | reachable | clusters |
|---|---|---|---|
| S2 mean reversion | 1h ATR | 12 / 14 | all 5 (crypto, energy, equity index, FX, metals) |
| S1 trend | 1d ATR | 7 / 14 | 2 only (crypto, FX) |

S1 on MES would need roughly USD 184,000; the next instrument it unlocks at all is M2K at
USD 66,000.

**Revised allocation, and it partly inverts the plan's recommendation.** The plan leaned toward
trend as the better-evidenced edge (Moskowitz-Ooi-Pedersen; a century of trend-following data).
That evidence is unchanged, but at this capital level trend can only be expressed on crypto and
FX, while mean reversion is the sleeve that reaches a diversified universe. So:

* **S1 trend** is scoped to the crypto and FX instruments (BTI, ETI, BTC, ETH, M6A, M6E, MET).
  Note that four of those seven are genuinely 24/7, which fits the operator's 24/7 requirement
  well — trend on always-open instruments is a coherent sleeve, not a consolation.
* **S2 mean reversion** is scoped to the full reachable universe and carries the diversification.
* The regime router still arbitrates between them, but it now arbitrates over *different and
  partly disjoint* instrument sets, which must be modelled explicitly rather than assumed away.

Not resolved by tightening the trend stop below ~1.5x daily ATR: that places the stop inside
normal daily noise and converts a trend system into a random stop-out generator. Rejected for
the same reason the 0.75x ATR option was rejected earlier today — buying sizing viability by
making the strategy worse is not a trade worth making.

Open question carried forward: whether a trend sleeve restricted to crypto and FX retains enough
breadth to be worth running at all, or whether S1 should be deferred until equity supports
equity-index and commodity trend. **To be decided by the Phase 3 validation, not by argument.**

### 2026-10-14 — AUTO TRADE specification adopted as the interface and architecture direction
**Supersedes nothing in sections 0–4.** `AUTO_TRADE_SPEC.md` v1.0 is adopted as the product,
interface and implementation specification for the operator-facing system. The refactor runs on
branch `auto-trade`; Phase 0 deliverable is `REPOSITORY_AUDIT.md`.

What changes: the dashboard becomes a four-workspace terminal (Command Center, Trading Desk,
Strategy Lab, Trading System Design Center) with System Operations and Production Readiness as
utility destinations, the spec's design tokens (dark terminal default), explicit `DEMO`/`PAPER`/
`LIVE` environment labels computed server-side, an entry-permission state with named reasons, and
deep links. Existing panels migrate per the map in `REPOSITORY_AUDIT.md`; nothing is deleted.

What does not change: the mandate (`config/risk.yml`), every pre-registered threshold in
section 2, the hard rules, and the checker enforcement. Two conflicts between the spec and
existing doctrine are recorded as C4 (capital policy) and C5 (weekend-flat / universe emphasis)
rather than silently resolved; both appear as unresolved gates on the Production Readiness
screen and block the corresponding live configuration.

The spec's own constraint is honoured: this adoption authorizes interface and architecture work
only. It does not authorize live trading, data purchases, email delivery, or broker connection
changes.

### 2026-10-16 - AUTO TRADE STUDIO package adopted as research input; context lookahead fixed
**Supersedes nothing in sections 0-5.** The operator supplied the AUTO TRADE STUDIO build
package (vendored at `docs/auto-trade-studio/`, edition 1.1). Adopted from it in this change:
the indicator computation contracts (section 9 of the package), two research strategy
templates, and the chart-first Design Center direction. Its capital-policy and schedule
conflicts with the mandate remain C4/C5, unchanged.

**1. Context-bar lookahead found and fixed.** The simulator (`exec/engine.py` FeatureCache)
and both dashboard evaluation paths selected the higher-timeframe context bar by OPEN time
(`ctx_ts <= setup_ts`). With left-labelled bars and frames precomputed over the full series,
that handed every decision the context bar still FORMING around it - a 1h decision against a
1d context read the rest of its own day. This is the S12 class of error the package's
acceptance tests name ("at 10:15 a 10:00-11:00 bar is not available"). All context lookups now
route through `tm.data.store.closed_context_indices`, which requires the context window to have
closed by the setup bar's close. Consequence stated plainly: **every simulation result produced
before this date overstated the context tier's information and is void as evidence.** The sim
ledgers are scratch and regenerable; nothing in the real decision ledger was live.

**2. Feature version 1.1.0.** Added, per the package's contracts, with completed-bar
semantics: `ema_trend` (span 50) with `ema_trend_dist_atr` and `ema_trend_slope_atr` (k=3);
`donchian_upper_prev`/`donchian_lower_prev`/`donchian_break` - the prior-20-bar channel that
EXCLUDES the tested bar, with transition (not state) break semantics and strict inequality;
`macd`/`macd_signal`/`macd_hist`/`macd_cross` (12/26/9, cross-on-this-completed-bar). No
existing feature changed meaning. New lookbacks are pre-registered defaults, not tuned values.

**3. Two engine templates, DRAFT / UNVALIDATED.** `donchian_breakout` (package TPL-A: 1h
EMA50 direction + agreeing slope permits; first completed 15m close beyond the prior-20-bar
extreme enters; 2.0x entry-ATR stop, 3.0x frozen non-loosening trail, no fixed target) and
`macd_trend` (package TPL-B: 1h MACD zero-line AND signal-line permission as separate
conditions; fresh 15m signal-line cross enters; risk policy identical to TPL-A so the signal is
the only variable). Both are Design Center engines like `rsi_reversion` - absent from the
playbook registry, reachable only as drafts, promotable only through Module 10. Instantiated as
drafts `tpl_a_ema_donchian_atr_baseline` and `tpl_b_dual_timeframe_macd_challenger` with their
mechanisms written before any statistics. ADX/VWAP/relative-volume filters are deliberately
OFF pending ablation experiments (each is a new trial under H12).

**4. Design Center additions.** Research-template gallery (a template arrives as an ordinary
draft - same validation, same H12 trial logging); a Chart tab serving candles, the engine's own
indicator series and PRE-GATE signal markers from the same deterministic feature frames the
pipeline reads (labelled SYNTHETIC, markers labelled "conditions passed", never "trade");
an indicator device rack on the Visual rules tab reading values from a live pipeline run (H8:
a device never computes its own number). No promote/trade-live control exists in the editor.
