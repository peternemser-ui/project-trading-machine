"""The decision pipeline. Candidate in, ruling out, every stage recorded.

This is the answer to "how are we going to trade", and it is deliberately built as a **trace**
rather than a function that returns a boolean. Eight stages run in a fixed order, each one
recording what it saw and what it decided, so the operator can read a decision backwards:

    1. universe      is this instrument in the mandate at all
    2. features      enough history, nothing NaN that matters
    3. signal        the playbook's conditions, every one with its number
    4. gates         the gate panel, computed before any reasoning
    5. sizing        the capital envelope, round down, zero means no
    6. ticket        assemble the four-part exit
    7. checkers      the five deterministic checkers
    8. ruling        S1-S4, assumption tags, the decision row

A stage that stops the pipeline records *why* and the remaining stages are marked `skipped`
rather than silently absent. "It didn't trade" is never the whole answer; the trace says which
stage refused and on what number.

The order matters and is not arbitrary. Gates run **before** sizing because a gated candidate
must not consume a sizing computation, and the decision form runs **last** because it records
what happened rather than deciding it. The not-tradeable screen precedes the already-in-price
screen for the reason the source system litigated twice: an ill-posed setup cannot be "already
priced", it is just ill-posed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from tm.alpha.sizing import PortfolioState, SizingResult, size_position
from tm.alpha.sleeves import Signal, Sleeve
from tm.alpha.sleeves.base import Tier
from tm.checkers import (
    CheckResult,
    CheckSuite,
    GateInputs,
    Ticket,
    check_decision,
    check_gates,
    check_ticket,
)
from tm.config import capital_envelope, risk_config
from tm.features.features import FeatureSet, unknown_features
from tm.instruments import Instrument
from tm.ledger import store
from tm.ledger.schemas import Action, AssumptionTag, S2Tradeability, Tier as LedgerTier


class StageStatus(StrEnum):
    PASS = "pass"
    STOP = "stop"  # this stage refused; nothing downstream ran
    SKIPPED = "skipped"  # an earlier stage stopped
    WARN = "warn"


@dataclass(frozen=True, slots=True)
class Stage:
    """One pipeline stage's outcome, in operator-readable form."""

    order: int
    key: str
    title: str
    status: StageStatus
    headline: str
    detail: tuple[str, ...] = field(default=())
    gate_names: tuple[str, ...] = field(default=())

    @property
    def stopped(self) -> bool:
        return self.status is StageStatus.STOP


@dataclass(frozen=True, slots=True)
class Assumption:
    """One premise the decision needs, tagged. Hard rule H1 reads these."""

    text: str
    tag: AssumptionTag
    provenance: str
    load_bearing: bool

    @property
    def blocks(self) -> bool:
        return self.load_bearing and self.tag in (
            AssumptionTag.CONVENTION, AssumptionTag.MODEL_DEFAULT
        )


@dataclass(frozen=True, slots=True)
class Trace:
    """The complete record of one candidate's journey through the pipeline."""

    decision_id: str
    ts_utc: datetime
    symbol: str
    playbook: str
    sleeve: str
    stages: tuple[Stage, ...]
    action: Action
    s2: S2Tradeability
    assumptions: tuple[Assumption, ...]
    probability: float | None
    signal: Signal | None = None
    sizing: SizingResult | None = None
    ticket: Ticket | None = None
    gate_result: CheckResult | None = None
    check_suite: CheckSuite | None = None
    row: dict[str, Any] = field(default_factory=dict)

    @property
    def traded(self) -> bool:
        return self.action is Action.TRADE

    @property
    def stopped_at(self) -> Stage | None:
        for s in self.stages:
            if s.stopped:
                return s
        return None

    def gate_names(self) -> str:
        names: dict[str, None] = {}
        for s in self.stages:
            for g in s.gate_names:
                names.setdefault(g, None)
        return ";".join(names)

    def explain(self) -> str:
        head = f"{self.symbol} / {self.playbook}: {self.action.value}"
        st = self.stopped_at
        if st:
            return f"{head} — stopped at stage {st.order} ({st.title}): {st.headline}"
        return f"{head} — {self.stages[-1].headline if self.stages else 'no stages ran'}"


