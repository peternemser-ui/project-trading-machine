"""Gate panel. Enforces H6, H7, H13, H14, H15 and the mandate/competence gate.

Evaluated **deterministically, in code, before any reasoning**, because the output
short-circuits everything downstream. No LLM is involved and none can be.

Gate semantics, copied deliberately from the source system: a fired gate produces **no order and
a logged row naming the gate** — never a silent skip. Gate-firing frequency is itself data, and
reading it weekly is how you discover your universe or your mandate is wrong.

The first rule is the mandate gate: *do not work instruments outside your approved universe.*
It is the most valuable single transfer in the whole specification and it is a hard stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pandas as pd

from tm.checkers.base import CheckResult, Checker, Severity
from tm.config import CapitalEnvelope, capital_envelope, gate_config, risk_config
from tm.data import calendars as C
from tm.data.store import IntegrityReport
from tm.instruments import Instrument, Status, registry


def asset_class_for(instrument: Instrument) -> str:
    if instrument.cluster == "fx":
        return "fx"
    if instrument.cluster == "crypto":
        return "crypto"
    return "futures"


@dataclass(frozen=True, slots=True)
class GateInputs:
    """Everything the gate panel needs. Supplied, never fetched.

    Keeping this a plain record is what lets the same panel run live, in a backtest, and in the
    historical replay that proves the gate layer is worth anything.
    """

    now: datetime
    #: Market state.
    quote_age_sec: float | None = None
    quoted_spread_ticks: float | None = None
    depth_contracts: float | None = None
    integrity: IntegrityReport | None = None
    bars_available: int | None = None
    #: Cross-vendor check (H7). None means no second vendor was consulted.
    vendor_disagreement_bps: float | None = None
    #: Portfolio state.
    equity: float = 0.0
    open_risk: float = 0.0
    cluster_risk: dict[str, float] = field(default_factory=dict)
    n_positions: int = 0
    cluster_positions: dict[str, int] = field(default_factory=dict)
    deployed_margin: float = 0.0
    deployed_crypto_notional: float = 0.0
    free_margin: float = 0.0
    #: Loss limits already consumed, as a fraction of equity (positive = loss).
    daily_loss_pct: float = 0.0
    weekly_loss_pct: float = 0.0
    monthly_loss_pct: float = 0.0
    consecutive_losses: int = 0
    orders_this_hour: int = 0
    orders_today: int = 0
    #: Event blackout, pre-computed by the caller from the event calendar.
    in_event_blackout: str | None = None
    #: Operational state.
    watchdog_alive: bool = False
    watchdog_heartbeat_age_sec: float | None = None
    venue_halted: bool = False
    restricted: bool = False
    crypto_permission: bool = False
    spot_explicitly_enabled: bool = False
    #: Economics.
    expected_edge_currency: float | None = None
    modelled_cost_currency: float | None = None
    #: DRY RUN. Downgrades spec_not_verified from blocking to a warning so the pipeline can be
    #: inspected end to end before IBKR is connected. **Never set this on a live path**: the
    #: whole point of the spec gate is that tick_value and multiplier drive every sizing
    #: calculation, so an unverified spec can mis-size silently. Every decision produced under
    #: simulate carries the SIM-ONLY marker and is not transmissible.
    simulate: bool = False


class GateChecker(Checker):
    name = "check_gates"

    def run(
        self,
        instrument: Instrument,
        inputs: GateInputs,
        *,
        envelope: CapitalEnvelope | None = None,
    ) -> CheckResult:
        env = envelope or capital_envelope()
        ac = asset_class_for(instrument)
        cfg = gate_config(ac)
        g = inputs

        # --- hard stops: short-circuit at triage ------------------------
        in_registry = instrument.symbol in registry()
        if not self._check(
            in_registry,
            rule="MANDATE", field="instrument_not_in_registry",
            message=(
                "instrument is outside the approved universe. Do not work instruments outside "
                "your area - this is a hard gate, not a preference"
            ),
            observed=instrument.symbol,
        ):
            return self._result()

        if not self._check(
            instrument.status in (Status.ACTIVE, Status.CAPPED),
            rule="MANDATE", field="instrument_status_not_active",
            message=f"instrument status is {instrument.status.value}",
            observed=instrument.status.value, required="active or capped",
        ):
            return self._result()

        spec_ok = self._check(
            instrument.spec_verified,
            rule="MANDATE", field="spec_not_verified",
            message=(
                "contract specs have not been reconciled against IBKR reqContractDetails. "
                "Sizing and rounding depend on tick_value and multiplier, so an unverified "
                "spec can mis-size every order silently"
                + (
                    ". SIMULATE MODE: downgraded to a warning so the pipeline can be inspected; "
                    "this decision is NOT transmissible"
                    if g.simulate else ""
                )
            ),
            severity=Severity.WARNING if g.simulate else Severity.CRITICAL,
            observed="spec_verified=no",
        )
        if not spec_ok and not g.simulate:
            return self._result()

        if not self._check(
            not g.venue_halted,
            rule="HARD", field="venue_halted", message="the venue is halted",
        ):
            return self._result()
        if not self._check(
            not g.restricted,
            rule="HARD", field="restricted_list",
            message="instrument is on the restricted list or carries MNPI exposure",
        ):
            return self._result()

        allowed_types = cfg["mandate"]["allowed_sec_types"]
        self._check(
            instrument.sec_type in allowed_types,
            rule="MANDATE", field="sec_type_not_permitted",
            message=f"{instrument.sec_type} is not permitted in the {ac} panel",
            observed=instrument.sec_type, required=allowed_types,
        )

        # --- H14: crypto spot requires a live watchdog ------------------
        if instrument.is_crypto_spot:
            self._check(
                g.crypto_permission,
                rule="HARD", field="crypto_permission_missing",
                message="the account lacks crypto trading permission",
            )
            self._check(
                g.watchdog_alive,
                rule="H14", field="watchdog_not_alive",
                message=(
                    "no crypto spot position may exist without the watchdog. IBKR crypto "
                    "cannot hold a broker-side stop, so the watchdog is the only protection"
                ),
            )
            if g.watchdog_heartbeat_age_sec is not None:
                limit = float(cfg["spot_controls"]["require_watchdog_heartbeat_sec"])
                self._check(
                    g.watchdog_heartbeat_age_sec <= limit,
                    rule="H14", field="watchdog_heartbeat_stale",
                    message="the watchdog heartbeat is stale",
                    observed=f"{g.watchdog_heartbeat_age_sec:.0f}s", required=f"<= {limit:.0f}s",
                )
            self._check(
                g.spot_explicitly_enabled,
                rule="ROUTE", field="spot_requires_explicit_enable",
                message=(
                    "crypto spot is not the default route. Futures carry native stops; spot "
                    "must be enabled deliberately for this decision"
                ),
            )

        # --- data integrity (H7) ----------------------------------------
        di = cfg["data_integrity"]
        if g.quote_age_sec is not None:
            self._check(
                g.quote_age_sec <= float(di["max_quote_age_sec"]),
                rule="DATA", field="stale_quote",
                message="the quote is stale",
                observed=f"{g.quote_age_sec:.1f}s", required=f"<= {di['max_quote_age_sec']}s",
            )
        if g.integrity is not None:
            self._check(
                g.integrity.clean,
                rule="DATA", field="bar_integrity",
                message="the bar series failed a structural check: "
                        + "; ".join(g.integrity.problems()),
            )
            self._check(
                g.integrity.max_gap_multiple <= float(di["max_bar_gap_multiple"]),
                rule="DATA", field="bar_gap",
                message="a bar gap exceeds the permitted multiple of the expected interval",
                observed=round(g.integrity.max_gap_multiple, 2),
                required=f"<= {di['max_bar_gap_multiple']}",
            )
        if g.bars_available is not None:
            need = int(di["min_bars_for_features"])
            self._check(
                g.bars_available >= need,
                rule="DATA", field="insufficient_history",
                message=(
                    "not enough bars to compute the feature set honestly. Insufficient history "
                    "is a gate, not a reason to shorten the lookback"
                ),
                observed=g.bars_available, required=f">= {need}",
            )
        if g.vendor_disagreement_bps is not None:
            self._check(
                g.vendor_disagreement_bps <= float(di["cross_vendor_max_bps"]),
                rule="H7", field="cross_vendor_disagreement",
                message=(
                    "two vendors disagree on the same series. Two conflicting sources of truth "
                    "is a no-trade, not a tiebreak"
                ),
                observed=f"{g.vendor_disagreement_bps:.1f}bps",
                required=f"<= {di['cross_vendor_max_bps']}bps",
            )

        # --- session and roll -------------------------------------------
        try:
            st = C.session_state(instrument, pd.Timestamp(g.now))
            self._check(
                st.is_open,
                rule="SESSION", field="market_closed",
                message=f"market is closed: {st.reason or st.label}",
                observed=st.label,
            )
            # .get with a default rather than [...]: the crypto panel has no
            # min_minutes_to_session_close because a 24/7 instrument has no session close, and
            # reading it unconditionally crashed the gate panel on every crypto symbol.
            if st.minutes_to_close is not None:
                need = float(cfg["session"].get("min_minutes_to_session_close", 0))
                self._check(
                    st.minutes_to_close >= need,
                    rule="SESSION", field="too_close_to_session_close",
                    message="too near the session close to manage the position",
                    observed=f"{st.minutes_to_close:.0f}min", required=f">= {need:.0f}min",
                )
            if st.is_thin:
                self._check(
                    False,
                    rule="SESSION", field="thin_holiday_session",
                    message=f"thin session: {st.reason}",
                    severity=Severity.WARNING,
                )
        except C.CalendarRangeError as e:
            self._check(False, rule="SESSION", field="calendar_range_exceeded", message=str(e))

        if not instrument.is_crypto_spot:
            try:
                self._check(
                    not C.in_roll_window(instrument, pd.Timestamp(g.now)),
                    rule="ROLL", field="roll_window",
                    message="inside the pre-expiry roll window",
                )
            except (C.CalendarRangeError, KeyError):
                pass

        if g.in_event_blackout:
            self._check(
                False,
                rule="EVENT", field="event_blackout",
                message=f"inside an event blackout: {g.in_event_blackout}",
                observed=g.in_event_blackout,
            )

        # --- liquidity --------------------------------------------------
        liq = cfg["liquidity"]
        spread = g.quoted_spread_ticks
        if spread is None:
            spread = instrument.typical_spread_ticks
        if "max_spread_ticks" in liq:
            self._check(
                spread <= float(liq["max_spread_ticks"]),
                rule="LIQ", field="spread_too_wide",
                message="quoted spread exceeds the panel limit",
                observed=spread, required=f"<= {liq['max_spread_ticks']}",
            )
        if g.depth_contracts is not None and "min_depth_contracts" in liq:
            self._check(
                g.depth_contracts >= float(liq["min_depth_contracts"]),
                rule="LIQ", field="insufficient_depth",
                message="top-of-book depth is below the panel minimum",
                observed=g.depth_contracts, required=f">= {liq['min_depth_contracts']}",
            )

        # --- H15: edge must clear 2x cost -------------------------------
        if g.expected_edge_currency is not None and g.modelled_cost_currency:
            floor = float(risk_config()["costs"]["edge_to_cost_floor"])
            ratio = g.expected_edge_currency / g.modelled_cost_currency
            self._check(
                ratio >= floor,
                rule="H15", field="edge_below_cost_floor",
                message="expected edge does not clear the cost floor",
                observed=round(ratio, 2), required=f">= {floor}",
            )

        # --- H13: risk budget -------------------------------------------
        if g.equity > 0:
            cb = risk_config()["circuit_breakers"]
            self._check(
                g.daily_loss_pct < float(cb["daily_loss_pct"]),
                rule="H13", field="daily_loss_limit",
                message="the daily loss limit is reached; the engine halts to manual",
                observed=f"{g.daily_loss_pct:.2%}", required=f"< {cb['daily_loss_pct']:.2%}",
            )
            self._check(
                g.weekly_loss_pct < float(cb["weekly_loss_pct"]),
                rule="H13", field="weekly_loss_limit",
                message="the weekly loss limit is reached",
                observed=f"{g.weekly_loss_pct:.2%}", required=f"< {cb['weekly_loss_pct']:.2%}",
            )
            self._check(
                g.monthly_loss_pct < float(cb["monthly_loss_pct"]),
                rule="H13", field="monthly_loss_limit",
                message="the monthly loss limit is reached",
                observed=f"{g.monthly_loss_pct:.2%}", required=f"< {cb['monthly_loss_pct']:.2%}",
            )
            self._check(
                g.consecutive_losses < int(cb["consecutive_losses"]),
                rule="H13", field="consecutive_losses",
                message="the consecutive-loss breaker has tripped",
                observed=g.consecutive_losses, required=f"< {cb['consecutive_losses']}",
            )
            self._check(
                g.orders_this_hour < int(cb["max_orders_per_hour"]),
                rule="H13", field="order_rate_hourly",
                message="hourly order-rate backstop reached (runaway-loop guard)",
                observed=g.orders_this_hour, required=f"< {cb['max_orders_per_hour']}",
            )
            self._check(
                g.orders_today < int(cb["max_orders_per_day"]),
                rule="H13", field="order_rate_daily",
                message="daily order-rate backstop reached",
                observed=g.orders_today, required=f"< {cb['max_orders_per_day']}",
            )

            deployed = g.deployed_margin + g.deployed_crypto_notional
            self._check(
                deployed <= g.equity * env.deployment_cap_pct + 1e-9,
                rule="H13", field="deployment_cap",
                message=(
                    "the deployment cap is already consumed. This governs exposure; the "
                    "per-trade risk budget governs loss. They are separate numbers"
                ),
                observed=round(deployed, 2),
                required=f"<= {g.equity * env.deployment_cap_pct:,.0f}",
            )
            self._check(
                g.open_risk <= g.equity * env.open_heat_max_pct + 1e-9,
                rule="H13", field="open_heat",
                message="portfolio heat is already at the cap",
                observed=round(g.open_risk, 2),
                required=f"<= {g.equity * env.open_heat_max_pct:,.0f}",
            )
            cl_risk = g.cluster_risk.get(instrument.cluster, 0.0)
            self._check(
                cl_risk <= g.equity * env.cluster_heat_max_pct + 1e-9,
                rule="H13", field="cluster_heat",
                message=(
                    f"the {instrument.cluster} cluster is at its heat cap. Correlated positions "
                    f"are one bet in several tickets (pitfall P-005)"
                ),
                observed=round(cl_risk, 2),
                required=f"<= {g.equity * env.cluster_heat_max_pct:,.0f}",
            )
            self._check(
                g.n_positions < env.max_positions,
                rule="H13", field="max_positions",
                message="maximum concurrent positions reached",
                observed=g.n_positions, required=f"< {env.max_positions}",
            )
            self._check(
                g.cluster_positions.get(instrument.cluster, 0) < env.max_positions_per_cluster,
                rule="H13", field="max_positions_per_cluster",
                message=f"maximum positions in the {instrument.cluster} cluster reached",
                observed=g.cluster_positions.get(instrument.cluster, 0),
                required=f"< {env.max_positions_per_cluster}",
            )
            if not instrument.is_crypto_spot and instrument.margin_indicative_usd > 0:
                need = instrument.margin_indicative_usd * float(
                    cfg["risk_budget"]["margin_headroom_multiple"]
                )
                self._check(
                    g.free_margin >= need,
                    rule="H13", field="margin_headroom",
                    message=(
                        "insufficient margin headroom. A position sized to the last dollar of "
                        "margin is one adverse tick from a call"
                    ),
                    observed=round(g.free_margin, 2), required=round(need, 2),
                )

        return self._result()


def check_gates(
    instrument: Instrument,
    inputs: GateInputs | None = None,
    *,
    now: datetime | None = None,
) -> CheckResult:
    gi = inputs or GateInputs(now=now or datetime.now(UTC))
    return GateChecker().run(instrument, gi)
