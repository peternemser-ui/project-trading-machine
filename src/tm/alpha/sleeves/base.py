"""Sleeve interface and the condition machinery.

Every entry rule in a playbook spec becomes a :class:`Condition` here — a named, computed test
with the feature it read, the value it saw and the threshold it compared against. Nothing is a
bare boolean.

The reason is the pipeline inspector: "why did this not fire?" has to be answerable down to the
specific number, otherwise the system is a black box to its own operator. A sleeve that returns
``False`` teaches nothing; a sleeve that returns *"setup failed: dev_atr was -0.82, needed
<= -1.50"* is legible.

It also makes the governance layer mechanical. A condition reading a feature with provenance is
a ``DATA-verified`` assumption. A condition that had to assume something is a ``CONVENTION``,
and under hard rule H1 that is a no-trade.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from tm.features.features import FeatureSet
from tm.instruments import Instrument


class Tier(StrEnum):
    """Which multi-timeframe tier a condition belongs to.

    The tiers are never collapsed: context can only *permit*, setup *forms* the signal, trigger
    *times* the entry.
    """

    CONTEXT = "context"
    SETUP = "setup"
    TRIGGER = "trigger"


Op = Literal["<=", ">=", "<", ">", "==", "!=", "in", "not in", "abs<=", "abs>="]


@dataclass(frozen=True, slots=True)
class Condition:
    """One computed entry test, with everything needed to explain its verdict."""

    name: str
    tier: Tier
    feature_id: str
    op: Op
    threshold: float | str | tuple[str, ...]
    observed: float | str | None
    passed: bool
    provenance: str
    rationale: str = ""

    @property
    def threshold_text(self) -> str:
        if isinstance(self.threshold, tuple):
            return "{" + ", ".join(self.threshold) + "}"
        if isinstance(self.threshold, float):
            return f"{self.threshold:g}"
        return str(self.threshold)

    @property
    def observed_text(self) -> str:
        if self.observed is None:
            return "unavailable"
        if isinstance(self.observed, str):
            return self.observed
        return f"{self.observed:.4g}"

    def explain(self) -> str:
        verb = "passed" if self.passed else "FAILED"
        return (
            f"{self.name} [{self.tier}] {verb}: {self.feature_id} was "
            f"{self.observed_text}, needed {self.op} {self.threshold_text}"
        )


def check(
    fs: FeatureSet,
    *,
    name: str,
    tier: Tier,
    feature_id: str,
    op: Op,
    threshold: float | str | tuple[str, ...],
    rationale: str = "",
) -> Condition:
    """Evaluate one condition against a feature set.

    A missing or NaN feature is a **failed** condition, never a passed one and never a skipped
    one. Treating unavailable data as satisfied is how a signal fires on an incomplete bar.
    """
    raw = fs.get(feature_id, None)
    observed: float | str | None
    if raw is None:
        observed, passed = None, False
    elif isinstance(raw, str):
        observed = raw
        if raw == "unknown":
            passed = False
        elif op == "==":
            passed = raw == threshold
        elif op == "!=":
            passed = raw != threshold
        elif op == "in":
            passed = raw in threshold  # type: ignore[operator]
        elif op == "not in":
            passed = raw not in threshold  # type: ignore[operator]
        else:
            raise ValueError(f"{name}: operator {op!r} cannot apply to the state value {raw!r}")
    else:
        v = float(raw)
        if v != v:  # NaN
            observed, passed = None, False
        else:
            observed = v
            t = float(threshold)  # type: ignore[arg-type]
            passed = {
                "<=": v <= t, ">=": v >= t, "<": v < t, ">": v > t,
                "==": v == t, "!=": v != t,
                "abs<=": abs(v) <= t, "abs>=": abs(v) >= t,
            }.get(op, None)  # type: ignore[arg-type]
            if passed is None:
                raise ValueError(f"{name}: operator {op!r} cannot apply to a numeric value")

    prov = fs.provenance[feature_id].tag() if feature_id in fs.provenance else "unavailable"
    return Condition(
        name=name, tier=tier, feature_id=feature_id, op=op, threshold=threshold,
        observed=observed, passed=passed, provenance=prov, rationale=rationale,
    )


def spread_conditions(
    instrument: Instrument,
    trigger: FeatureSet,
    *,
    max_ticks: float,
    quoted_spread_ticks: float | None = None,
) -> list[Condition]:
    """Resolve the spread test into conditions that actually mean something.

    The Corwin-Schultz estimator in ``features.py`` infers an effective spread from bar extremes.
    On volatile bars it conflates volatility with spread and reads an order of magnitude high --
    measured at 51.7 ticks on an MES bar whose true spread is 1 tick. Used as an **absolute**
    gate it is not a liquidity filter at all, it is a volatility filter wearing the wrong name,
    and it passes or fails essentially at random.

    So it is split in two:

    * **Absolute spread** uses the live quoted spread when one exists, and otherwise the
      calibrated ``typical_spread_ticks`` from the instrument registry. Before Phase 4 there is
      no quote, so this condition is checked against a *modelled* constant -- which is honest,
      and is recorded as such so the inspector can show it is not a live measurement.
    * **Relative liquidity stress** uses the C-S proxy the only way it is defensible: against
      its own recent distribution. A reading far above its own normal says *this bar* is
      unusually illiquid for this instrument, which is a real signal even when the absolute
      level is unusable.
    """
    out: list[Condition] = []

    live = quoted_spread_ticks is not None
    observed = quoted_spread_ticks if live else instrument.typical_spread_ticks
    out.append(
        Condition(
            name="spread acceptable" if live else "spread acceptable (modelled)",
            tier=Tier.TRIGGER,
            feature_id="quoted_spread_ticks" if live else "registry.typical_spread_ticks",
            op="<=",
            threshold=max_ticks,
            observed=observed,
            passed=observed <= max_ticks,
            provenance=(
                "live quote" if live
                else f"config/instruments.csv:{instrument.symbol}.typical_spread_ticks "
                     f"(MODELLED, not measured -- no live quote before Phase 4)"
            ),
            rationale=(
                "Crossing a wide spread gives back the edge."
                if live
                else "No live quote exists yet, so this is the registry's calibrated constant "
                     "rather than a measurement. It must be re-checked against real fills."
            ),
        )
    )

    # Relative stress: the C-S proxy against its own recent typical level.
    #
    # The multiple is deliberately loose. The Corwin-Schultz estimator is noisy bar to bar, so
    # a tight ratio rejects a third of all bars on noise alone rather than on illiquidity. The
    # honest calibration comes from real quoted spreads in Phase 4; until then this catches only
    # gross outliers, and that limitation is stated rather than hidden behind a tidy number.
    stress_multiple = 4.0
    proxy = trigger.get("spread_proxy_ticks", None)
    median = trigger.get("spread_proxy_median", None)
    if isinstance(proxy, float) and isinstance(median, float) and proxy == proxy and median == median and median > 0:
        ratio = proxy / median
        out.append(
            Condition(
                name="no liquidity stress",
                tier=Tier.TRIGGER,
                feature_id="spread_proxy_ticks / spread_proxy_median",
                op="<=",
                threshold=stress_multiple,
                observed=ratio,
                passed=ratio <= stress_multiple,
                provenance=trigger.provenance["spread_proxy_ticks"].tag()
                if "spread_proxy_ticks" in trigger.provenance else "unavailable",
                rationale="The Corwin-Schultz proxy used relatively, which is the only "
                          "defensible way to read it: this bar vs this instrument's own normal.",
            )
        )
    return out


@dataclass(frozen=True, slots=True)
class FalsifierSpec:
    """A pre-registered falsifier, structured so it can actually be adjudicated.

    The first version carried the falsifier as prose plus a bare level, and the simulator had to
    guess at it with an R-excursion proxy. That made the process label a disguised function of
    price -- which collapses Module 8's two channels into one and destroys the only low-noise
    signal the system has. A falsifier that cannot be evaluated against the feature set is not
    a falsifier.

    ``primary`` is the condition that refutes the thesis. ``secondary`` is an optional AND
    condition: S2's falsifier requires BOTH that the deviation extended further AND that
    volatility expanded, because the extension alone is just a losing trade whereas the pair
    says the move was informational.
    """

    observable: str
    op: str  # "abs>=" | ">=" | "<=" | ">" | "<"
    level: float
    horizon_minutes: int
    secondary_observable: str = ""
    secondary_op: str = ""
    secondary_level: float = 0.0
    description: str = ""

    def evaluate(self, values: dict[str, float]) -> bool | None:
        """Has the falsifier fired, given one bar's features? None if unmeasurable."""
        primary = _apply(values.get(self.observable), self.op, self.level)
        if primary is None:
            return None
        if not primary:
            return False
        if not self.secondary_observable:
            return True
        secondary = _apply(
            values.get(self.secondary_observable), self.secondary_op, self.secondary_level
        )
        if secondary is None:
            return None
        return bool(secondary)

    def describe(self) -> str:
        base = f"{self.observable} {self.op} {self.level:g}"
        if self.secondary_observable:
            base += f" AND {self.secondary_observable} {self.secondary_op} {self.secondary_level:g}"
        return f"wrong if {base} within {self.horizon_minutes / 60:.0f}h"