def _stage(order: int, key: str, title: str) -> dict[str, Any]:
    return {"order": order, "key": key, "title": title}


STAGE_PLAN: tuple[tuple[str, str], ...] = (
    ("universe", "Universe and mandate"),
    ("features", "Feature availability"),
    ("signal", "Playbook signal"),
    ("gates", "Gate panel"),
    ("sizing", "Position sizing"),
    ("ticket", "Ticket assembly"),
    ("checkers", "Deterministic checkers"),
    ("ruling", "Decision form and ruling"),
)


def run(
    *,
    sleeve: Sleeve,
    instrument: Instrument,
    context: FeatureSet,
    setup: FeatureSet,
    trigger: FeatureSet,
    portfolio: PortfolioState,
    gate_inputs: GateInputs | None = None,
    now: datetime | None = None,
    decision_id: str | None = None,
    simulate: bool = False,
) -> Trace:
    """Run one candidate through the whole pipeline and return the trace.

    ``simulate=True`` downgrades the unverified-spec gate to a warning so the full pipeline can
    be inspected before IBKR is connected. Decisions produced that way are marked SIM-ONLY and
    must never be transmitted.
    """
    now = (now or datetime.now(UTC)).astimezone(UTC)
    did = decision_id or store.new_decision_id()
    env = capital_envelope()
    stages: list[Stage] = []
    assumptions: list[Assumption] = []

    signal: Signal | None = None
    sizing: SizingResult | None = None
    ticket: Ticket | None = None
    gate_result: CheckResult | None = None
    suite: CheckSuite | None = None
    action = Action.NO_TRADE
    s2 = S2Tradeability.NOT_TRADEABLE
    probability: float | None = None

    def skip_rest(from_order: int) -> None:
        for i, (key, title) in enumerate(STAGE_PLAN[from_order:], start=from_order + 1):
            stages.append(
                Stage(order=i, key=key, title=title, status=StageStatus.SKIPPED,
                      headline="not evaluated — an earlier stage refused")
            )

    def finish() -> Trace:
        row = _build_row(
            did=did, now=now, instrument=instrument, sleeve=sleeve, action=action, s2=s2,
            signal=signal, sizing=sizing, ticket=ticket, assumptions=tuple(assumptions),
            probability=probability, stages=tuple(stages), env_hash=env.config_hash,
        )
        return Trace(
            decision_id=did, ts_utc=now, symbol=instrument.symbol, playbook=sleeve.name,
            sleeve=sleeve.sleeve, stages=tuple(stages), action=action, s2=s2,
            assumptions=tuple(assumptions), probability=probability, signal=signal,
            sizing=sizing, ticket=ticket, gate_result=gate_result, check_suite=suite, row=row,
        )

    # --- 1. universe and mandate ----------------------------------------
    if not sleeve.admits(instrument):
        action = Action.GATE_BLOCKED
        stages.append(Stage(
            1, "universe", "Universe and mandate", StageStatus.STOP,
            f"{instrument.symbol} is not in this playbook's universe",
            detail=(
                f"The playbook spec admits {', '.join(sleeve.universe)}.",
                "Do not work instruments outside your area — a hard gate, not a preference.",
            ),
            gate_names=("instrument_not_in_playbook_universe",),
        ))
        skip_rest(1)
        return finish()
    stages.append(Stage(
        1, "universe", "Universe and mandate", StageStatus.PASS,
        f"{instrument.symbol} is in the {sleeve.name} universe",
        detail=(f"Cluster {instrument.cluster}; session model {instrument.session.value}.",),
    ))
    assumptions.append(Assumption(
        f"{instrument.symbol} is in the approved universe for {sleeve.name}",
        AssumptionTag.RULE_STATED, f"playbooks/{sleeve.name}.md section 2", load_bearing=True,
    ))

    # --- 2. feature availability ----------------------------------------
    # The signal is computed ONCE and reused by stage 3. The first version called
    # sleeve.evaluate here purely to learn which features the playbook reads, then called it
    # again at stage 3 -- doubling the cost of the most expensive step in the loop.
    signal = sleeve.evaluate(instrument, context, setup, trigger)
    missing = {
        "context": unknown_features(context),
        "setup": unknown_features(setup),
        "trigger": unknown_features(trigger),
    }
    # Only features the playbook actually reads matter; the rest can be NaN harmlessly.
    needed = {c.feature_id for c in signal.conditions}
    blocking_missing = sorted(
        f"{tier}.{f}" for tier, fs in missing.items() for f in fs if f in needed
    )
    if blocking_missing:
        action = Action.GATE_BLOCKED
        stages.append(Stage(
            2, "features", "Feature availability", StageStatus.STOP,
            f"{len(blocking_missing)} feature(s) the playbook reads are NaN or unknown",
            detail=tuple(blocking_missing[:8]) + (
                "A NaN feature must gate the decision, not propagate into sizing as a zero.",
            ),
            gate_names=("insufficient_history",),
        ))
        skip_rest(2)
        return finish()
    stages.append(Stage(
        2, "features", "Feature availability", StageStatus.PASS,
        "every feature the playbook reads is computed",
        detail=(
            f"Context {context.timeframe} @ {context.bar_ts:%Y-%m-%d %H:%M}Z, "
            f"setup {setup.timeframe} @ {setup.bar_ts:%Y-%m-%d %H:%M}Z, "
            f"trigger {trigger.timeframe} @ {trigger.bar_ts:%Y-%m-%d %H:%M}Z.",
            "All numerics come from features.py; nothing is estimated from a chart (H8).",
        ),
    ))

    # --- 3. signal -------------------------------------------------------
    # Already computed above; stage 2 needed it to know which features the playbook reads.
    # Computed here, not at stage 7. A gate-blocked or no-trade decision still needs a stated
    # probability or it cannot enter the calibration ledger -- which would silently break the
    # counterfactual channel and make over-abstention invisible again (pitfall P-025).
    probability = _probability_from_signal(signal)
    for c in signal.conditions:
        if c.passed:
            assumptions.append(Assumption(
                f"{c.name}: {c.feature_id} = {c.observed_text}",
                AssumptionTag.DATA_VERIFIED, c.provenance, load_bearing=True,
            ))
    for a in signal.uncomputed_assumptions:
        # Anything the sleeve could not compute is a CONVENTION, and under H1 that is a no-trade.
        assumptions.append(Assumption(a, AssumptionTag.CONVENTION, "uncomputed", load_bearing=True))

    if not signal.fired:
        action = Action.NO_TRADE
        bt = signal.blocking_tier
        fails = [c for c in signal.failed()]
        # S2 ruling: the not-tradeable screen runs BEFORE the already-in-price screen.
        s2 = S2Tradeability.NOT_TRADEABLE
        if bt is Tier.CONTEXT:
            headline = "context tier refused permission"
        elif signal.side is None:
            headline = "no direction candidate: the setup trigger was not reached"
        else:
            headline = f"{bt.value if bt else 'signal'} tier conditions not met"
        stages.append(Stage(
            3, "signal", "Playbook signal", StageStatus.STOP, headline,
            detail=tuple(c.explain() for c in fails[:6]),
            gate_names=(f"signal_{bt.value}_refused" if bt else "signal_no_candidate",),
        ))
        skip_rest(3)
        return finish()

    stages.append(Stage(
        3, "signal", "Playbook signal", StageStatus.PASS,
        f"{signal.side} signal, all {len(signal.conditions)} conditions passed",
        detail=(
            f"Entry {signal.entry:g}, stop {signal.stop:g}"
            + (f", target {signal.target:g}" if signal.target is not None else ", no fixed target")
            + f" (ATR {signal.atr:.4g}).",
        ) + signal.notes,
    ))
    s2 = S2Tradeability.TRADEABLE_AS_IS

    # --- 4. gate panel (before any sizing) ------------------------------
    # The gate panel is evaluated AS OF THE DECISION, which means the setup bar's timestamp --
    # not wall clock. Using wall clock made every historical candidate fail `market_closed`
    # whenever the inspector happened to be run outside trading hours, which is both wrong and
    # the kind of wrong that looks like the playbook being conservative.
    gi = gate_inputs or GateInputs(
        now=setup.bar_ts.to_pydatetime(), equity=portfolio.equity, open_risk=portfolio.open_risk,
        cluster_risk=dict(portfolio.cluster_risk), n_positions=portfolio.n_positions,
        cluster_positions=dict(portfolio.cluster_positions),
        deployed_margin=portfolio.deployed_margin,
        deployed_crypto_notional=portfolio.deployed_crypto_notional,
        free_margin=portfolio.free_margin,
        bars_available=int(setup.get("bars_available", 0) or 0),
        simulate=simulate,
    )
    gate_result = check_gates(instrument, gi)
    if not gate_result.transmits:
        action = Action.GATE_BLOCKED
        stages.append(Stage(
            4, "gates", "Gate panel", StageStatus.STOP,
            f"{len(gate_result.blocking())} gate(s) fired of {gate_result.checks_run} evaluated",
            detail=tuple(f.explain() for f in gate_result.blocking()[:6]),
            gate_names=tuple(f.field for f in gate_result.blocking()),
        ))
        skip_rest(4)
        return finish()
    stages.append(Stage(
        4, "gates", "Gate panel", StageStatus.PASS if gate_result.passed else StageStatus.WARN,
        f"gate panel clear ({gate_result.checks_run} checks)"
        + (f", {len(gate_result.findings)} warning(s)" if gate_result.findings else ""),
        detail=tuple(f.explain() for f in gate_result.findings[:4]),
    ))

    # --- 5. sizing -------------------------------------------------------
    cost = (
        instrument.round_trip_cost(notional=signal.entry * 1.0)
        if instrument.is_crypto_spot
        else instrument.round_trip_cost()
    )
    reward = (
        instrument.risk_per_contract(signal.entry, signal.target)
        if signal.target is not None
        else instrument.risk_per_contract(signal.entry, signal.stop) * 2.0
    )
    sizing = size_position(
        instrument, entry=signal.entry, stop=signal.stop, side=signal.side,
        portfolio=portfolio, expected_edge_currency=reward,
    )
    if not sizing.is_tradeable:
        action = Action.NO_TRADE if SizingRejectionIsEconomic(sizing) else Action.GATE_BLOCKED
        stages.append(Stage(
            5, "sizing", "Position sizing", StageStatus.STOP,
            sizing.explain(),
            detail=(
                f"Risk per contract {sizing.risk_per_contract:.2f} against a budget of "
                f"{portfolio.equity * env.risk_base_pct:.2f}.",
                str(sizing.detail.get("reason", "")),
            ),
            gate_names=tuple(r.value for r in sizing.rejections),
        ))
        skip_rest(5)
        return finish()
    stages.append(Stage(
        5, "sizing", "Position sizing", StageStatus.PASS, sizing.explain(),
        detail=(
            f"Rounded DOWN from {sizing.raw_size:.4f}; rounding up would breach the budget.",
            f"Deployment and heat caps checked independently of the risk basis.",
        ),
    ))

    # --- 6. ticket assembly ---------------------------------------------
    horizon = now + timedelta(minutes=signal.max_hold_minutes)
    ticket = Ticket(
        symbol=instrument.symbol, side=signal.side, entry_type="limit",
        entry_price=signal.entry, size=sizing.size, size_computed_raw=sizing.raw_size,
        stop_price=signal.stop, target_price=signal.target, trail_rule=signal.trail_rule,
        time_stop_utc=horizon, max_hold_minutes=signal.max_hold_minutes,
        falsifier_observable=signal.falsifier_observable,
        falsifier_level=signal.falsifier_level, falsifier_horizon_utc=horizon,
        risk_currency=sizing.risk_currency, risk_pct_portfolio=sizing.risk_pct_portfolio,
        tif="IOC" if instrument.is_crypto_spot else "GTC",
        contract_month="" if instrument.is_crypto_spot else _contract_month(instrument, now),
        modelled_cost_currency=cost * sizing.size,
        edge_to_cost_ratio=(reward / cost) if cost > 0 else None,
    )
    stages.append(Stage(
        6, "ticket", "Ticket assembly", StageStatus.PASS,
        f"{ticket.side} {ticket.size} {ticket.symbol} @ {ticket.entry_price:g} limit",
        detail=(
            f"1. Hard stop {ticket.stop_price:g}",
            f"2. {'Target ' + format(ticket.target_price, 'g') if ticket.target_price else 'Trail'}: {ticket.trail_rule or 'fixed target'}",
            f"3. Time stop {horizon:%Y-%m-%d %H:%M}Z ({signal.max_hold_minutes} min)",
            f"4. Falsifier: {signal.falsifier_rule}",
        ),
    ))

    # --- 7. the five checkers -------------------------------------------
    tk = check_ticket(ticket, instrument, portfolio_equity=portfolio.equity, now=now)
    draft_row = _build_row(
        did=did, now=now, instrument=instrument, sleeve=sleeve, action=Action.TRADE, s2=s2,
        signal=signal, sizing=sizing, ticket=ticket, assumptions=tuple(assumptions),
        probability=probability, stages=tuple(stages), env_hash=env.config_hash,
    )
    dc = check_decision(draft_row)
    suite = CheckSuite(results=(gate_result, tk, dc))
    if not suite.transmits:
        action = Action.GATE_BLOCKED
        stages.append(Stage(
            7, "checkers", "Deterministic checkers", StageStatus.STOP,
            f"blocked by {len(suite.blocking())} finding(s) of {suite.checks_run} checks",
            detail=tuple(f.explain() for f in suite.blocking()[:6]),
            gate_names=tuple(f"{f.rule}:{f.field}" for f in suite.blocking()),
        ))
        skip_rest(7)
        return finish()
    stages.append(Stage(
        7, "checkers", "Deterministic checkers",
        StageStatus.PASS if suite.verdict.value == "pass" else StageStatus.WARN,
        suite.summary(),
        detail=tuple(f.explain() for f in suite.all_findings()[:4]),
    ))

    # --- 8. ruling -------------------------------------------------------
    action = Action.TRADE
    blocking_assumptions = [a for a in assumptions if a.blocks]
    if blocking_assumptions:
        # H1: no trade, no weighing.
        action = Action.NO_TRADE
        stages.append(Stage(
            8, "ruling", "Decision form and ruling", StageStatus.STOP,
            f"H1: {len(blocking_assumptions)} load-bearing assumption(s) are not DATA-verified",
            detail=tuple(f"{a.tag}: {a.text}" for a in blocking_assumptions[:5]) + (
                "The rule is no trade, no weighing — not discount it.",
            ),
            gate_names=("h1_load_bearing_assumption",),
        ))
        return finish()

    stages.append(Stage(
        8, "ruling", "Decision form and ruling", StageStatus.PASS,
        f"TRADE: {ticket.side} {ticket.size} {instrument.symbol}, "
        f"risking {ticket.risk_currency:.2f} ({ticket.risk_pct_portfolio:.3%})",
        detail=(
            f"S1 provenance: instrument data. S2: {s2}. S4: probabilistic.",
            f"Stated probability {probability:.2f}, computed from the signal.",
            f"{len([a for a in assumptions if a.tag is AssumptionTag.DATA_VERIFIED])} "
            f"DATA-verified assumptions, 0 load-bearing conventions.",
        ),
    ))
    return finish()


