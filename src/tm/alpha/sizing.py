"""Position sizing: the capital envelope in code.

The operator's requirement was "only an acceptable amount of the portfolio goes to trading".
That is two separate numbers doing two separate jobs, and conflating them is a known
small-account failure (pitfall P-004):

* **risk basis** — the fraction of *total portfolio equity* lost if the stop is hit.
  0.40% default. This governs **loss**.
* **deployment cap** — the fraction of portfolio exposable as margin plus crypto notional.
  25% default, leaving 75% as untouchable reserve. This governs **exposure**.

A trade can satisfy one and breach the other. Both are checked, independently.

The pipeline, in order, exactly as the plan specifies:

1. risk currency from portfolio equity
2. vol-scaled raw size, so every position contributes equal risk
3. portfolio vol target
4. fractional-Kelly ceiling
5. round DOWN to whole contracts; zero means no trade, never a floor of one
6. envelope gates: deployment cap, open heat, cluster heat, position counts

Identical code runs in backtest and live (pitfall P-035). There is no second implementation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

from tm.config import CapitalEnvelope, capital_envelope
from tm.instruments import Instrument


class SizingRejection(StrEnum):
    """Why sizing declined to produce a position. Every value becomes a logged gate name."""

    ROUNDS_TO_ZERO = "size_rounds_to_zero"
    RISK_BELOW_MINIMUM = "risk_below_minimum"
    STOP_TOO_TIGHT = "stop_distance_below_one_tick"
    STOP_WRONG_SIDE = "stop_on_wrong_side_of_entry"
    DEPLOYMENT_CAP = "deployment_cap_breach"
    OPEN_HEAT = "open_heat_breach"
    CLUSTER_HEAT = "cluster_heat_breach"
    MAX_POSITIONS = "max_positions_reached"
    MAX_POSITIONS_CLUSTER = "max_positions_per_cluster_reached"
    MARGIN_HEADROOM = "insufficient_margin_headroom"
    CRYPTO_SPOT_NOTIONAL = "crypto_spot_notional_cap"
    CRYPTO_SPOT_MIN_ORDER = "crypto_spot_below_min_order"
    EDGE_BELOW_COST_FLOOR = "edge_below_cost_floor"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True, slots=True)
class PortfolioState:
    """Everything sizing needs to know about the current book.

    Supplied by the caller rather than fetched, so the backtest and the live engine can feed
    the same function from different sources without a second code path.
    """

    equity: float
    #: Risk currently at risk across open positions, in account currency.
    open_risk: float = 0.0
    #: Open risk per correlation cluster.
    cluster_risk: dict[str, float] = field(default_factory=dict)
    #: Open position count, total and per cluster.
    n_positions: int = 0
    cluster_positions: dict[str, int] = field(default_factory=dict)
    #: Margin and notional already deployed.
    deployed_margin: float = 0.0
    deployed_crypto_notional: float = 0.0
    #: Free cash available for margin.
    free_margin: float = 0.0
    #: Realised portfolio volatility, annualised. None skips the vol-target step.
    realised_annual_vol: float | None = None

    def __post_init__(self) -> None:
        if self.equity <= 0:
            raise ValueError(f"portfolio equity must be positive, got {self.equity}")


@dataclass(frozen=True, slots=True)
class SizingResult:
    """The outcome of sizing. Carries the full derivation so H4 is auditable after the fact."""

    size: int
    raw_size: float  # pre-rounding; check_ticket compares against this
    risk_currency: float
    risk_pct_portfolio: float
    stop_distance: float
    risk_per_contract: float
    vol_scalar: float
    kelly_scalar: float
    notional: float
    margin_estimate: float
    rejections: tuple[SizingRejection, ...]
    detail: dict[str, float | str]

    @property
    def is_tradeable(self) -> bool:
        return self.size > 0 and not self.rejections

    @property
    def gate_names(self) -> str:
        """Semicolon-separated, for the ``gates_fired`` ledger column."""
        return ";".join(r.value for r in self.rejections)

    def explain(self) -> str:
        if self.is_tradeable:
            return (
                f"size={self.size} (raw {self.raw_size:.4f}) risking "
                f"{self.risk_currency:.2f} = {self.risk_pct_portfolio:.3%} of portfolio; "
                f"stop {self.stop_distance:.4f} away = {self.risk_per_contract:.2f}/contract; "
                f"vol_scalar={self.vol_scalar:.3f} kelly_scalar={self.kelly_scalar:.3f}"
            )
        return f"NO TRADE (size={self.size}, raw {self.raw_size:.4f}): {self.gate_names}"


def size_position(
    instrument: Instrument,
    *,
    entry: float,
    stop: float,
    side: str,
    portfolio: PortfolioState,
    envelope: CapitalEnvelope | None = None,
    risk_pct_override: float | None = None,
    kelly_edge: float | None = None,
    expected_edge_currency: float | None = None,
) -> SizingResult:
    """Size one position under the capital envelope.

    ``side`` is ``long`` or ``short``. ``stop`` must be on the losing side of ``entry`` for that
    direction, which is checked rather than assumed — a stop on the wrong side produces a
    "profit" at the stop and a nonsensical size.

    ``kelly_edge`` is the playbook's *measured out-of-sample* edge as a win-probability-weighted
    expectancy in R units. Supplying an in-sample edge here is pitfall P-006 and the function
    cannot detect it; the discipline is the caller's.

    ``expected_edge_currency`` enables the H15 edge-to-cost check. Omitting it skips that gate,
    which is correct during research and wrong at transmission time.
    """
    env = envelope or capital_envelope()
    rejections: list[SizingRejection] = []
    detail: dict[str, float | str] = {}

    side = side.lower().strip()
    if side not in ("long", "short"):
        raise ValueError(f"side must be 'long' or 'short', got {side!r}")
    if not math.isfinite(entry) or not math.isfinite(stop):
        return _rejected(SizingRejection.INVALID_INPUT, detail={"reason": "non-finite entry/stop"})
    if entry <= 0:
        return _rejected(SizingRejection.INVALID_INPUT, detail={"reason": f"entry {entry} <= 0"})

    # --- stop sanity -----------------------------------------------------
    if side == "long" and stop >= entry:
        return _rejected(
            SizingRejection.STOP_WRONG_SIDE,
            detail={"reason": f"long entry {entry} with stop {stop} at or above it"},
        )
    if side == "short" and stop <= entry:
        return _rejected(
            SizingRejection.STOP_WRONG_SIDE,
            detail={"reason": f"short entry {entry} with stop {stop} at or below it"},
        )

    stop_distance = abs(entry - stop)
    if stop_distance < instrument.tick_size:
        return _rejected(
            SizingRejection.STOP_TOO_TIGHT,
            detail={
                "reason": f"stop {stop_distance:.6g} away, below one tick "
                f"({instrument.tick_size}); such a stop is noise, not an invalidation level"
            },
        )

    risk_per_contract = instrument.risk_per_contract(entry, stop)
    if risk_per_contract <= 0:
        return _rejected(
            SizingRejection.INVALID_INPUT, detail={"reason": "risk per contract computed as zero"}
        )

    # --- step 1: risk basis ---------------------------------------------
    risk_pct = risk_pct_override if risk_pct_override is not None else env.risk_base_pct
    risk_pct = min(risk_pct, env.risk_max_pct)  # hard ceiling, never exceeded
    if risk_pct < env.risk_min_pct:
        return _rejected(
            SizingRejection.RISK_BELOW_MINIMUM,
            detail={"reason": f"risk {risk_pct:.4%} below floor {env.risk_min_pct:.4%}"},
        )
    risk_currency = portfolio.equity * risk_pct
    detail["risk_pct_requested"] = risk_pct
    detail["risk_currency_budget"] = risk_currency

    # --- step 2 and 3: vol-scaled size, then portfolio vol target -------
    # Risk-per-contract already embeds instrument volatility via the ATR-derived stop, so
    # per-position vol scaling is implicit. The explicit scalar here targets PORTFOLIO vol:
    # if the book is running hotter than target, every new position shrinks proportionally.
    vol_scalar = 1.0
    if portfolio.realised_annual_vol is not None and portfolio.realised_annual_vol > 0:
        vol_scalar = env.target_annual_vol / portfolio.realised_annual_vol
        # Clamped: vol targeting is a sizing input, not a leverage engine. An unclamped scalar
        # on a quiet week would multiply size several-fold on the basis of recent calm.
        vol_scalar = max(0.25, min(2.0, vol_scalar))
    detail["vol_scalar"] = vol_scalar

    # --- step 4: fractional-Kelly ceiling -------------------------------
    kelly_scalar = 1.0
    if kelly_edge is not None:
        if not math.isfinite(kelly_edge):
            return _rejected(
                SizingRejection.INVALID_INPUT, detail={"reason": "non-finite kelly_edge"}
            )
        if kelly_edge <= 0:
            # A non-positive measured edge is a no-trade, not a small position.
            return _rejected(
                SizingRejection.EDGE_BELOW_COST_FLOOR,
                detail={"reason": f"measured edge {kelly_edge:.4f} is not positive"},
            )
        # Kelly fraction in R units: for a bet risking 1R to make kelly_edge R, the Kelly
        # stake as a fraction of equity is bounded above by the edge itself. Capped at the
        # configured fraction of that.
        kelly_cap = env.kelly_cap_fraction * kelly_edge
        implied = risk_pct / kelly_cap if kelly_cap > 0 else float("inf")
        if implied > 1.0:
            kelly_scalar = 1.0 / implied
        detail["kelly_cap_pct"] = kelly_cap
    detail["kelly_scalar"] = kelly_scalar

    effective_risk = risk_currency * vol_scalar * kelly_scalar
    raw_size = effective_risk / risk_per_contract
    detail["effective_risk_currency"] = effective_risk

    # --- crypto spot size multiplier ------------------------------------
    if instrument.is_crypto_spot:
        from tm.config import risk_config

        mult = float(risk_config()["crypto"]["spot_size_multiplier"])
        raw_size *= mult
        detail["crypto_spot_multiplier"] = mult

    # --- step 5: round DOWN. Never up (P-001). Zero is no trade (P-002). -
    if instrument.is_crypto_spot:
        # Fractional quantities are permitted for spot; round down to a sane precision.
        size_f = math.floor(raw_size * 1e8) / 1e8
        size = size_f  # type: ignore[assignment]
        size_units = size_f
    else:
        size_units = float(math.floor(raw_size))
        size = int(size_units)

    if size_units <= 0:
        return _rejected(
            SizingRejection.ROUNDS_TO_ZERO,
            raw_size=raw_size,
            risk_currency=effective_risk,
            risk_pct=risk_pct,
            stop_distance=stop_distance,
            risk_per_contract=risk_per_contract,
            vol_scalar=vol_scalar,
            kelly_scalar=kelly_scalar,
            detail={
                **detail,
                "reason": f"computed {raw_size:.4f} contracts; rounding up to 1 would risk "
                f"{risk_per_contract:.2f} = {risk_per_contract / portfolio.equity:.3%} of "
                f"portfolio, above the {risk_pct:.3%} budget",
            },
        )

    # Actual risk after rounding down, which is what gets logged and gated.
    actual_risk = size_units * risk_per_contract
    notional = size_units * entry * instrument.multiplier
    margin_estimate = size_units * instrument.margin_indicative_usd

    # --- step 6: envelope gates -----------------------------------------
    if instrument.is_crypto_spot:
        notional = size_units * entry
        margin_estimate = 0.0

    deployed = portfolio.deployed_margin + portfolio.deployed_crypto_notional
    cap = portfolio.equity * env.deployment_cap_pct
    added = margin_estimate + (notional if instrument.is_crypto_spot else 0.0)
    if deployed + added > cap + 1e-9:
        rejections.append(SizingRejection.DEPLOYMENT_CAP)
        detail["deployment_used"] = deployed + added
        detail["deployment_cap"] = cap

    if portfolio.open_risk + actual_risk > portfolio.equity * env.open_heat_max_pct + 1e-9:
        rejections.append(SizingRejection.OPEN_HEAT)
        detail["open_heat_after"] = portfolio.open_risk + actual_risk
        detail["open_heat_cap"] = portfolio.equity * env.open_heat_max_pct

    cl = instrument.cluster
    cluster_now = portfolio.cluster_risk.get(cl, 0.0)
    if cluster_now + actual_risk > portfolio.equity * env.cluster_heat_max_pct + 1e-9:
        rejections.append(SizingRejection.CLUSTER_HEAT)
        detail["cluster_heat_after"] = cluster_now + actual_risk
        detail["cluster_heat_cap"] = portfolio.equity * env.cluster_heat_max_pct

    if portfolio.n_positions >= env.max_positions:
        rejections.append(SizingRejection.MAX_POSITIONS)
    if portfolio.cluster_positions.get(cl, 0) >= env.max_positions_per_cluster:
        rejections.append(SizingRejection.MAX_POSITIONS_CLUSTER)

    if not instrument.is_crypto_spot and margin_estimate > 0:
        # Require headroom, not just sufficiency: a position sized to the last dollar of margin
        # is one adverse tick from a margin call.
        if portfolio.free_margin < margin_estimate * 2.0:
            rejections.append(SizingRejection.MARGIN_HEADROOM)
            detail["free_margin"] = portfolio.free_margin
            detail["margin_needed_with_headroom"] = margin_estimate * 2.0

    if instrument.is_crypto_spot:
        from tm.config import risk_config

        ccfg = risk_config()["crypto"]
        spot_cap = portfolio.equity * float(ccfg["spot_notional_max_pct"])
        if portfolio.deployed_crypto_notional + notional > spot_cap + 1e-9:
            rejections.append(SizingRejection.CRYPTO_SPOT_NOTIONAL)
            detail["spot_notional_cap"] = spot_cap
        min_order = float(ccfg["spot_min_order_usd"])
        if notional < min_order:
            rejections.append(SizingRejection.CRYPTO_SPOT_MIN_ORDER)
            detail["spot_min_order_usd"] = min_order
            detail["spot_notional"] = notional

    # --- H15: edge must clear 2x modelled round-trip cost ---------------
    if expected_edge_currency is not None:
        from tm.config import risk_config

        floor = float(risk_config()["costs"]["edge_to_cost_floor"])
        cost = (
            instrument.round_trip_cost(notional=notional)
            if instrument.is_crypto_spot
            else instrument.round_trip_cost()
        ) * size_units
        detail["modelled_cost"] = cost
        detail["edge_to_cost_ratio"] = expected_edge_currency / cost if cost > 0 else float("inf")
        if cost > 0 and expected_edge_currency < floor * cost:
            rejections.append(SizingRejection.EDGE_BELOW_COST_FLOOR)

    return SizingResult(
        size=size,  # type: ignore[arg-type]
        raw_size=raw_size,
        risk_currency=actual_risk,
        risk_pct_portfolio=actual_risk / portfolio.equity,
        stop_distance=stop_distance,
        risk_per_contract=risk_per_contract,
        vol_scalar=vol_scalar,
        kelly_scalar=kelly_scalar,
        notional=notional,
        margin_estimate=margin_estimate,
        rejections=tuple(rejections),
        detail=detail,
    )


def _rejected(
    reason: SizingRejection,
    *,
    raw_size: float = 0.0,
    risk_currency: float = 0.0,
    risk_pct: float = 0.0,
    stop_distance: float = 0.0,
    risk_per_contract: float = 0.0,
    vol_scalar: float = 1.0,
    kelly_scalar: float = 1.0,
    detail: dict[str, float | str] | None = None,
) -> SizingResult:
    return SizingResult(
        size=0,
        raw_size=raw_size,
        risk_currency=risk_currency,
        risk_pct_portfolio=risk_pct,
        stop_distance=stop_distance,
        risk_per_contract=risk_per_contract,
        vol_scalar=vol_scalar,
        kelly_scalar=kelly_scalar,
        notional=0.0,
        margin_estimate=0.0,
        rejections=(reason,),
        detail=detail or {},
    )


def atr_stop(
    instrument: Instrument, *, entry: float, atr: float, side: str, multiple: float | None = None
) -> float:
    """Stop level at an ATR multiple from entry, rounded conservatively.

    Conservative means the stop sits *further* from entry after rounding, never closer: a stop
    rounded toward entry silently tightens risk and raises the chance of being stopped by noise.
    """
    env = capital_envelope()
    m = multiple if multiple is not None else env.atr_stop_multiple_default
    if atr <= 0 or not math.isfinite(atr):
        raise ValueError(f"{instrument.symbol}: ATR must be positive and finite, got {atr}")
    raw = entry - m * atr if side.lower() == "long" else entry + m * atr
    return instrument.round_to_tick(raw, direction="down" if side.lower() == "long" else "up")