def _apply(v: float | str | None, op: str, level: float) -> bool | None:
    if v is None or isinstance(v, str):
        return None
    f = float(v)
    if f != f:
        return None
    return {
        "abs>=": abs(f) >= level, "abs<=": abs(f) <= level,
        ">=": f >= level, "<=": f <= level, ">": f > level, "<": f < level,
    }.get(op)


@dataclass(frozen=True, slots=True)
class Signal:
    """A sleeve's complete verdict, including every condition it evaluated.

    ``fired`` is only true when every condition in every tier passed. The conditions are
    retained whether it fired or not, because the ones that failed are the interesting ones.
    """

    playbook: str
    sleeve: str
    symbol: str
    side: str | None  # long | short | None
    fired: bool
    conditions: tuple[Condition, ...]
    #: Levels the sleeve computed, for the ticket. All from features, never estimated.
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    atr: float | None = None
    max_hold_minutes: int = 0
    trail_rule: str = ""
    #: ATR multiple for the trail, and the R-multiple at which it ACTIVATES. Structured rather
    #: than regex-parsed from the rule string: parsing "none until +1R, then 1.0 x ATR" found
    #: the 1.0 and missed the activation threshold, so the trail armed at entry. A 1.0xATR trail
    #: inside a 2.0xATR hard stop exits almost immediately, which turned 19 of 25 simulated
    #: trades into premature trail stops and zero into target hits.
    trail_atr: float | None = None
    trail_activate_r: float = 0.0
    falsifier: FalsifierSpec | None = None
    falsifier_observable: str = ""
    falsifier_level: float | None = None
    falsifier_rule: str = ""
    #: Assumptions the sleeve could not compute. Any entry here is a CONVENTION (rule H1).
    uncomputed_assumptions: tuple[str, ...] = field(default=())
    notes: tuple[str, ...] = field(default=())

    def failed(self) -> tuple[Condition, ...]:
        return tuple(c for c in self.conditions if not c.passed)

    def by_tier(self, tier: Tier) -> tuple[Condition, ...]:
        return tuple(c for c in self.conditions if c.tier is tier)

    def tier_passed(self, tier: Tier) -> bool:
        cs = self.by_tier(tier)
        return bool(cs) and all(c.passed for c in cs)

    @property
    def blocking_tier(self) -> Tier | None:
        """The earliest tier that failed. Context failing means permission was refused."""
        for t in (Tier.CONTEXT, Tier.SETUP, Tier.TRIGGER):
            if self.by_tier(t) and not self.tier_passed(t):
                return t
        return None

    def explain(self) -> str:
        if self.fired:
            return (
                f"{self.playbook} FIRED {self.side} on {self.symbol}: entry {self.entry:g}, "
                f"stop {self.stop:g}, target {self.target:g}"
                if self.target is not None
                else f"{self.playbook} FIRED {self.side} on {self.symbol}"
            )
        bt = self.blocking_tier
        if bt is None:
            return f"{self.playbook} did not fire on {self.symbol}: no direction candidate"
        fails = [c for c in self.by_tier(bt) if not c.passed]
        return (
            f"{self.playbook} did not fire on {self.symbol}: {bt} tier refused "
            f"({len(fails)} of {len(self.by_tier(bt))} conditions) — " + "; ".join(
                f"{c.feature_id} {c.observed_text} vs {c.op} {c.threshold_text}" for c in fails[:3]
            )
        )


class Sleeve(ABC):
    """A playbook's signal logic.

    Deterministic and LLM-free by construction. Given the same feature sets it must always
    produce the same signal, because the golden-replay test depends on it and because a
    non-deterministic signal cannot be backtested.
    """

    #: Must match a file in ``playbooks/<name>.md``.
    name: str = ""
    sleeve: str = ""
    #: Timeframes this sleeve reads, by tier.
    context_tf: str = "4h"
    setup_tf: str = "1h"
    trigger_tf: str = "5m"
    #: Instruments the playbook spec admits.
    universe: tuple[str, ...] = ()
    max_hold_minutes: int = 0
    atr_stop_multiple: float = 2.0

    @abstractmethod
    def evaluate(
        self,
        instrument: Instrument,
        context: FeatureSet,
        setup: FeatureSet,
        trigger: FeatureSet,
    ) -> Signal:
        """Evaluate the playbook against one instrument at one instant."""

    def admits(self, instrument: Instrument) -> bool:
        return not self.universe or instrument.symbol in self.universe

    def spec_path(self) -> str:
        return f"playbooks/{self.name}.md"
