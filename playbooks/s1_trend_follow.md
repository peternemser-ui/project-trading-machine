# S1 — Vol-scaled trend follow

**Status:** `research` · **Autonomy:** none · **Version:** 0.1.0
**Created:** 2026-10-11 · **Re-validate by:** 2027-01-09 (90 days) or after 50 resolved decisions
**Sleeve:** S1 trend · **Horizon:** 1–15 days · **Structure class:** probabilistic

---

## 1. Mechanism — why this should work, written before any statistics

**The claim.** Prices adjust to new information gradually rather than instantly, because the
participants who must react are slow for structural reasons. That gradual adjustment is a
persistent drift that a position taken in its direction captures.

**Who is on the other side, and why they lose.** Three populations, and none of them is stupid:

1. **Hedgers with a mandate.** A producer hedging output or an airline hedging fuel transacts
   because its business requires it, not because it has a view on price. It pays a premium for
   immediacy and certainty. The literature on time-series momentum is explicit that speculators
   earn this by providing liquidity to hedgers — the return is a **risk transfer payment**, not
   a mispricing.
2. **Rebalancers.** Funds with fixed weights sell what rose and buy what fell on a calendar.
   That flow is mechanical and pro-cyclical against the trend.
3. **Slow institutional reallocation.** A large allocator changing a view executes over weeks
   because it cannot do otherwise without moving the market against itself. The drift *is* that
   execution.

**Why the edge should persist.** It is compensation for carrying risk that someone else is
structurally obliged to shed, so arbitraging it away would require taking the other side of a
hedger's necessity. This is the most-replicated edge in the literature — Moskowitz, Ooi and
Pedersen across 58 instruments, and roughly a century of trend-following evidence — which is
evidence of robustness, not of easiness.

**When it should stop working, stated in advance.** This playbook should fail when:
- the market is range-bound (no adjustment is in progress to ride);
- volatility is extreme (the stop distance makes the position uneconomic and gap risk dominates);
- the move is already complete (entering the last third of an adjustment pays the exit, not the entry).

**The hardest thing about this playbook is not the rules, it is tolerating them.** Win rate is
expected at **35–45%** with a long *right* tail. Long flat periods are structural, not a
malfunction. The urge to switch it off peaks exactly when its expectancy is unchanged
(pitfall P-038). The defence is that demotion is driven by pre-registered calibration thresholds
and never by discomfort.

**What would falsify the mechanism itself:** if returns were concentrated in instruments with no
natural hedging population, the risk-transfer explanation is wrong and something else is
happening. Check this at each re-validation.

---

## 2. Universe — and the capital constraint that defines it

A trend sleeve holds for days, so it must stop against **daily** ATR, which is about 4.9x hourly
ATR. That is roughly 5x the equity per contract that S2 needs on the same instrument.

Reachable at reference equity with a daily-ATR stop
(`tools/universe_audit.py --timeframe 1d`): **`MET, ETI, BTI, M6A, M6E, BTC, ETH`** — crypto and
FX only. `MES` would need about USD 184,000.

**This is a real limitation and it is stated rather than worked around.** Four of those seven are
genuinely 24/7, so trend on always-open instruments is a coherent sleeve rather than a
consolation. But whether seven instruments across two clusters is enough breadth for a sleeve
whose entire risk profile depends on diversification is **an open question for Phase 3 validation,
not something to settle by argument.** See the doctrine entry of 2026-10-11.

Crypto spot (`BTC`, `ETH`) is **permitted** here, unlike in S2, because the multi-day horizon
makes the synthetic-stop watchdog's polling interval immaterial relative to the holding period.
Still subject to the 8% notional cap and the 0.5x size multiplier.

---

## 3. Multi-timeframe contract

| Tier | Timeframe | Role |
|---|---|---|
| Context | 1d | **Permission.** Must be trending, with an efficient path. |
| Setup | 4h | Signal formation: vol-scaled momentum and channel position. |
| Trigger | 1h | Entry timing and the microstructure check. |

---

## 4. Entry specification

### 4.1 Context permission (1d) — all required

| Condition | Feature | Test |
|---|---|---|
| Trending | `trend_state` | `== up` for longs, `== down` for shorts |
| Separation real | `ema_spread_atr` | `abs(x) >= 0.75` |
| Path efficient | `efficiency_ratio` | `>= 0.35` |
| Vol not extreme | `vol_regime` | `!= extreme` |