def SizingRejectionIsEconomic(s: SizingResult) -> bool:  # noqa: N802
    """Whether a sizing refusal is an economic no-trade rather than a risk gate.

    A position too small to express is a no-trade; a breached heat cap is a gate. They are
    logged differently because the gate wall should not fill up with "too small to trade".
    """
    from tm.alpha.sizing import SizingRejection

    economic = {
        SizingRejection.ROUNDS_TO_ZERO,
        SizingRejection.CRYPTO_SPOT_MIN_ORDER,
        SizingRejection.EDGE_BELOW_COST_FLOOR,
        SizingRejection.STOP_TOO_TIGHT,
    }
    return all(r in economic for r in s.rejections)


def _contract_month(instrument: Instrument, now: datetime) -> str:
    """Nearest contract month from the roll rule. Approximate until reqContractDetails."""
    from tm.data.calendars import roll_months

    try:
        months = roll_months(instrument)
    except KeyError:
        return ""
    if not months:
        return ""
    y, m = now.year, now.month
    for _ in range(14):
        if m in months:
            return f"{y}{m:02d}"
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return ""


def _probability_from_signal(signal: Signal) -> float:
    """A computed prior for a FAST-tier systematic ticket.

    **This is a prior, not a calibrated probability, and it is designed to be wrong in a
    measurable way.** Its only job is to carry enough spread that the reliability curve can be
    read; the honest number arrives from the calibration ledger once a playbook has resolved
    decisions, and the curve is precisely what will show this prior is miscalibrated.

    Based on *margin*, not on a pass count. The first version returned 0.45 + 0.20 x
    fraction-passed, which for fired signals is always 0.65 and across all signals spans about
    0.02 of standard deviation -- below the floor a calibration slope needs, so the slope came
    back "not estimable" and the whole reliability panel was unreadable. Margin spreads the
    distribution because a condition that cleared its threshold by 3x is genuinely different
    evidence from one that scraped past it.
    """
    numeric = [
        c for c in signal.conditions
        if c.observed is not None and not isinstance(c.observed, str)
    ]
    if not numeric:
        return 0.50

    # Mean normalised margin across conditions, in [-1, 1]. Positive means comfortably clear.
    margins: list[float] = []
    for c in numeric:
        try:
            thr = float(c.threshold)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        obs = abs(float(c.observed)) if c.op.startswith("abs") else float(c.observed)
        scale = max(abs(thr), 1e-6)
        if c.op in ("<=", "<", "abs<="):
            m = (thr - obs) / scale
        else:
            m = (obs - thr) / scale
        margins.append(max(-1.0, min(1.0, m)))

    if not margins:
        return 0.50
    mean_margin = sum(margins) / len(margins)
    frac_passed = sum(1 for c in signal.conditions if c.passed) / len(signal.conditions)

    # Centre on the fraction passed, then shift by margin. The band is deliberately wide
    # (0.08-0.92) so the reliability curve has something to resolve against.
    p = 0.50 + 0.34 * (frac_passed - 0.5) * 2.0 * 0.5 + 0.22 * mean_margin
    return round(max(0.08, min(0.92, p)), 4)


