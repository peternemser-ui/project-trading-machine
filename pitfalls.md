# Pitfalls Register

**Append-only. Numbered. Never renumbered.** Entries are error *patterns*, not incidents. Every seat
scans this file before ruling and cites entries by number. When a new loss or error is analysed, the
question is "which numbered pattern is this?" — and only if the answer is none does a new entry get
appended.

Seeded 2026-10-11 with known failure patterns from the trading and quant-validation literature, plus
the patterns the source QA system learned the hard way. None of these are hypothetical; all of them
have cost someone money or credibility.

---

## Sizing and money management

**P-001 — Rounding position size up.**
A computed size of 1.4 contracts becomes 2 "because 1 feels too small." Intended risk doubles silently.
*Guard:* `sizing.py` rounds down only; `check_ticket.py` asserts size equals the computed value (H4).

**P-002 — Size rounds to zero and gets forced to one.**
The computed size is 0.3 contracts; the operator takes 1 anyway. Risk is now 3x intended on the trade
most likely to be marginal in the first place.
*Guard:* zero-size is a logged `no_trade`, not a floor of one (H5).

**P-003 — Risking a fixed dollar amount regardless of instrument volatility.**
USD 80 on MES and USD 80 on MNQ are not the same bet. Ignoring per-instrument vol concentrates risk in
whichever instrument happens to be moving most.
*Guard:* vol-scaled sizing, `size = risk_$ / (atr_mult * ATR_$)`.

**P-004 — Conflating the risk basis with the deployment cap.**
"25% of my portfolio goes to trading" is read as "I risk 25% per trade" or as "I may lose 25%." They are
different numbers doing different jobs: one governs exposure, the other governs loss.
*Guard:* `config/risk.yml` keeps `deployment_cap_pct` and `risk_per_trade.base_pct` separate and
`check_gates.py` enforces both independently.

**P-005 — Correlated positions counted as diversification.**
Long MES, long MNQ, long M2K is one bet in three tickets. Open heat looks like 3 x 0.4% = 1.2% and is
actually closer to 1.1% on a single factor.
*Guard:* cluster heat cap, `cluster_heat_max_pct`, and `max_positions_per_cluster`.

**P-006 — Full Kelly, or Kelly on an unmeasured edge.**
Kelly sizing on an edge estimate derived from the same data that produced the strategy is a recipe for
ruin. The estimate error dominates.
*Guard:* `kelly_cap_fraction: 0.25`, and the Kelly input comes only from out-of-sample measured edge.

**P-007 — Adding to a losing position.**
Averaging down converts a bounded loss into an unbounded one and destroys the pre-registered risk
number the trade was sized against.
*Guard:* one ticket, one stop. Any size increase is a new decision with its own row and its own risk
allocation against open heat.

---

## Exits

**P-008 — A thesis with no expiry.**
"It will work eventually" is not a thesis. Capital sits in a dead trade while opportunity cost
compounds, and the decision can never be scored because it never resolves.
*Guard:* mandatory time stop (H2) and a pre-registered falsifier with a horizon.

**P-009 — Moving the stop away from entry.**
The single most expensive habit in discretionary trading. It converts a planned 1R loss into an
unplanned 3R one, and it voids every risk number computed before entry.
*Guard:* stops may only move toward entry (trail), never away. Enforced in `check_ticket.py` on
modify orders.

**P-010 — Mental stops.**
An unplaced stop is not a stop. On a 24/7 instrument with no broker-side stop support this is how
accounts die over a weekend.
*Guard:* futures use native brackets placed atomically; crypto spot requires a watchdog synthetic-stop
record or the position is flattened (H14).

**P-011 — Target with no mechanism.**
A target chosen to make the R-multiple look good, rather than because something happens at that level,
produces a backtest that depends on a number with no reason to exist.
*Guard:* playbook must state the exit mechanism before the statistics.

---

## Validation and overfitting

**P-012 — Reporting the best of N backtests as if N were 1.**
The headline Sharpe of the best variant out of fifty is not evidence. Selection bias inflates it in
proportion to how hard you looked.
*Guard:* `trials.csv` logs every parameter set ever evaluated, including abandoned ones, and that count
feeds the Deflated Sharpe Ratio (H12).