### 4.2 Setup (4h) — all required

| Condition | Feature | Long | Short |
|---|---|---|---|
| Vol-scaled momentum | `tsmom_vol_scaled` | `>= +0.50` | `<= -0.50` |
| Aligned with context | `ema_spread_atr` | `> 0` | `< 0` |
| **Not already exhausted** | `donchian_pos` | `<= 0.97` | `>= 0.03` |
| **Not the last third** | `dev_atr` | `<= +4.0` | `>= -4.0` |

`tsmom_vol_scaled` rather than raw momentum, because a 2% move in MES and a 2% move in MBT are
not the same signal and sizing on the raw number concentrates risk in whatever is most volatile
(pitfall P-003).

The two "not exhausted" conditions are the entry discipline. Trend following does not mean buying
at any price in an uptrend; it means buying an adjustment that still has distance to run.

### 4.3 Trigger (1h)

| Condition | Feature | Test |
|---|---|---|
| Spread acceptable | quoted spread or `typical_spread_ticks` | `<= 2` ticks |
| No exhaustion gap | `gap_atr` | `abs(x) <= 2.0` |
| Session tradeable | session state | open; weekend crypto at 0.5x size |

**Entry type:** limit at the 1h close. A trend entry is never urgent — if it has to be chased,
the premise that there is distance left to run is already weaker.

---

## 5. Exit specification — all four parts mandatory (rule H2)

| # | Part | Rule |
|---|---|---|
| 1 | **Hard stop** | `2.5 x ATR(14, 1d)` from entry, rounded away from entry |
| 2 | **Trail** | Chandelier: `3.0 x ATR(14, 1d)` from the highest high since entry (lowest low for shorts), moving **only** toward entry |
| 3 | **Time stop** | 15 days. An adjustment that has not progressed in three weeks is over. |
| 4 | **Falsifier** | *This thesis is wrong if `trend_state` on the 1d frame leaves `up`/`down` and `efficiency_ratio` drops below 0.25 within 15 days* — the adjustment has stopped |

**No fixed target.** Deliberate: the right tail is where this sleeve's entire expectancy lives,
and a fixed target truncates it. The trail is the exit mechanism. This is the one structural
difference from S2 and it is the reason the two sleeves diversify each other rather than
duplicating.

Stops are **wider** than S2's (2.5 vs 2.0 ATR) on a **slower** timeframe, which is where the 5x
capital requirement comes from.

---

## 6. Required gates

The standard panel, plus: event blackout (an adjustment interrupted by an event is a different
trade), roll window (a multi-day hold must not straddle a roll), and the full risk-budget set.

Playbook-specific: **maximum 2 concurrent S1 positions in the crypto cluster**, because with only
two clusters reachable, three correlated crypto positions would be one bet in three tickets
(pitfall P-005). The cluster heat cap enforces the risk; this caps the count as well.

---

## 7. Known ways this playbook kills accounts

- **P-038** Abandoning it mid-drawdown. A 35–45% win rate produces losing streaks of six or seven
  by construction. The equity curve will look broken while the expectancy is intact.
- **P-009** Moving the stop. The chandelier trail moves one way only. A trail that is allowed to
  loosen is not a trail.
- **P-007** Adding to a winner without a new decision row. Each addition is its own decision with
  its own risk allocation against open heat.
- **P-005** Three crypto longs counted as diversification. With two clusters reachable this is
  the live risk, not a theoretical one.
- **P-017** Fitting the lookbacks. `tsmom_vol_scaled` at 60 bars and the 0.50 threshold are round
  numbers chosen before any data was examined. Tuning them is a new trial and raises the DSR bar.

---

## 8. Pre-registered promotion criteria

Inherited from `CLAUDE.md` section 2.1. Playbook-specific additions:

- **Win rate below 0.50 is expected and is not a demotion trigger.** Stated explicitly so it
  cannot later be read as underperformance.
- Realised skew must be **positive**. A trend sleeve with negative skew is not following trends;
  it is selling options somewhere and the spec does not describe what it is doing.
- Must survive the 2x cost sweep **and** a sensitivity check on the momentum lookback: if the
  edge exists only at 60 bars and vanishes at 40 and 90, it is a fit, not a mechanism.
- Returns must not be concentrated in a single instrument. With seven reachable, one instrument
  carrying the result means there is no sleeve, just a lucky position.

## 9. Validation log

Nothing yet. No backtest has been run against this spec.
