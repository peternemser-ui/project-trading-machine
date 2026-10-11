"""The will-not-transmit linter. Enforces H2, H4, H5.

The last thing between a computed ticket and the broker. Everything here is arithmetic over the
ticket and the instrument spec — no market data, no judgement, no LLM — so it can run in the
hot path and in CI over a year of historical candidates.

The four-part exit (rule H2) is the headline: no order transmits without a hard stop, a target
or trail, a time stop, and a pre-registered falsifier. That was the operator's own requirement
and this is where it stops being a preference.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from tm.checkers.base import CheckResult, Checker, Severity, _num
from tm.config import CapitalEnvelope, capital_envelope
from tm.instruments import Instrument


@dataclass(frozen=True, slots=True)
class Ticket:
    """An order about to be transmitted, with the exit parts the doctrine requires."""

    symbol: str
    side: str  # long | short
    entry_type: str  # limit | market
    entry_price: float
    size: float
    size_computed_raw: float
    # The four mandatory exit parts.
    stop_price: float | None = None
    target_price: float | None = None
    trail_rule: str = ""
    time_stop_utc: datetime | None = None
    max_hold_minutes: int = 0
    falsifier_observable: str = ""
    falsifier_level: float | None = None
    falsifier_horizon_utc: datetime | None = None
    # Risk and routing.
    risk_currency: float = 0.0
    risk_pct_portfolio: float = 0.0
    tif: str = "GTC"
    contract_month: str = ""
    modelled_cost_currency: float = 0.0
    edge_to_cost_ratio: float | None = None
    # Session context at transmission time.
    session_is_liquid: bool = True
    session_minutes_to_close: float | None = None

    @property
    def is_long(self) -> bool:
        return self.side.lower() == "long"


class TicketChecker(Checker):
    """H2, H4, H5 plus mechanical order-integrity checks."""

    name = "check_ticket"

    def run(
        self,
        ticket: Ticket,
        instrument: Instrument,
        *,
        envelope: CapitalEnvelope | None = None,
        portfolio_equity: float | None = None,
        now: datetime | None = None,
    ) -> CheckResult:
        env = envelope or capital_envelope()
        t = ticket
        now = (now or datetime.now(UTC)).astimezone(UTC)

        # --- identity and side ------------------------------------------
        self._check(
            t.symbol == instrument.symbol,
            rule="TK1", field="symbol",
            message="ticket symbol does not match the instrument it was priced against",
            observed=t.symbol, required=instrument.symbol,
        )
        self._check(
            t.side.lower() in ("long", "short"),
            rule="TK2", field="side",
            message="side must be long or short", observed=t.side,
        )

        # --- size (H4, H5) ----------------------------------------------
        self._check(
            t.size > 0,
            rule="H5", field="size",
            message="a zero or negative size is a no-trade and must never carry an order",
            observed=t.size,
        )
        # H4: size must EQUAL the computed value. Never rounded up (pitfall P-001).
        if instrument.is_crypto_spot:
            size_ok = t.size <= t.size_computed_raw + 1e-8
        else:
            size_ok = abs(t.size - int(t.size_computed_raw // 1)) < 1e-9
        self._check(
            size_ok,
            rule="H4", field="size",
            message=(
                "size does not equal the computed value rounded DOWN; rounding up silently "
                "multiplies intended risk"
            ),
            observed=t.size, required=f"floor({t.size_computed_raw})",
        )

        # --- H2 part 1: hard stop ---------------------------------------
        if self._check(
            t.stop_price is not None,
            rule="H2", field="stop_price",
            message="no order transmits without a hard stop (exit part 1 of 4)",
        ):
            stop = float(t.stop_price)  # type: ignore[arg-type]
            self._check(
                (stop < t.entry_price) if t.is_long else (stop > t.entry_price),
                rule="H2", field="stop_price",
                message=(
                    "stop is on the wrong side of entry; at this stop the position would "
                    "profit, which means the risk number is meaningless"
                ),
                observed=stop, required=f"{'<' if t.is_long else '>'} {t.entry_price}",
            )
            self._check(
                abs(t.entry_price - stop) >= instrument.tick_size,
                rule="TK3", field="stop_price",
                message="stop is closer than one tick to entry; that is noise, not an invalidation level",
                observed=abs(t.entry_price - stop), required=f">= {instrument.tick_size}",
            )
            self._check(
                stop == instrument.round_to_tick(stop),
                rule="TK4", field="stop_price",
                message="stop is not on the instrument's tick grid and would be rejected or silently adjusted",
                observed=stop, required=instrument.round_to_tick(stop),
            )

        # --- H2 part 2: target or trail ---------------------------------
        has_exit_target = t.target_price is not None or bool(t.trail_rule.strip())
        self._check(
            has_exit_target,
            rule="H2", field="target_price",
            message=(
                "no order transmits without a target or an explicit trail rule "
                "(exit part 2 of 4)"
            ),
        )
        if t.target_price is not None:
            tgt = float(t.target_price)
            self._check(
                (tgt > t.entry_price) if t.is_long else (tgt < t.entry_price),
                rule="TK5", field="target_price",
                message="target is on the losing side of entry",
                observed=tgt, required=f"{'>' if t.is_long else '<'} {t.entry_price}",
            )
            self._check(
                tgt == instrument.round_to_tick(tgt),
                rule="TK4", field="target_price",
                message="target is not on the tick grid",
                observed=tgt, required=instrument.round_to_tick(tgt),
            )

        # --- H2 part 3: time stop ---------------------------------------
        if self._check(
            t.max_hold_minutes > 0 or t.time_stop_utc is not None,
            rule="H2", field="time_stop_utc",
            message=(
                "no order transmits without a time stop (exit part 3 of 4); a thesis with no "
                "expiry is not a thesis and can never be scored"
            ),
        ) and t.time_stop_utc is not None:
            self._check(
                t.time_stop_utc > now,
                rule="TK6", field="time_stop_utc",
                message="time stop is already in the past",
                observed=t.time_stop_utc.isoformat(), required=f"> {now.isoformat()}",
            )

        # --- H2 part 4: falsifier (H11) ---------------------------------
        if self._check(
            bool(t.falsifier_observable.strip()),
            rule="H2", field="falsifier_observable",
            message=(
                "no order transmits without a pre-registered falsifier (exit part 4 of 4); "
                "it is also the primary calibration label, so it must exist before entry"
            ),
        ):
            from tm.features.features import REGISTRY as FEATURES

            self._check(
                t.falsifier_observable in FEATURES,
                rule="H11", field="falsifier_observable",
                message=(
                    "the falsifier names an observable that is not a computed feature, so it "
                    "can never be adjudicated"
                ),
                observed=t.falsifier_observable,
                required="a feature_id present in features.REGISTRY",
            )
        self._check(
            t.falsifier_horizon_utc is not None,
            rule="H11", field="falsifier_horizon_utc",
            message="the falsifier must name a time by which it resolves",
        )

        # --- risk budget (H4) -------------------------------------------
        self._check(
            t.risk_pct_portfolio <= env.risk_max_pct + 1e-12,
            rule="H4", field="risk_pct_portfolio",
            message="risk exceeds the per-trade hard ceiling in the mandate",
            observed=f"{t.risk_pct_portfolio:.4%}", required=f"<= {env.risk_max_pct:.4%}",
        )
        if portfolio_equity:
            implied = t.risk_currency / portfolio_equity
            self._check(
                abs(implied - t.risk_pct_portfolio) < 1e-6,
                rule="TK7", field="risk_currency",
                message="risk in currency and risk as a percentage disagree",
                observed=f"{implied:.6f}", required=f"{t.risk_pct_portfolio:.6f}",
            )
        if t.stop_price is not None and t.size > 0:
            expected = instrument.risk_per_contract(t.entry_price, float(t.stop_price)) * t.size
            self._check(
                abs(expected - t.risk_currency) <= max(0.01, expected * 1e-6),
                rule="TK8", field="risk_currency",
                message="stated risk does not match entry, stop, size and the contract spec",
                observed=t.risk_currency, required=round(expected, 2),
            )

        # --- prices and order mechanics ---------------------------------
        self._check(
            t.entry_price > 0,
            rule="TK9", field="entry_price", message="entry price must be positive",
            observed=t.entry_price,
        )
        self._check(
            t.entry_price == instrument.round_to_tick(t.entry_price),
            rule="TK4", field="entry_price",
            message="entry price is not on the tick grid",
            observed=t.entry_price, required=instrument.round_to_tick(t.entry_price),
        )
        self._check(
            t.entry_type.lower() in ("limit", "market"),
            rule="TK10", field="entry_type",
            message="entry type must be limit or market",
            observed=t.entry_type,
        )

        # --- venue constraints: the crypto-spot facts (doctrine section 4)
        if instrument.is_crypto_spot:
            self._check(
                t.entry_type.lower() in ("limit", "market"),
                rule="VN1", field="entry_type",
                message="IBKR crypto supports only Market and Limit",
                observed=t.entry_type,
            )
            if t.entry_type.lower() == "market":
                self._check(
                    t.tif.upper() == "IOC",
                    rule="VN2", field="tif",
                    message="an IBKR crypto market order must be IOC and carry cashQty",
                    observed=t.tif, required="IOC",
                )
            self._check(
                t.tif.upper() in ("IOC", "MINUTES"),
                rule="VN3", field="tif",
                message=(
                    "IBKR crypto limit orders are IOC or cancel-in-5-minutes; GTC is not "
                    "supported and a resting protective order is impossible"
                ),
                observed=t.tif, required="IOC or Minutes",
            )
            from tm.config import gate_config

            min_order = float(gate_config("crypto")["cost"]["spot_min_order_usd"])
            notional = t.entry_price * t.size
            self._check(
                notional >= min_order,
                rule="VN4", field="size",
                message=(
                    "below this notional the USD 1.75 per-order commission minimum dominates; "
                    "a USD 200 crypto order pays 0.875% round trip"
                ),
                observed=round(notional, 2), required=f">= {min_order}",
            )
        else:
            self._check(
                t.tif.upper() in ("GTC", "DAY", "IOC", "GTD", "FOK"),
                rule="TK11", field="tif",
                message="unrecognised time in force",
                observed=t.tif,
            )
            self._check(
                bool(t.contract_month.strip()),
                rule="TK12", field="contract_month",
                message=(
                    "a futures ticket must name its contract month; an unspecified month is "
                    "how an order lands in the wrong expiry"
                ),
                severity=Severity.CRITICAL,
            )

        # --- session (market order outside liquid hours) ----------------
        if t.entry_type.lower() == "market":
            self._check(
                t.session_is_liquid,
                rule="TK13", field="entry_type",
                message=(
                    "a market order outside liquid hours pays an unknown spread; use a limit"
                ),
                observed="market in illiquid session",
            )
        if t.session_minutes_to_close is not None:
            self._check(
                t.session_minutes_to_close >= 15,
                rule="TK14", field="session_minutes_to_close",
                message=(
                    "entering inside the final 15 minutes leaves no room to manage and "
                    "inherits an unmanaged gap"
                ),
                observed=t.session_minutes_to_close, required=">= 15",
            )

        # --- H15: edge must clear 2x cost -------------------------------
        if t.edge_to_cost_ratio is not None:
            from tm.config import risk_config

            floor = float(risk_config()["costs"]["edge_to_cost_floor"])
            self._check(
                t.edge_to_cost_ratio >= floor,
                rule="H15", field="edge_to_cost_ratio",
                message="expected edge does not clear the cost floor",
                observed=round(t.edge_to_cost_ratio, 3), required=f">= {floor}",
            )

        return self._result()


def check_ticket(
    ticket: Ticket,
    instrument: Instrument,
    *,
    portfolio_equity: float | None = None,
    now: datetime | None = None,
) -> CheckResult:
    return TicketChecker().run(
        ticket, instrument, portfolio_equity=portfolio_equity, now=now
    )


def ticket_from_row(row: dict[str, Any]) -> Ticket:
    """Build a Ticket from a decisions.csv row, for historical gate replay."""

    def ts(key: str) -> datetime | None:
        v = (row.get(key) or "").strip()
        if not v:
            return None
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None

    return Ticket(
        symbol=row.get("symbol", ""),
        side=row.get("side", "") or "long",
        entry_type=row.get("entry_type", "") or "limit",
        entry_price=_num(row.get("entry_price")) or 0.0,
        size=_num(row.get("size")) or 0.0,
        size_computed_raw=_num(row.get("size_computed_raw")) or 0.0,
        stop_price=_num(row.get("stop_price")),
        target_price=_num(row.get("target_price")),
        trail_rule=row.get("trail_rule", "") or "",
        time_stop_utc=ts("time_stop_utc"),
        max_hold_minutes=int(_num(row.get("max_hold_minutes")) or 0),
        falsifier_observable=row.get("falsifier_observable", "") or "",
        falsifier_level=_num(row.get("falsifier_level")),
        falsifier_horizon_utc=ts("falsifier_horizon_utc"),
        risk_currency=_num(row.get("risk_currency")) or 0.0,
        risk_pct_portfolio=_num(row.get("risk_pct_portfolio")) or 0.0,
        tif=row.get("tif", "") or "GTC",
        contract_month=row.get("contract_month", "") or "",
        modelled_cost_currency=_num(row.get("modelled_cost_currency")) or 0.0,
        edge_to_cost_ratio=_num(row.get("edge_to_cost_ratio")),
    )
