"""TPL-A — EMA-trend Donchian breakout with ATR risk. A Design Center engine template.

Source: the AUTO TRADE STUDIO build package (2026-10-16), template TPL-A, adapted to this
codebase's tier machinery. **DRAFT / UNVALIDATED**: building this engine does not approve it,
and no synthetic run counts as evidence. It earns promotion through Module 10 or it stays a
research candidate.

The mechanism this engine expresses: a multi-week positioning adjustment (the 1h EMA trend)
tends to proceed through intraday consolidation-then-expansion cycles. A completed 15m close
beyond the prior 20-bar extreme, *in the direction the higher frame already permits*, marks the
expansion phase beginning while counterparties who faded the consolidation are forced out. The
entry requires a TRANSITION into the breakout — the first completed close beyond the level —
not a level being continuously exceeded, so the engine cannot chase an extended move bar after
bar.

Per the studio package, ADX, VWAP and relative-volume filters are deliberately absent from this
baseline. Each is a separately-ablated experiment with identical costs and risk policy, not a
compulsory indicator; bolting them on before the baseline is measured spends trials on nothing.

This class is an **engine template** for drafts, not a registered playbook: it does not appear
in the sleeve registry and has no ``playbooks/`` spec of its own. A draft built on it carries
its own mechanism spec under ``candidates/<id>/spec.md``.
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


class DonchianBreakout(Sleeve):
    name = "donchian_breakout_template"
    sleeve = "S1_trend"
    # Direction from the 1h frame; entries timed on completed 15m closes. The 15m stop basis is
    # what makes this reachable across the diversified universe at reference equity (the 1d-ATR
    # trend sleeve reaches only crypto/FX — doctrine entry 2026-10-11).
    context_tf = "1h"
    setup_tf = "15m"
    trigger_tf = "15m"
    universe = ("MES", "M2K", "MCL", "M6E", "M6A", "MET")
    max_hold_minutes = 48 * 60
    #: Studio research seed: 2.0 x entry ATR hard stop. A test hypothesis, not a live default.
    atr_stop_multiple = 2.0

    #: Context: how far beyond the trend EMA (in ATRs) price must sit. 0 = any separation.
    ctx_dist_min = 0.0
    #: Context: minimum EMA slope in ATRs over the slope window. 0 = any positive slope.
    ctx_slope_min = 0.0
    #: Studio research seed: 3.0 x entry-ATR trail, frozen at entry, non-loosening.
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

        # --- direction from the context frame (1h EMA trend + slope) -----
        # Long permission requires BOTH price above the trend EMA and a positive slope; short
        # is the mirror. One without the other is drift, and drift grants no permission.
        dist = context.get("ema_trend_dist_atr", None)
        slope = context.get("ema_trend_slope_atr", None)
        side: str | None = None
        if isinstance(dist, float) and isinstance(slope, float) and dist == dist and slope == slope:
            if dist > self.ctx_dist_min and slope > self.ctx_slope_min:
                side = "long"
            elif dist < -self.ctx_dist_min and slope < -self.ctx_slope_min:
                side = "short"
        s = side or "long"
        sgn = 1.0 if s == "long" else -1.0

        # --- context permission (1h) -------------------------------------
        cs.append(check(context, name="price on the trend side of the EMA", tier=Tier.CONTEXT,
                        feature_id="ema_trend_dist_atr",
                        op=">" if s == "long" else "<",
                        threshold=self.ctx_dist_min if s == "long" else -self.ctx_dist_min,
                        rationale="The latest CONFIRMED 1h close relative to the trend EMA. "
                                  "Price on the wrong side means no directional permission."))
        cs.append(check(context, name="trend EMA slope agrees", tier=Tier.CONTEXT,
                        feature_id="ema_trend_slope_atr",
                        op=">" if s == "long" else "<",
                        threshold=self.ctx_slope_min if s == "long" else -self.ctx_slope_min,
                        rationale="Price above a falling EMA is a bounce, not a trend. The "
                                  "slope is measured over completed bars only."))

        # --- setup (15m): the breakout channel must exist -----------------
        cs.append(check(setup, name="prior 20-bar channel formed", tier=Tier.SETUP,
                        feature_id="donchian_upper_prev" if s == "long" else "donchian_lower_prev",
                        op=">", threshold=0.0,
                        rationale="The tested level comes only from PRECEDING completed bars; "
                                  "the entry bar is excluded from its own channel. Unavailable "
                                  "while warming up, and warming up is a refusal."))

        # --- trigger (15m): transition into the breakout ------------------
        cs.append(check(trigger, name="breakout transition on a completed close", tier=Tier.TRIGGER,
                        feature_id="donchian_break", op="==", threshold=s,
                        rationale="The FIRST completed 15m close beyond the prior-20-bar "
                                  "extreme, in the permitted direction. Continuous exceedance "
                                  "is not re-entry; a touch at exactly the level is not a break."))
        cs.extend(spread_conditions(instrument, trigger, max_ticks=self.spread_ticks_max))

        conditions = tuple(cs)
        fired = side is not None and all(c.passed for c in conditions)

        # --- levels, all computed -----------------------------------------
        entry = stop = atr = None
        try:
            entry = instrument.round_to_tick(trigger.num("close"))
            # Entry-frame (15m) ATR, frozen at entry: the studio seed is a 2.0x hard stop and a
            # 3.0x trail, both measured on the ATR the trade was entered with.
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
            # No fixed target: a breakout sleeve's expectancy lives in its right tail, and the
            # trail is the exit. Trend-invalidation exits are separately-identified variants,
            # not silent changes to this benchmark (studio TPL-A).
            target=None,
            atr=atr,
            max_hold_minutes=self.max_hold_minutes,
            trail_rule=(
                f"chandelier {self.trail_atr_multiple:g} x ATR(15m, frozen at entry) from the "
                f"extreme since entry, one way only, never looser than the hard stop"
            ),
            trail_atr=self.trail_atr_multiple,
            # Armed from entry: at 3.0x it starts outside the 2.0x hard stop, so it can only
            # ever tighten (the non-loosening floor the studio template requires).
            trail_activate_r=0.0,
            falsifier=FalsifierSpec(
                observable="donchian_pos",
                op="<=" if s == "long" else ">=",
                level=0.5,
                horizon_minutes=self.max_hold_minutes,
                secondary_observable="ema_trend_slope_atr",
                secondary_op="<=" if s == "long" else ">=",
                secondary_level=0.0,
                description=(
                    "price retraced to the middle of its channel AND the entry-frame trend "
                    "slope turned against the trade — the breakout failed to initiate a move. "
                    "A pullback that holds the channel edge with slope intact is noise inside "
                    "a correct read, not a refutation."
                ),
            ),
            falsifier_observable="donchian_pos",
            falsifier_level=0.5,
            falsifier_rule=(
                "wrong if donchian_pos retraces to mid-channel (0.5) while the 15m "
                "ema_trend_slope_atr is against the position within "
                f"{self.max_hold_minutes // 60}h — a failed breakout, not a pullback"
            ),
            notes=(
                "DRAFT / UNVALIDATED (studio TPL-A). No synthetic run is evidence; the "
                "five-year evaluation and Module 10 decide.",
                "ADX / VWAP / relative-volume filters are deliberately absent: each is a "
                "separate ablation experiment, not a compulsory indicator.",
                "One position per strategy/instrument, no pyramiding; opposite signals do not "
                "reverse a position (simulator enforces single position per instrument).",
            ),
        )
