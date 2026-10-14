"""Wilder RSI mean reversion — a Design Center engine template.

Multi-timeframe by construction, like every sleeve here: the CONTEXT tier (higher frame) must
permit, the SETUP tier forms the signal from Wilder's RSI, the TRIGGER tier times the entry.
The RSI itself is the genuine Wilder calculation — ``features.py`` computes ``rsi_14`` with
Wilder's smoothing (`_wilder_rsi`), not a plain moving average.

The mechanism this engine expresses: an RSI extreme on the setup frame, inside a non-trending
higher frame, with no volatility expansion and no participation surge, is more likely inventory
exhaustion than new information — and exhaustion reverts toward the anchor. The same two
mechanism guards as the range-fade engine apply, because an RSI extreme during an informational
move is not an opportunity, it is the move starting.

This class is an **engine template** for drafts, not a registered playbook: it does not appear
in the sleeve registry and has no ``playbooks/`` spec of its own. A draft built on it carries
its own mechanism spec under ``candidates/<id>/spec.md`` and must earn promotion through
Module 10 like anything else.
"""

from __future__ import annotations

from tm.alpha.sleeves.base import (
    Condition,
    FalsifierSpec,
    Signal,
    Sleeve,
    Tier,
    check,
    spread_conditions,
)
from tm.features.features import FeatureSet
from tm.instruments import Instrument


