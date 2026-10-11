"""S2 — Range fade. Implements ``playbooks/s2_range_fade.md``.

The spec is the authority; this file executes it. Every condition below maps to a numbered row
in section 4 of that document, and the two mechanism conditions (volatility not expanding,
participation not rising) are entry requirements rather than refinements — without them the
playbook is a knife-catcher rather than a liquidity provider.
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

PLAYBOOK = "s2_range_fade"


class RangeFade(Sleeve):
    name = PLAYBOOK
    sleeve = "S2_mean_reversion"
    context_tf = "4h"
    setup_tf = "1h"
    trigger_tf = "5m"
    universe = ("M2K", "MCL", "M6E", "M6A", "MET", "BTI", "ETI", "MBT", "MES", "MGC")
    max_hold_minutes = 24 * 60
    atr_stop_multiple = 2.0

    # Thresholds. Round numbers chosen before any data was examined; changing one is a new
    # trial (rule H12) and raises the Deflated Sharpe bar.
    ctx_spread_max = 0.75
    ctx_efficiency_max = 0.35
    dev_atr_trigger = 1.50
    zscore_trigger = 1.50
    donchian_edge = 0.15
    rsi_floor = 15.0
    rsi_ceiling = 85.0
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

        # --- 4.1 context permission (4h) --------------------------------
        # The context tier can only forbid, never command.
        cs.append(check(context, name="context is a range", tier=Tier.CONTEXT,
                        feature_id="trend_state", op="==", threshold="range",
                        rationale="A trending higher frame makes the range premise false."))
        cs.append(check(context, name="trend separation weak", tier=Tier.CONTEXT,
                        feature_id="ema_spread_atr", op="abs<=", threshold=self.ctx_spread_max,
                        rationale="Wide EMA separation is a trend wearing a range label."))
        cs.append(check(context, name="path inefficient", tier=Tier.CONTEXT,
                        feature_id="efficiency_ratio", op="<=", threshold=self.ctx_efficiency_max,
                        rationale="An efficient path means the move is going somewhere."))
        cs.append(check(context, name="volatility not extreme", tier=Tier.CONTEXT,
                        feature_id="vol_regime", op="not in", threshold=("extreme", "unknown"),
                        rationale="Extreme volatility means price is discovering a level."))

        # --- direction candidate ----------------------------------------
        # Derived from computed features only. If neither side qualifies there is no candidate,
        # and the setup conditions are still evaluated and reported so the inspector can show
        # how far away the nearest signal was.
        dev = setup.get("dev_atr", None)
        side: str | None = None
        if isinstance(dev, float) and dev == dev:
            if dev <= -self.dev_atr_trigger:
                side = "long"
            elif dev >= self.dev_atr_trigger:
                side = "short"

        # Evaluate against the candidate side; with no candidate, evaluate the long branch so
        # the failing numbers are still visible rather than the panel going blank.
        s = side or "long"
        sgn = 1.0 if s == "long" else -1.0

        # --- 4.2 setup (1h) ---------------------------------------------
        cs.append(check(setup, name="stretched from anchor", tier=Tier.SETUP,
                        feature_id="dev_atr",
                        op="<=" if s == "long" else ">=",
                        threshold=-self.dev_atr_trigger if s == "long" else self.dev_atr_trigger,
                        rationale="The deviation we are being paid to absorb."))
        cs.append(check(setup, name="z-score confirms", tier=Tier.SETUP,
                        feature_id="zscore",
                        op="<=" if s == "long" else ">=",
                        threshold=-self.zscore_trigger if s == "long" else self.zscore_trigger,
                        rationale="A second, differently-computed view of the same stretch."))
        cs.append(check(setup, name="at the channel edge", tier=Tier.SETUP,
                        feature_id="donchian_pos",
                        op="<=" if s == "long" else ">=",
                        threshold=self.donchian_edge if s == "long" else 1.0 - self.donchian_edge,
                        rationale="Where stop clusters sit, which is the flow we want."))
        cs.append(check(setup, name="not already exhausted", tier=Tier.SETUP,
                        feature_id="rsi_14",
                        op=">=" if s == "long" else "<=",
                        threshold=self.rsi_floor if s == "long" else self.rsi_ceiling,
                        rationale="A collapse this far gone is more likely information."))
        # The two mechanism conditions.
        cs.append(check(setup, name="volatility NOT expanding", tier=Tier.SETUP,
                        feature_id="vol_pct_rank", op="<=", threshold=self.vol_rank_max,
                        rationale="MECHANISM: expanding vol means the move is informational, "
                                  "and informational moves do not revert."))
        cs.append(check(setup, name="participation NOT rising", tier=Tier.SETUP,
                        feature_id="volume_rel", op="<=", threshold=self.volume_rel_max,
                        rationale="MECHANISM: rising volume means real demand, not a sweep."))

        # --- 4.3 trigger (5m) -------------------------------------------
        cs.append(check(trigger, name="no violent gap", tier=Tier.TRIGGER,
                        feature_id="gap_atr", op="abs<=", threshold=self.gap_atr_max,
                        rationale="A gap into the level changes what is being faded."))
        cs.extend(spread_conditions(instrument, trigger, max_ticks=self.spread_ticks_max))

        conditions = tuple(cs)
        fired = side is not None and all(c.passed for c in conditions)

        # --- levels, all computed ---------------------------------------
        entry = stop = target = atr = None
        falsifier_level = None
        try:
            entry = instrument.round_to_tick(setup.num("close"))
            atr = setup.num("atr_14")
            raw_stop = entry - sgn * self.atr_stop_multiple * atr
            stop = instrument.round_to_tick(raw_stop, direction="down" if s == "long" else "up")
            # Section 5: the target is where the mechanism says the move ends -- the deviation
            # closing -- not a number chosen to make the R look good (pitfall P-011).
            target = instrument.round_to_tick(setup.num("anchor_ewma"))
            falsifier_level = 2.5  # dev_atr extending beyond +/- 2.5, per section 5
        except (KeyError, ValueError):
            fired = False

        # A target on the wrong side of entry means the anchor has already been crossed: the
        # deviation is closing and there is nothing left to be paid for.
        if fired and target is not None and entry is not None:
            if (s == "long" and target <= entry) or (s == "short" and target >= entry):
                fired = False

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
            # Activates only past +1R, per the playbook's section 5. Arming it at entry puts a
            # 1.0xATR trail inside a 2.0xATR hard stop, which exits on noise.
            trail_activate_r=1.0,
            falsifier=FalsifierSpec(
                observable="dev_atr", op="abs>=", level=2.5,
                horizon_minutes=self.max_hold_minutes,
                secondary_observable="vol_pct_rank", secondary_op=">=", secondary_level=0.90,
                description=(
                    "the deviation extended further AND volatility expanded, which together "
                    "say the move was informational rather than inventory-driven. Either alone "
                    "is not a refutation: extension in calm conditions is simply a losing "
                    "trade with a correct thesis."
                ),
            ),
            falsifier_observable="dev_atr",
            falsifier_level=falsifier_level,
            falsifier_rule=(
                "wrong if dev_atr extends beyond +/-2.5 while vol_pct_rank rises above 0.90 "
                "within 24 hours -- that combination says the move was informational"
            ),
            notes=(
                "Expect a 60-70% win rate with a left tail several times the average win. "
                "The win rate is not evidence (pitfall P-039).",
            ),
        )
