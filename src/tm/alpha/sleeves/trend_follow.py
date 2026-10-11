"""S1 — Vol-scaled trend follow. Implements ``playbooks/s1_trend_follow.md``.

Note the structural difference from S2, and that it is deliberate: this sleeve has **no fixed
target**. The right tail is where its entire expectancy lives, and a fixed target truncates it.
The chandelier trail is the exit. That difference is why the two sleeves diversify each other
rather than duplicating.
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

PLAYBOOK = "s1_trend_follow"


class TrendFollow(Sleeve):
    name = PLAYBOOK
    sleeve = "S1_trend"
    context_tf = "1d"
    setup_tf = "4h"
    trigger_tf = "1h"
    # Crypto and FX only: a daily-ATR stop needs ~5x the equity per contract that S2 needs, so
    # MES and the commodity micros are out of reach at reference equity. See the playbook's
    # section 2 and the doctrine entry of 2026-10-11.
    universe = ("MET", "ETI", "BTI", "M6A", "M6E", "BTC", "ETH")
    max_hold_minutes = 15 * 24 * 60
    atr_stop_multiple = 2.5

    ctx_spread_min = 0.75
    ctx_efficiency_min = 0.35
    tsmom_trigger = 0.50
    donchian_exhausted = 0.97
    dev_atr_max = 4.0
    gap_atr_max = 2.0
    spread_ticks_max = 2.0
    trail_atr_multiple = 3.0

    def evaluate(
        self,
        instrument: Instrument,
        context: FeatureSet,
        setup: FeatureSet,
        trigger: FeatureSet,
    ) -> Signal:
        cs: list[Condition] = []

        # --- direction from the context tier ----------------------------
        # Unlike S2, the direction comes from the CONTEXT frame: a trend sleeve takes its
        # direction from the trend, and the setup tier only confirms there is distance left.
        ctx_trend = context.get("trend_state", None)
        side: str | None = None
        if ctx_trend == "up":
            side = "long"
        elif ctx_trend == "down":
            side = "short"
        s = side or "long"
        sgn = 1.0 if s == "long" else -1.0

        # --- 4.1 context permission (1d) --------------------------------
        cs.append(check(context, name="context is trending", tier=Tier.CONTEXT,
                        feature_id="trend_state", op="in", threshold=("up", "down"),
                        rationale="No adjustment in progress means nothing to ride."))
        cs.append(check(context, name="separation is real", tier=Tier.CONTEXT,
                        feature_id="ema_spread_atr", op="abs>=", threshold=self.ctx_spread_min,
                        rationale="Below this the 'trend' is drift inside a range."))
        cs.append(check(context, name="path efficient", tier=Tier.CONTEXT,
                        feature_id="efficiency_ratio", op=">=", threshold=self.ctx_efficiency_min,
                        rationale="An inefficient path is chop, where this sleeve bleeds."))
        cs.append(check(context, name="volatility not extreme", tier=Tier.CONTEXT,
                        feature_id="vol_regime", op="not in", threshold=("extreme", "unknown"),
                        rationale="Extreme vol makes the stop distance uneconomic and lets gap "
                                  "risk dominate the position."))

        # --- 4.2 setup (4h) ---------------------------------------------
        cs.append(check(setup, name="vol-scaled momentum", tier=Tier.SETUP,
                        feature_id="tsmom_vol_scaled",
                        op=">=" if s == "long" else "<=",
                        threshold=self.tsmom_trigger if s == "long" else -self.tsmom_trigger,
                        rationale="Vol-scaled so a move in MES and a move in MBT are comparable "
                                  "(pitfall P-003)."))
        cs.append(check(setup, name="aligned with context", tier=Tier.SETUP,
                        feature_id="ema_spread_atr",
                        op=">" if s == "long" else "<", threshold=0.0,
                        rationale="The setup frame must agree with the frame granting permission."))
        cs.append(check(setup, name="not already exhausted", tier=Tier.SETUP,
                        feature_id="donchian_pos",
                        op="<=" if s == "long" else ">=",
                        threshold=self.donchian_exhausted if s == "long" else 1.0 - self.donchian_exhausted,
                        rationale="Trend following is not buying at any price in an uptrend."))
        cs.append(check(setup, name="not the last third", tier=Tier.SETUP,
                        feature_id="dev_atr",
                        op="<=" if s == "long" else ">=",
                        threshold=self.dev_atr_max if s == "long" else -self.dev_atr_max,
                        rationale="Entering a completed adjustment pays the exit, not the entry."))

        # --- 4.3 trigger (1h) -------------------------------------------
        cs.append(check(trigger, name="no exhaustion gap", tier=Tier.TRIGGER,
                        feature_id="gap_atr", op="abs<=", threshold=self.gap_atr_max,
                        rationale="A large gap is often the end of the move, not its middle."))
        cs.extend(spread_conditions(instrument, trigger, max_ticks=self.spread_ticks_max))

        conditions = tuple(cs)
        fired = side is not None and all(c.passed for c in conditions)

        entry = stop = atr = None
        try:
            entry = instrument.round_to_tick(trigger.num("close"))
            # Stop measured on the CONTEXT (daily) ATR, because the hold is multi-day. This is
            # the single line that drives the 5x capital requirement over S2.
            atr = context.num("atr_14")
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
            # No fixed target, deliberately: see the playbook's section 5. The trail is the exit.
            target=None,
            atr=atr,
            max_hold_minutes=self.max_hold_minutes,
            trail_rule=f"chandelier {self.trail_atr_multiple:g} x ATR(1d) from the extreme since entry, one way only",
            trail_atr=self.trail_atr_multiple,
            # A trend sleeve's trail IS its exit, so it is armed from entry -- and at 3.0xATR it
            # sits outside the 2.5xATR hard stop, so it only ever tightens. That is the opposite
            # of S2, where the trail is a profit-protection device that must not arm early.
            trail_activate_r=0.0,
            falsifier=FalsifierSpec(
                observable="efficiency_ratio", op="<=", level=0.25,
                horizon_minutes=self.max_hold_minutes,
                secondary_observable="ema_spread_atr", secondary_op="abs<=", secondary_level=0.40,
                description=(
                    "the path lost efficiency AND the trend separation collapsed, which "
                    "together say the adjustment has stopped. A drawdown inside an intact "
                    "trend is not a refutation -- it is what a 35-45% win rate looks like."
                ),
            ),
            falsifier_observable="efficiency_ratio",
            falsifier_level=0.25,
            falsifier_rule=(
                "wrong if trend_state on the 1d frame leaves up/down and efficiency_ratio drops "
                "below 0.25 within 15 days -- the adjustment has stopped"
            ),
            notes=(
                "Expect a 35-45% win rate with long flat periods. That is structural, not a "
                "malfunction, and the urge to switch it off peaks when expectancy is unchanged "
                "(pitfall P-038).",
                "No fixed target: the right tail carries the expectancy and a target truncates it.",
            ),
        )