class RsiReversion(Sleeve):
    name = "rsi_reversion_template"
    sleeve = "S2_mean_reversion"
    context_tf = "4h"
    setup_tf = "1h"
    trigger_tf = "15m"
    universe = ("M2K", "MCL", "M6E", "M6A", "MET", "BTI", "ETI", "MBT", "MES", "MGC")
    max_hold_minutes = 24 * 60
    atr_stop_multiple = 2.0

    # Wilder's classic 30/70 levels as the starting point. Changing any of these in a draft is
    # a new trial (rule H12) and raises that draft's Deflated Sharpe bar.
    ctx_rsi_low = 35.0
    ctx_rsi_high = 65.0
    ctx_efficiency_max = 0.40
    rsi_oversold = 30.0
    rsi_overbought = 70.0
    rsi_extreme_floor = 12.0
    rsi_extreme_ceiling = 88.0
    dev_atr_min = 0.75
    vol_rank_max = 0.85
    volume_rel_max = 1.80
    gap_atr_max = 1.5
    spread_ticks_max = 2.0

    def evaluate(
        self,
        instrument: Instrument,
        context: FeatureSet,
        setup: FeatureSet,
        trigger: FeatureSet,
    ) -> Signal:
        cs: list[Condition] = []

        # --- context permission (higher frame) ----------------------------
        # The higher frame's RSI must sit in the middle band: an RSI extreme up there means the
        # bigger timeframe is trending, and fading a setup-frame extreme inside a higher-frame
        # trend is catching a knife with a smaller knife.
        cs.append(check(context, name="higher-frame RSI not trending up", tier=Tier.CONTEXT,
                        feature_id="rsi_14", op="<=", threshold=self.ctx_rsi_high,
                        rationale="A high context RSI says the bigger frame is in an uptrend; "
                                  "a setup-frame extreme inside it is the trend, not noise."))
        cs.append(check(context, name="higher-frame RSI not trending down", tier=Tier.CONTEXT,
                        feature_id="rsi_14", op=">=", threshold=self.ctx_rsi_low,
                        rationale="Mirror of the above on the downside."))
        cs.append(check(context, name="path inefficient", tier=Tier.CONTEXT,
                        feature_id="efficiency_ratio", op="<=", threshold=self.ctx_efficiency_max,
                        rationale="An efficient path means the move is going somewhere."))
        cs.append(check(context, name="volatility not extreme", tier=Tier.CONTEXT,
                        feature_id="vol_regime", op="not in", threshold=("extreme", "unknown"),
                        rationale="Extreme volatility means price is discovering a level."))

        # --- direction candidate from the setup frame's Wilder RSI --------
        rsi = setup.get("rsi_14", None)
        side: str | None = None
        if isinstance(rsi, float) and rsi == rsi:
            if rsi <= self.rsi_oversold:
                side = "long"
            elif rsi >= self.rsi_overbought:
                side = "short"
        s = side or "long"
        sgn = 1.0 if s == "long" else -1.0

        # --- setup (signal frame) -----------------------------------------
        cs.append(check(setup, name="Wilder RSI at an extreme", tier=Tier.SETUP,
                        feature_id="rsi_14",
                        op="<=" if s == "long" else ">=",
                        threshold=self.rsi_oversold if s == "long" else self.rsi_overbought,
                        rationale="The signal: Wilder's RSI says the setup frame is stretched."))
        cs.append(check(setup, name="not beyond exhaustion", tier=Tier.SETUP,
                        feature_id="rsi_14",
                        op=">=" if s == "long" else "<=",
                        threshold=self.rsi_extreme_floor if s == "long" else self.rsi_extreme_ceiling,
                        rationale="An RSI this far gone is more likely information than inventory."))
        cs.append(check(setup, name="price confirms the stretch", tier=Tier.SETUP,
                        feature_id="dev_atr",
                        op="<=" if s == "long" else ">=",
                        threshold=-self.dev_atr_min if s == "long" else self.dev_atr_min,
                        rationale="The indicator must agree with actual price displacement; an "
                                  "RSI extreme with price at its anchor is divergence noise."))
        cs.append(check(setup, name="volatility NOT expanding", tier=Tier.SETUP,
                        feature_id="vol_pct_rank", op="<=", threshold=self.vol_rank_max,
                        rationale="MECHANISM: expanding vol means the move is informational, "
                                  "and informational moves do not revert."))
        cs.append(check(setup, name="participation NOT rising", tier=Tier.SETUP,
                        feature_id="volume_rel", op="<=", threshold=self.volume_rel_max,
                        rationale="MECHANISM: rising volume means real demand, not exhaustion."))

        # --- trigger (timing frame) ----------------------------------------
        cs.append(check(trigger, name="no violent gap", tier=Tier.TRIGGER,
                        feature_id="gap_atr", op="abs<=", threshold=self.gap_atr_max,
                        rationale="A gap into the level changes what is being faded."))
        cs.extend(spread_conditions(instrument, trigger, max_ticks=self.spread_ticks_max))

        conditions = tuple(cs)
        fired = side is not None and all(c.passed for c in conditions)

        # --- levels, all computed -------------------------------------------
        entry = stop = target = atr = None
        try:
            entry = instrument.round_to_tick(setup.num("close"))
            atr = setup.num("atr_14")
            raw_stop = entry - sgn * self.atr_stop_multiple * atr
            stop = instrument.round_to_tick(raw_stop, direction="down" if s == "long" else "up")
            # The mechanism says exhaustion reverts toward the anchor; the anchor is the target,
            # not a number chosen to make the R look good (pitfall P-011).
            target = instrument.round_to_tick(setup.num("anchor_ewma"))
        except (KeyError, ValueError):
            fired = False

        if fired and target is not None and entry is not None:
            if (s == "long" and target <= entry) or (s == "short" and target >= entry):
                fired = False

        fals_level = self.rsi_extreme_floor if s == "long" else self.rsi_extreme_ceiling
        return Signal(
            playbook=self.name,
            sleeve=self.sleeve,
            symbol=instrument.symbol,
            side=side,
            fired=fired,
            conditions=conditions,
            entry=entry,
            stop=stop,
            target=target,
            atr=atr,
            max_hold_minutes=self.max_hold_minutes,
            trail_rule="none until +1R, then 1.0 x ATR",
            trail_atr=1.0,
            trail_activate_r=1.0,
            falsifier=FalsifierSpec(
                observable="rsi_14",
                op="<=" if s == "long" else ">=",
                level=fals_level,
                horizon_minutes=self.max_hold_minutes,
                secondary_observable="vol_pct_rank", secondary_op=">=", secondary_level=0.90,
                description=(
                    "the RSI pushed past the exhaustion bound AND volatility expanded, which "
                    "together say the extreme was the start of an informational move rather "
                    "than inventory exhaustion. Either alone is a losing trade with a correct "
                    "thesis, not a refutation."
                ),
            ),
            falsifier_observable="rsi_14",
            falsifier_level=fals_level,
            falsifier_rule=(
                f"wrong if rsi_14 pushes beyond {fals_level:g} while vol_pct_rank rises above "
                f"0.90 within {self.max_hold_minutes // 60} hours"
            ),
            notes=(
                "Expect the mean-reversion shape: decent hit rate, left tail several times the "
                "average win. The win rate is not evidence (pitfall P-039).",
            ),
        )