**P-013 — Standard k-fold cross-validation on overlapping labels.**
A label computed as a forward return overlaps neighbouring samples, so training and test sets share
information. Every resulting number is leakage.
*Guard:* purged k-fold with embargo; CPCV for the Sharpe distribution.

**P-014 — Peeking at the holdout.**
Looking at the holdout "just to check" converts it into training data. Its value was entirely in never
having been seen.
*Guard:* `data/holdout/` physically separated; `holdout.py` records every read; a second read voids it
and returns the playbook to `research`.

**P-015 — Backtesting without costs, then adding them later.**
Costs change which trades are worth taking, not just the bottom line. A strategy optimised cost-free
optimises toward trades that do not survive. Research consistently finds backtested Sharpe overstates
live by 30-50% or more.
*Guard:* costs are inside the backtest loop, and every playbook is swept at 1x, 2x and 3x modelled cost.

**P-016 — Survivorship and unadjusted series.**
Splits, dividends, contract rolls and delisted instruments each silently manufacture returns.
*Guard:* `calendars.py` roll handling; data-integrity gate; adjusted-series assertions in ingest.

**P-017 — A fit with no mechanism.**
If there is no explanation for why the edge exists and who is on the other side, the most likely
explanation is that it does not.
*Guard:* mechanism documented in the doctrine log **before** the statistics; promotion blocked without
it, at any Sharpe.

**P-018 — Re-validating only after a loss.**
Checking the system when it hurts, and not when it is comfortable, is a selection effect on your own
oversight.
*Guard:* nightly decay monitor runs regardless of PnL; fixed re-validation dates and sample triggers.

---

## Decision quality

**P-019 — Trading a signal that is already in the price.**
The signal is real and the move has happened. Most traders have no name for this state, which is
precisely why they chase it. Imported directly from the source QA system, where it is one of the most
frequently mis-clicked options because a real signal feels like a tradeable one.
*Guard:* S2 option 2 in the decision form, screened *after* the not-tradeable screen.

**P-020 — Picking the most plausible alternative when the evidence cannot distinguish.**
This is the definition of a losing discretionary trade, and it is the failure mode the entire
governance layer exists to catch. A read can be careful, well-reasoned and probably right and still be
the wrong decision, because the data does not separate it from its rivals.
*Guard:* the discrimination test — name the competing hypotheses and the observable that excludes each.
An alternative excluded only by a lower prior is not excluded.

**P-021 — The obvious setup is the suspect state.**
Stop runs, liquidity sweeps, narrative, already-priced news. When a setup looks easy, that is the
planted case.
*Guard:* obvious-answer inversion and the model-default test, run hardest when the setup looks clean.

**P-022 — A load-bearing assumption worn as a fact.**
"It usually bounces here", "correlations will hold", "there will be liquidity at that level", "vol is
normal". Each is a CONVENTION tag pretending to be data.
*Guard:* the assumption ledger with four tags; any load-bearing CONVENTION or MODEL-DEFAULT is no
trade, no weighing (H1). "Obvious" is not a tag.

**P-023 — A range used to rescue an uncertain read.**
Stating "entry 4200-4260" does not make an unreadable tape readable. A tolerance band expresses
precision about something you can actually see; it does not substitute for seeing it.
*Guard:* tolerance band must survive at both edges, or the estimate is load-bearing and it is no trade.

**P-024 — Reversing a blind abstention because the other seats agree.**
Every scored instance of this in the source system was a loss. Unanimity is a reason to recheck, not a
reason to abandon the abstention.
*Guard:* H10. Reversal only on a demonstrated misread of a verifiable fact; reversals logged and
audited weekly.

**P-025 — Over-abstention as a safe default.**
Abstaining on everything feels prudent and fails invisibly. A false abstention filters out a perfectly
good trade and never appears in the PnL.
*Guard:* the counterfactual label channel — every no-trade is logged with its hypothetical ticket and
shadow-tracked, and the miss-direction split tracks it as its own error column.

