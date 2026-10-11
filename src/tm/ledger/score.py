"""Calibration scoring. Module 8, the three channels.

The question this module answers is the one the whole system is built around: **does your stated
0.70 actually mean 70%?** Nothing else in the repository can answer it, and no amount of
reasoning substitutes for the measurement.

Three channels, scored separately, because PnL is a delayed, noisy and actively misleading
per-decision label (pitfall P-026):

1. **Process label (primary)** — did the pre-registered falsifier fire inside its horizon? Scores
   the *reasoning*, resolves in hours or days, low noise.
2. **Outcome label (secondary)** — realised R, MAE/MFE, slippage. **Aggregated only.**
3. **Counterfactual label** — shadow-tracked no-trades, so over-abstention is measurable.
   Without this channel a system that abstains on everything looks perfect.

The headline statistic is the Brier score, reported with a reliability curve and — the one that
matters most for this system's asymmetric loss function — the **miss-direction split**: *took a
bad trade* and *skipped a good one* tracked as separate error columns, never netted.

Below ``min_resolved_for_calibration`` resolved rows everything reports "insufficient sample"
rather than a number. Reading noise as signal is how a track record becomes fiction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime

from tm.config import risk_config
from tm.ledger import store
from tm.ledger.schemas import Action, ProcessLabel


def _f(raw: str | None) -> float | None:
    """Parse a ledger cell to float, treating blank as genuinely unknown."""
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _resolved_binary(row: dict[str, str]) -> int | None:
    """Was the trade thesis correct? 1 yes, 0 no, None not yet resolved.

    ``probability`` always means **the probability that the trade thesis is correct** — never
    "the probability the decision was right". The two differ on abstentions and conflating them
    makes the whole calibration curve meaningless.

    Resolution therefore comes from two sources:

    * **Taken trades** — the process label. ``confirmed`` means the thesis's named observable
      behaved as required; ``refuted`` means the pre-registered falsifier fired.
    * **Abstentions** — the shadow-tracked counterfactual. A positive counterfactual R means the
      thesis *was* correct and we skipped it, so the forecast is scored against ``1``.

    Scoring only the taken trades would make the calibration curve a measurement of the
    decisions we chose to act on — a selection effect on the calibration itself, and the exact
    invisible failure the counterfactual channel exists to prevent (pitfall P-025). An
    over-abstaining system would show a flawless curve precisely because it never acted.
    """
    label = (row.get("process_label") or "").strip()
    if label == ProcessLabel.CONFIRMED:
        return 1
    if label == ProcessLabel.REFUTED:
        return 0
    if label == ProcessLabel.UNADJUDICABLE:
        # The observable turned out not to be measurable. Not a hit, not a miss: excluded, and
        # visible as such rather than silently scored as a loss.
        return None

    action = (row.get("action") or "").strip()
    if action in (Action.NO_TRADE, Action.GATE_BLOCKED):
        cf = _f(row.get("counterfactual_r"))
        if cf is not None:
            return 1 if cf > 0 else 0
    return None


# ---------------------------------------------------------------------------
# Brier, log loss, reliability.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReliabilityBin:
    """One probability band and what actually happened in it."""

    lo: float
    hi: float
    n: int
    mean_predicted: float
    observed_rate: float

    @property
    def label(self) -> str:
        return f"{self.lo:.1f}-{self.hi:.1f}"

    @property
    def gap(self) -> float:
        """Observed minus predicted. Positive means under-confident."""
        return self.observed_rate - self.mean_predicted


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    """Everything needed to say whether stated probabilities mean anything."""

    n_total: int
    n_resolved: int
    n_unresolved: int
    sufficient: bool
    min_required: int

    brier: float | None
    log_loss: float | None
    base_rate: float | None
    mean_probability: float | None
    #: Brier of always predicting the base rate. The bar any forecast must beat.
    brier_reference: float | None
    #: 1 - brier/brier_reference. Positive means the forecasts add information.
    skill_score: float | None
    calibration_slope: float | None
    calibration_intercept: float | None
    bins: tuple[ReliabilityBin, ...] = ()

    @property
    def verdict(self) -> str:
        if not self.sufficient:
            return f"insufficient sample ({self.n_resolved} of {self.min_required} resolved)"
        if self.skill_score is None:
            return "unmeasurable"
        if self.skill_score <= 0:
            return "no skill: the forecasts do not beat the base rate"
        if self.calibration_slope is None:
            return (
                f"skill score {self.skill_score:+.3f}; calibration slope not estimable "
                f"because the stated probabilities do not span enough range"
            )
        if 0.9 <= self.calibration_slope <= 1.1:
            return "well calibrated"
        if self.calibration_slope < 0.9:
            return "over-confident: stated probabilities are too extreme"
        return "under-confident: stated probabilities are too timid"


def calibration(
    rows: list[dict[str, str]] | None = None,
    *,
    playbook: str | None = None,
    seat: str | None = None,
    n_bins: int = 10,
) -> CalibrationReport:
    """Score stated probabilities against realised process labels."""
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    if playbook:
        rows = [r for r in rows if r.get("playbook") == playbook]
    if seat:
        rows = [r for r in rows if (r.get("probability_source") or "") == seat]

    min_required = int(risk_config()["validation"]["min_resolved_for_calibration"])

    pairs: list[tuple[float, int]] = []
    n_unresolved = 0
    for r in rows:
        p = _f(r.get("probability"))
        if p is None:
            continue
        y = _resolved_binary(r)
        if y is None:
            n_unresolved += 1
            continue
        pairs.append((min(max(p, 0.0), 1.0), y))

    n_resolved = len(pairs)
    if n_resolved < min_required:
        return CalibrationReport(
            n_total=len(rows), n_resolved=n_resolved, n_unresolved=n_unresolved,
            sufficient=False, min_required=min_required,
            brier=None, log_loss=None, base_rate=None, mean_probability=None,
            brier_reference=None, skill_score=None,
            calibration_slope=None, calibration_intercept=None,
        )

    ps = [p for p, _ in pairs]
    ys = [y for _, y in pairs]
    base = sum(ys) / n_resolved
    brier = sum((p - y) ** 2 for p, y in pairs) / n_resolved
    # Clipped so a confident miss is a large finite penalty rather than infinity.
    eps = 1e-12
    ll = -sum(
        y * math.log(max(p, eps)) + (1 - y) * math.log(max(1.0 - p, eps)) for p, y in pairs
    ) / n_resolved
    brier_ref = base * (1.0 - base)
    skill = (1.0 - brier / brier_ref) if brier_ref > 0 else None

    slope, intercept = _calibration_line(ps, ys)

    # Reliability bins. Empty bands are dropped rather than plotted as zero: a band with no
    # observations is unknown, not 0% observed.
    bins: list[ReliabilityBin] = []
    width = 1.0 / n_bins
    for i in range(n_bins):
        lo, hi = i * width, (i + 1) * width
        sel = [
            (p, y) for p, y in pairs if (p >= lo and (p < hi or (i == n_bins - 1 and p <= hi)))
        ]
        if not sel:
            continue
        bins.append(
            ReliabilityBin(
                lo=lo, hi=hi, n=len(sel),
                mean_predicted=sum(p for p, _ in sel) / len(sel),
                observed_rate=sum(y for _, y in sel) / len(sel),
            )
        )

    return CalibrationReport(
        n_total=len(rows), n_resolved=n_resolved, n_unresolved=n_unresolved,
        sufficient=True, min_required=min_required,
        brier=brier, log_loss=ll, base_rate=base,
        mean_probability=sum(ps) / n_resolved,
        brier_reference=brier_ref, skill_score=skill,
        calibration_slope=slope, calibration_intercept=intercept,
        bins=tuple(bins),
    )


#: Minimum standard deviation of the forecasts before a calibration slope is estimable.
#:
#: The slope is cov(p, y) / var(p). As the forecasts cluster, var(p) goes to zero and the slope
#: explodes: a set of probabilities spanning only 0.95-0.98 produced a slope of 33, which is
#: arithmetically correct and completely meaningless -- and would have been reported as
#: "under-confident: too timid". Guarding only against var(p) == 0 is not enough.
MIN_PROBABILITY_SPREAD = 0.05


def _calibration_line(ps: list[float], ys: list[int]) -> tuple[float | None, float | None]:
    """Least-squares fit of outcome on predicted probability.

    Slope 1 with intercept 0 is perfect calibration. Slope below 1 means the forecasts are too
    extreme (over-confident); above 1 means too timid.

    Returns ``(None, None)`` when the forecasts do not span enough range to support a slope.
    A system that always says 0.70 cannot be told apart from one that is perfectly calibrated
    at 0.70, and inventing a number for it would be worse than admitting that.
    """
    n = len(ps)
    if n < 3:
        return None, None
    mx = sum(ps) / n
    my = sum(ys) / n
    sxx = sum((p - mx) ** 2 for p in ps)
    sd = (sxx / n) ** 0.5
    if sd < MIN_PROBABILITY_SPREAD:
        return None, None
    sxy = sum((p - mx) * (y - my) for p, y in zip(ps, ys, strict=True))
    slope = sxy / sxx
    return slope, my - slope * mx


# ---------------------------------------------------------------------------
# Miss direction. The channel this system's loss function makes essential.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MissDirection:
    """Two error channels, never netted against each other.

    The asymmetric loss function tolerates the second and not the first, but **over-abstention
    is still a real error** (pitfall P-025). Netting them would hide exactly the failure mode
    that fails invisibly.
    """

    took_bad_trade: int
    skipped_good_trade: int
    correct_trade: int
    correct_abstention: int
    unresolved: int

    @property
    def n_scored(self) -> int:
        return (
            self.took_bad_trade + self.skipped_good_trade
            + self.correct_trade + self.correct_abstention
        )

    @property
    def entry_error_rate(self) -> float | None:
        d = self.took_bad_trade + self.correct_trade
        return self.took_bad_trade / d if d else None

    @property
    def abstention_error_rate(self) -> float | None:
        d = self.skipped_good_trade + self.correct_abstention
        return self.skipped_good_trade / d if d else None

    def reading(self) -> str:
        e, a = self.entry_error_rate, self.abstention_error_rate
        if e is None and a is None:
            return "nothing scored yet"
        if e is None:
            return f"no trades taken; {a:.0%} of abstentions missed a good trade"
        if a is None:
            return f"{e:.0%} of trades taken were bad; no abstentions scored"
        if e > a:
            return (
                f"errors concentrated on the ENTRY side ({e:.0%} vs {a:.0%}): "
                f"a probability floor on the affirmative side is indicated"
            )
        if a > e:
            return (
                f"errors concentrated on the ABSTENTION side ({a:.0%} vs {e:.0%}): "
                f"the chain is filtering out good trades"
            )
        return f"errors balanced ({e:.0%} entry, {a:.0%} abstention)"


def miss_direction(rows: list[dict[str, str]] | None = None) -> MissDirection:
    """Split errors by direction.

    A trade is bad if its falsifier fired (process label refuted). An abstention skipped a good
    trade if its shadow-tracked counterfactual R came out positive — which is why every no-trade
    is logged with a hypothetical ticket.
    """
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    took_bad = skipped_good = ok_trade = ok_abstain = unresolved = 0

    for r in rows:
        action = (r.get("action") or "").strip()
        if action == Action.TRADE:
            y = _resolved_binary(r)
            if y is None:
                unresolved += 1
            elif y == 0:
                took_bad += 1
            else:
                ok_trade += 1
        elif action in (Action.NO_TRADE, Action.GATE_BLOCKED):
            cf = _f(r.get("counterfactual_r"))
            if cf is None:
                unresolved += 1
            elif cf > 0:
                skipped_good += 1
            else:
                ok_abstain += 1

    return MissDirection(
        took_bad_trade=took_bad,
        skipped_good_trade=skipped_good,
        correct_trade=ok_trade,
        correct_abstention=ok_abstain,
        unresolved=unresolved,
    )


# ---------------------------------------------------------------------------
# Gate wall. Reading this weekly is how you discover your universe is wrong.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GateCount:
    gate: str
    count: int

    @property
    def is_hard_stop(self) -> bool:
        return self.gate in {
            "instrument_not_in_registry", "spec_not_verified", "venue_halted",
            "restricted_list", "watchdog_not_alive", "crypto_permission_missing",
        }


def gate_wall(rows: list[dict[str, str]] | None = None) -> list[GateCount]:
    """Which gates fired and how often, descending.

    Gate-firing frequency is itself data. A gate that fires constantly means the universe or the
    mandate is wrong, not that the gate is too strict.
    """
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    counts: dict[str, int] = {}
    for r in rows:
        raw = (r.get("gates_fired") or "").strip()
        if not raw:
            continue
        for g in raw.split(";"):
            g = g.strip()
            if g:
                counts[g] = counts.get(g, 0) + 1
    return [GateCount(g, c) for g, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


# ---------------------------------------------------------------------------
# Outcome aggregates. Never per-decision.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OutcomeAggregate:
    n: int
    total_r: float
    mean_r: float
    median_r: float
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    expectancy_r: float
    profit_factor: float | None
    max_drawdown_r: float
    best_r: float
    worst_r: float
    equity_r: tuple[float, ...] = field(default=())
    slippage_mean_ticks: float | None = None

    @property
    def reading(self) -> str:
        if self.n == 0:
            return "no resolved trades"
        # The dangerous shape is a high hit rate with a long left tail. Whether expectancy
        # happens to be positive is beside the point -- a 78% win rate with NEGATIVE
        # expectancy is the trap at its worst, and the original condition excluded exactly
        # that case.
        skew_note = ""
        if self.win_rate > 0.6 and self.avg_win_r > 0 and self.avg_loss_r < -2 * self.avg_win_r:
            severity = (
                "and expectancy is already negative"
                if self.expectancy_r <= 0
                else "and expectancy depends on that tail staying short"
            )
            skew_note = (
                f" — high hit rate with a long left tail {severity}; see pitfall P-039"
            )
        return (
            f"{self.n} trades, expectancy {self.expectancy_r:+.3f}R, "
            f"win rate {self.win_rate:.0%}, max drawdown {self.max_drawdown_r:.2f}R{skew_note}"
        )


def outcomes(rows: list[dict[str, str]] | None = None) -> OutcomeAggregate:
    """Aggregate realised R. Deliberately offers no per-decision accessor (P-026)."""
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    rs: list[float] = []
    slips: list[float] = []
    for r in rows:
        if (r.get("action") or "").strip() != Action.TRADE:
            continue
        v = _f(r.get("outcome_r"))
        if v is not None:
            rs.append(v)
        s = _f(r.get("slippage_vs_model_ticks"))
        if s is not None:
            slips.append(s)

    n = len(rs)
    if n == 0:
        return OutcomeAggregate(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None, 0.0, 0.0, 0.0)

    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    srt = sorted(rs)
    median = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2

    equity, cum, peak, mdd = [], 0.0, 0.0, 0.0
    for x in rs:
        cum += x
        equity.append(cum)
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)

    gross_loss = -sum(losses)
    return OutcomeAggregate(
        n=n,
        total_r=sum(rs),
        mean_r=sum(rs) / n,
        median_r=median,
        win_rate=len(wins) / n,
        avg_win_r=(sum(wins) / len(wins)) if wins else 0.0,
        avg_loss_r=(sum(losses) / len(losses)) if losses else 0.0,
        expectancy_r=sum(rs) / n,
        profit_factor=(sum(wins) / gross_loss) if gross_loss > 0 else None,
        max_drawdown_r=mdd,
        best_r=max(rs),
        worst_r=min(rs),
        equity_r=tuple(equity),
        slippage_mean_ticks=(sum(slips) / len(slips)) if slips else None,
    )


# ---------------------------------------------------------------------------
# Chase report: what is owed a label. Without this the ledger never gets filled.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChaseItem:
    decision_id: str
    symbol: str
    playbook: str
    action: str
    falsifier_observable: str
    falsifier_horizon_utc: str
    overdue_hours: float | None
    kind: str  # unresolved_falsifier | unresolved_counterfactual


def chase(rows: list[dict[str, str]] | None = None, *, now: datetime | None = None) -> list[ChaseItem]:
    """Decisions still owed a label, most overdue first."""
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    t = (now or datetime.now(UTC)).astimezone(UTC)
    out: list[ChaseItem] = []

    for r in rows:
        action = (r.get("action") or "").strip()
        did = r.get("decision_id") or ""
        if not did:
            continue

        if action == Action.TRADE and _resolved_binary(r) is None:
            kind = "unresolved_falsifier"
        elif action in (Action.NO_TRADE, Action.GATE_BLOCKED) and _f(r.get("counterfactual_r")) is None:
            kind = "unresolved_counterfactual"
        else:
            continue

        horizon = (r.get("falsifier_horizon_utc") or "").strip()
        overdue = None
        if horizon:
            try:
                h = datetime.fromisoformat(horizon.replace("Z", "+00:00"))
                overdue = (t - h).total_seconds() / 3600.0
            except ValueError:
                overdue = None

        out.append(
            ChaseItem(
                decision_id=did,
                symbol=r.get("symbol") or "",
                playbook=r.get("playbook") or "",
                action=action,
                falsifier_observable=r.get("falsifier_observable") or "",
                falsifier_horizon_utc=horizon,
                overdue_hours=overdue,
                kind=kind,
            )
        )

    return sorted(out, key=lambda c: (-(c.overdue_hours or -1e9), c.decision_id))


# ---------------------------------------------------------------------------
# Decision-form and assumption-tag distributions. The abstention profile.
# ---------------------------------------------------------------------------


def ruling_mix(rows: list[dict[str, str]] | None = None) -> dict[str, int]:
    """Distribution of S2 tradeability rulings.

    A high ``not_tradeable`` share is expected and is not a malfunction. A high
    ``close_with_fix`` share is a symptom that the chain is rationalising.
    """
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    out: dict[str, int] = {}
    for r in rows:
        k = (r.get("s2_tradeability") or "").strip() or "unrecorded"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def action_mix(rows: list[dict[str, str]] | None = None) -> dict[str, int]:
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    out: dict[str, int] = {}
    for r in rows:
        k = (r.get("action") or "").strip() or "unrecorded"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def abstention_rate(rows: list[dict[str, str]] | None = None) -> float | None:
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    if not rows:
        return None
    n_abstain = sum(
        1 for r in rows
        if (r.get("action") or "").strip() in (Action.NO_TRADE, Action.GATE_BLOCKED)
    )
    return n_abstain / len(rows)


def load_bearing_assumption_blocks(rows: list[dict[str, str]] | None = None) -> int:
    """How often hard rule H1 fired: a load-bearing CONVENTION or MODEL-DEFAULT."""
    rows = rows if rows is not None else store.read_rows("decisions.csv")
    return sum(
        1 for r in rows
        if (r.get("load_bearing_convention") or "").strip() == "true"
        or (r.get("load_bearing_model_default") or "").strip() == "true"
    )