def _build_row(
    *, did, now, instrument, sleeve, action, s2, signal, sizing, ticket, assumptions,
    probability, stages, env_hash,
) -> dict[str, Any]:
    """Assemble the decisions.csv row. Computed, not reasoned."""
    tags = {t: 0 for t in AssumptionTag}
    for a in assumptions:
        tags[a.tag] = tags.get(a.tag, 0) + 1
    lb_conv = any(a.load_bearing and a.tag is AssumptionTag.CONVENTION for a in assumptions)
    lb_dflt = any(a.load_bearing and a.tag is AssumptionTag.MODEL_DEFAULT for a in assumptions)

    gates: dict[str, None] = {}
    for s in stages:
        for g in s.gate_names:
            gates.setdefault(g, None)
    gate_str = ";".join(gates)

    row: dict[str, Any] = {
        "decision_id": did,
        "ts_utc": now,
        "ts_local": now,
        "schema_version": "1.0.0",
        "risk_config_hash": env_hash,
        "code_version": store.code_version(),
        "playbook": sleeve.name,
        "playbook_version": "0.1.0",
        "sleeve": sleeve.sleeve,
        "tier": LedgerTier.FAST,
        "symbol": instrument.symbol,
        "sec_type": instrument.sec_type,
        "exchange": instrument.exchange,
        "cluster": instrument.cluster,
        "s1_provenance": "instrument_data",
        "s2_tradeability": s2,
        "s3_data_dependent": True,
        "s4_structure_class": "probabilistic",
        "n_data_verified": tags.get(AssumptionTag.DATA_VERIFIED, 0),
        "n_rule_stated": tags.get(AssumptionTag.RULE_STATED, 0),
        "n_convention": tags.get(AssumptionTag.CONVENTION, 0),
        "n_model_default": tags.get(AssumptionTag.MODEL_DEFAULT, 0),
        "load_bearing_convention": lb_conv,
        "load_bearing_model_default": lb_dflt,
        "action": action,
        "gates_fired": gate_str,
        "n_gates_fired": len(gates),
        "gate_class_blocking": next(iter(gates), ""),
        "probability": probability,
        "probability_source": "computed",
    }

    if signal is not None:
        n_hyp = 2
        row.update({
            "mtf_context_state": str(signal.by_tier(Tier.CONTEXT)[0].observed) if signal.by_tier(Tier.CONTEXT) else "",
            "mtf_setup_state": "aligned" if signal.tier_passed(Tier.SETUP) else "refused",
            "mtf_trigger_state": "aligned" if signal.tier_passed(Tier.TRIGGER) else "refused",
            "mtf_aligned": signal.fired,
            "n_hypotheses": n_hyp,
            # The competing hypothesis is excluded by the mechanism conditions, which are
            # observables rather than priors. That is what makes it an exclusion.
            "n_excluded_by_observable": n_hyp - 1 if signal.fired else 0,
            "undiscriminable": not signal.fired and signal.side is not None,
            "inference_limit": signal.falsifier_rule,
            "falsifier_observable": signal.falsifier_observable,
            "falsifier_level": signal.falsifier_level,
        })

    if ticket is not None and action is Action.TRADE:
        row.update({
            "side": ticket.side,
            "entry_type": ticket.entry_type,
            "entry_price": ticket.entry_price,
            "size": ticket.size,
            "size_computed_raw": ticket.size_computed_raw,
            "stop_price": ticket.stop_price,
            "target_price": ticket.target_price,
            "trail_rule": ticket.trail_rule,
            "time_stop_utc": ticket.time_stop_utc,
            "max_hold_minutes": ticket.max_hold_minutes,
            "risk_currency": ticket.risk_currency,
            "risk_pct_portfolio": ticket.risk_pct_portfolio,
            "tif": ticket.tif,
            "modelled_cost_currency": ticket.modelled_cost_currency,
            "edge_to_cost_ratio": ticket.edge_to_cost_ratio,
            "falsifier_horizon_utc": ticket.falsifier_horizon_utc,
        })
    elif sizing is not None and signal is not None:
        # A no-trade is logged with its HYPOTHETICAL ticket, so it can be shadow-tracked.
        # Without this the system cannot detect over-abstention (pitfall P-025).
        row.update({
            "side": signal.side or "",
            "entry_price": signal.entry,
            "size_computed_raw": sizing.raw_size,
            "stop_price": signal.stop,
            "target_price": signal.target,
            "max_hold_minutes": signal.max_hold_minutes,
        })

    return row
