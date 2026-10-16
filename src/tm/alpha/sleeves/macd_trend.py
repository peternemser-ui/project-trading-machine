"""TPL-B — dual-timeframe MACD challenger. A Design Center engine template.

Source: the AUTO TRADE STUDIO build package (2026-10-16), template TPL-B. **DRAFT /
UNVALIDATED.** This engine exists to be compared against the Donchian breakout baseline (TPL-A)
under the SAME universe, sizing, costs, stop and trail policy — a challenger is only
informative when everything but the signal is held constant.

The mechanism this engine expresses: the same consolidation-then-expansion claim as TPL-A, read
through momentum structure instead of price levels. The 1h MACD above zero says the medium
trend is up; above its signal line says momentum is currently accelerating rather than fading;
and a fresh 15m signal-line cross in that direction marks the expansion resuming. The zero-line
and signal-line requirements are deliberately SEPARATE conditions — the studio package requires
them distinguishable in the inspector, because they fail for different reasons (no trend vs
trend pausing).

This class is an **engine template** for drafts, not a registered playbook.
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


class MacdTrend(Sleeve):
    name = "macd_trend_template"
    sleeve = "S1_trend"
    # Same structure and risk policy as the TPL-A baseline, by design: the comparison is the
    # point. MACD spans are the feature layer's 12/26/9 on both frames (studio initial values).
    context_tf = "1h"
    setup_tf = "15m"
    trigger_tf = "15m"
    universe = ("MES", "M2K", "MCL", "M6E", "M6A", "MET")
    max_hold_minutes = 48 * 60
    atr_stop_multiple = 2.0

    trail_atr_multiple = 3.0
    spread_ticks_max = 2.0

    def evaluate(
        self,
        instrument: Instrument,
        context: FeatureSet,
        setup: FeatureSet,
        trigger: FeatureSet,
    ) -> Signal:
        cs: list[Condition] = []

        # --- direction from the context frame (1h MACD) -------------------
        macd = context.get("macd", None)
        hist = context.get("macd_hist", None)
        side: str | None = None
        if (isinstance(macd, float) and isinstance(hist, float)
                and macd == macd and hist == hist):
            if macd > 0.0 and hist > 0.0:
                side = "long"
            elif macd < 0.0 and hist < 0.0:
                side = "short"
        s = side or "long"
        sgn = 1.0 if s == "long" else -1.0

        # --- context permission (1h), zero line and signal line DISTINCT --
        cs.append(check(context, name="1h MACD on the trend side of zero", tier=Tier.CONTEXT,
                        feature_id="macd", op=">" if s == "long" else "<", threshold=0.0,
                        rationale="Zero-line test: the fast EMA is beyond the slow one on the "
                                  "last confirmed hourly bar — a medium trend exists at all."))
        cs.append(check(context, name="1h MACD beyond its signal line", tier=Tier.CONTEXT,
                        feature_id="macd_hist", op=">" if s == "long" else "<", threshold=0.0,
                        rationale="Signal-line test: momentum is currently accelerating, not "
                                  "fading. Kept separate from the zero-line test because the "
                                  "two fail for different reasons."))

        # --- setup (15m): entry-frame momentum aligned after the cross ----
        cs.append(check(setup, name="15m MACD aligned with direction", tier=Tier.SETUP,
                        feature_id="macd_hist", op=">" if s == "long" else "<", threshold=0.0,
                        rationale="After a genuine cross the entry frame's MACD sits beyond "
                                  "its signal; still on the wrong side means no cross happened."))

        # --- trigger (15m): the crossover transition itself ----------------
        cs.append(check(trigger, name="fresh 15m signal-line cross", tier=Tier.TRIGGER,
                        feature_id="macd_cross", op="==",
                        threshold="golden" if s == "long" else "death",
                        rationale="The cross must occur ON this completed bar — from at/below "
                                  "to above the signal (or the inverse). Momentum already "
                                  "crossed bars ago is chasing, not timing."))
        cs.extend(spread_conditions(instrument, trigger, max_ticks=self.spread_ticks_max))

        conditions = tuple(cs)
        fired = side is not None and all(c.passed for c in conditions)

        # --- levels, all computed — identical risk policy to TPL-A ---------
        entry = stop = atr = None
        try:
            entry = instrument.round_to_tick(trigger.num("close"))
            atr = trigger.num("atr_14")
            raw_stop = entry - sgn * self.atr_stop_multiple * atr
            stop = instrument.round_to_tick(raw_stop, direction="down" if s == "long" else "up")
        except (KeyError, ValueError):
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
            # No fixed target, same as the baseline. Opposing-MACD exits are a separately
            # identified variation (studio TPL-B), not a silent default.
            target=None,
            atr=atr,
            max_hold_minutes=self.max_hold_minutes,
            trail_rule=(
                f"chandelier {self.trail_atr_multiple:g} x ATR(15m, frozen at entry) from the "
                f"extreme since entry, one way only, never looser than the hard stop"
            ),
            trail_atr=self.trail_atr_multiple,
            trail_activate_r=0.0,
            falsifier=FalsifierSpec(
                observable="macd",
                op="<=" if s == "long" else ">=",
                level=0.0,
                horizon_minutes=self.max_hold_minutes,
                secondary_observable="macd_hist",
                secondary_op="<=" if s == "long" else ">=",
                secondary_level=0.0,
                description=(
                    "the entry frame's MACD lost BOTH the zero line and the signal line — the "
                    "momentum structure the entry was timed on no longer exists. A signal-line "
                    "wobble alone is a losing trade inside a correct read, not a refutation."
                ),
            ),
            falsifier_observable="macd",
            falsifier_level=0.0,
            falsifier_rule=(
                "wrong if the 15m MACD falls back through zero while below its signal line "
                f"(inverse for shorts) within {self.max_hold_minutes // 60}h — the momentum "
                "structure is gone"
            ),
            notes=(
                "DRAFT / UNVALIDATED (studio TPL-B). The challenger to the Donchian baseline "
                "under identical sizing, costs and protection; single-timeframe MACD is the "
                "control experiment.",
                "Zero-line and signal-line requirements are separate conditions on purpose; "
                "the inspector must show which one refused.",
            ),
        )