**P-026 — Grading a single decision by its PnL.**
A good decision can lose and a reckless one can win. Scoring per-decision by outcome teaches the wrong
lesson with great confidence, because the lesson arrives with the authority of money.
*Guard:* three label channels; the process label (did the pre-registered falsifier fire?) is primary;
the outcome label is used in aggregate only.

---

## Contamination and blindness

**P-027 — A filename that encodes the lean.**
`copper-breakout-long/` tells the blind verifier the answer before it reads anything.
*Guard:* neutral situation slugs; `check_brief.py` refuses to emit a brief containing a lean-encoding
slug (H9).

**P-028 — A screenshot wide enough to include the order form.**
One crop leaks the whole position and the PnL. The verifier is no longer blind and nobody notices.
*Guard:* crops limited to price action; anything showing the book is quarantined in `reveal/`.

**P-029 — A status line that leaks a read.**
"Verifier pending; the 4,200 level held" is contamination. Status lines must be process-only.
*Guard:* `check_brief.py` scans status text for level references and direction words.

**P-030 — One sentence of intake prose seeding a false premise everywhere downstream.**
The source system logged a single descriptive sentence propagating a wrong fact through four
independent seats. Intake notes describe what is where, never what anything means.
*Guard:* intake prose linted; working notes live in `coordinator-notes.md`, which the verifier never
opens.

**P-031 — Two same-model seats agreeing, read as independent confirmation.**
Shared training produces correlated errors. Agreement is weaker evidence than it looks.
*Guard:* close-call diversity check — a second verifier on a different model when probabilities
straddle the threshold.

---

## Operations

**P-032 — Assuming the broker is always there.**
IB Gateway requires a daily restart and IBKR has a nightly reset window. A 24/7 system that treats this
as an outage rather than an expected event will thrash.
*Guard:* IBC-driven relogin; reconnect-then-reconcile before any new order.

**P-033 — Adopting an untracked position on restart.**
The process restarts, sees a position, and assumes it is managed. It has no stop record and no exit.
*Guard:* reconcile on every start; a position with no stop record is flattened, not adopted (H14).

**P-034 — Pacing violations from an unthrottled data layer.**
Identical historical requests inside 15 seconds, or more than about 60 per 10 minutes, get the
connection throttled or banned mid-session.
*Guard:* token-bucket throttle and disk cache in `ingest.py` from day one.

**P-035 — Different code in backtest and live.**
The backtest computes a feature one way and the live engine another. The divergence is discovered by
losing money.
*Guard:* one `features.py`, one `sizing.py`, shared by both; byte-identical golden-replay test in CI.

**P-036 — A duplicate or partial fill treated as a whole one.**
Position state drifts from broker state and every downstream risk number is wrong.
*Guard:* reconciliation against broker statement daily; chaos tests for duplicate and partial fills.

**P-037 — Candidate generation treated as not-a-decision.**
The universe scan is itself a choice, and selection effects enter before the decision chain starts.
Logging only the decisions the scan produced hides them.
*Guard:* log the scan, not just its output.

---

## Human factors

**P-038 — Abandoning a trend sleeve mid-drawdown.**
Trend has a 35-45% win rate and long flat periods by construction. The urge to switch it off peaks
exactly when its expectancy is unchanged.
*Guard:* demotion is driven by pre-registered calibration thresholds, never by discomfort; the stated
rule is in the doctrine log before the drawdown.

**P-039 — Preferring the mean-reversion sleeve because the win rate feels better.**
High hit rate with negative skew hides tail risk. It is the most comfortable way to lose an account.
*Guard:* capital envelope, cost-stress sweep, and the objective defined as expectancy with calibration
rather than win rate. Open conflict C1.

**P-040 — Changing a parameter and forgetting why.**
Six months later nobody knows which version produced which track record, so no attribution is possible.
*Guard:* dated doctrine entries, supersession markers, superseded rules marked and never deleted.

**P-041 — Letting a rule live only in prose.**
The hard-won lesson from the source system, after the same mistakes recurred for weeks: a rule that
lives only in prose will be violated.
*Guard:* every hard rule in the doctrine log names its enforcing checker, or is explicitly marked
`[PROSE-ONLY]` so the gap is visible rather than assumed closed.
