# S2 — Range fade

**Status:** `research` · **Autonomy:** none · **Version:** 0.1.0
**Created:** 2026-10-11 · **Re-validate by:** 2027-01-09 (90 days) or after 50 resolved decisions
**Sleeve:** S2 mean reversion · **Horizon:** 1–24 hours · **Structure class:** probabilistic

---

## 1. Mechanism — why this should work, written before any statistics

**The claim.** In a range-bound market, a push to the edge of the recent range that is *not*
accompanied by a volatility expansion or a participation increase is more likely to be
inventory-driven than information-driven, and inventory-driven moves revert.

**Who is on the other side, and why they lose.** Two populations:

1. **Breakout chasers.** A move to the top of a 40-bar channel looks like the start of something.
   Momentum screens fire there, and so do retail breakout rules. When the move has no volume or
   volatility behind it, there is no new information, so the push exhausts and those entries are
   immediately underwater.
2. **Stop clusters.** Protective stops pool just beyond obvious range extremes. Reaching them
   produces forced flow that is price-insensitive and brief. The flow is mechanical, not an
   opinion, so it does not persist.

**Why the edge should persist.** The mechanism is a liquidity premium: we are paid to absorb
inventory that someone else must move *now*. That compensation does not get arbitraged away
because the forced seller's urgency is the source of it. It does, however, **disappear when the
move is informational** — which is the whole reason the regime filter and the volume/volatility
conditions below are entry requirements rather than refinements.

**When it should stop working, stated in advance.** This playbook should fail when:
- the higher frame is genuinely trending (the "range" premise is false);
- volatility is expanding (the move is information, not inventory);
- an event is pending (price is discovering a new level, not reverting to an old one);
- participation is rising with the move (real demand, not a sweep).

Each of those is a hard entry condition or a gate, not a judgement call.

**What would falsify the mechanism itself**, as opposed to a single trade: if confirmed trades
cluster in *expanding*-volatility conditions, the reversion is not inventory-driven and the
stated mechanism is wrong even if the P&L is positive. Review this at every re-validation.

---

## 2. Universe

Reachable at reference equity with an hourly-ATR stop (`tools/universe_audit.py --timeframe 1h`):

`M2K, MCL, M6E, M6A, MET, BTI, ETI, MBT, MES, MGC`

Crypto spot (`BTC`, `ETH`) is **excluded** from this playbook: no broker-held stop, and a
1–24 hour horizon does not justify carrying synthetic-stop gap risk for a thin edge.

---

## 3. Multi-timeframe contract

| Tier | Timeframe | Role |
|---|---|---|
| Context | 4h | **Permission.** Must be a range. A trending 4h frame forbids all entries. |
| Setup | 1h | Signal formation: the deviation and its conditions. |
| Trigger | 5m | Entry timing and the microstructure sanity check. |

**The context tier can only forbid, never command.** A range context does not generate a trade;
it permits the setup tier to.

---

## 4. Entry specification

All conditions computed from `features.py`. No condition may be eyeballed.

### 4.1 Context permission (4h) — all required

| Condition | Feature | Test |
|---|---|---|
| Not trending | `trend_state` | `== range` |
| Trend weak | `ema_spread_atr` | `abs(x) < 0.75` |
| Path inefficient | `efficiency_ratio` | `< 0.35` |
| Vol not extreme | `vol_regime` | `in {low, normal, high}` — `extreme` forbids entry |

### 4.2 Setup (1h) — all required

| Condition | Feature | Long (fade a low) | Short (fade a high) |
|---|---|---|---|
| Stretched from anchor | `dev_atr` | `<= -1.50` | `>= +1.50` |
| Confirmed by z-score | `zscore` | `<= -1.50` | `>= +1.50` |
| At the channel edge | `donchian_pos` | `<= 0.15` | `>= 0.85` |
| Not already extended | `rsi_14` | `>= 15` | `<= 85` |
| **Vol NOT expanding** | `vol_pct_rank` | `<= 0.85` | `<= 0.85` |
| **Participation NOT rising** | `volume_rel` | `<= 1.80` | `<= 1.80` |

The last two are the mechanism conditions. Without them this is a knife-catcher.

### 4.3 Trigger (5m)

| Condition | Feature | Test |
|---|---|---|
| Spread acceptable | quoted spread (live) or `typical_spread_ticks` | `<= 2` ticks |
| No violent 5m gap | `gap_atr` | `abs(x) <= 1.5` |
| Session tradeable | session state | open, and not inside a thin window |

**Entry type:** limit at the current 5m close, never market. We are being paid to provide
liquidity; crossing the spread to do it gives the payment back.

---

## 5. Exit specification — all four parts mandatory (rule H2)

| # | Part | Rule |
|---|---|---|
| 1 | **Hard stop** | `2.0 x ATR(14, 1h)` from entry, rounded away from entry |
| 2 | **Target** | Return to `anchor_ewma` (the 1h EWMA anchor), i.e. the deviation closing |
| 3 | **Time stop** | 24 hours. A reversion that has not happened in a day was not inventory. |
| 4 | **Falsifier** | *This thesis is wrong if `dev_atr` extends beyond ±2.5 while `vol_pct_rank` rises above 0.90 within 24 hours* — that combination says the move was informational after all |

**Trail:** none until +1R; after +1R, trail at `1.0 x ATR`.

Expected R-multiple to target: roughly 1.3–1.9 depending on where the anchor sits. **The target
is where the mechanism says the move ends, not a number chosen to make the R look good**
(pitfall P-011).

---

## 6. Required gates

Beyond the standard panel for the asset class: event blackout (the mechanism is void when price
is discovering a level), roll window, data integrity, the full risk-budget set, and
`edge >= 2x` modelled round-trip cost.

One playbook-specific gate: **no entry in the final 60 minutes before a session close**, because
the time stop cannot run and the position inherits an unmanaged gap.

---

## 7. Known ways this playbook kills accounts

Named here so the review has them in front of it. Each is a `pitfalls.md` entry.

- **P-039** High hit rate with negative skew. This sleeve wins often and loses large. Expect a
  60–70% win rate and a left tail several times the average win. **The win rate is not evidence.**
- **P-020** Fading a move that was actually information. The vol and volume conditions exist for
  this; relaxing either to get more trades removes the mechanism and keeps the trades.
- **P-009** Widening the stop when price keeps going. The stop is the invalidation level. Moving
  it converts a planned 1R loss into the tail that defines this sleeve's risk.
- **P-015** Cost sensitivity. At 1.3–1.9R targets on micro contracts this is cost-sensitive. It
  must survive the 2x cost sweep or it does not exist.

---

## 8. Pre-registered promotion criteria

Inherited from `CLAUDE.md` section 2.1 and **not** restated here, deliberately — a playbook that
carries its own copy of the thresholds is a playbook that can quietly soften them.

Playbook-specific additions:
- Confirmed trades must **not** be concentrated in expanding-volatility conditions. If they are,
  the stated mechanism is wrong and promotion is refused regardless of the statistics.
- Realised win rate below 0.50 refutes the mechanism (inventory reversion should hit often), even
  if expectancy is positive. Positive expectancy with a low hit rate means something else is
  working and this spec does not describe it.

## 9. Validation log

Nothing yet. No backtest has been run against this spec.
