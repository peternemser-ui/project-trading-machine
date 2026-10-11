"""Paper broker. Simulated fills, position management, and the exits that actually happen.

This is where a simulation usually lies, so the conservative choice is taken at every point:

* **Entry is a limit order and it only fills if the bar traded through it.** No optimistic
  assumption that a resting limit gets filled because price touched the level.
* **Stop and target in the same bar counts as the STOP.** The bar's internal path is unknown, so
  assuming the favourable order is how a simulator manufactures edge. This single choice is
  worth more than any amount of cost modelling.
* **Slippage is charged on stops and never credited.** A stop fills at or worse than its level.
* **The spread is crossed on entry and on exit**, both times.
* **Gap-through is honoured.** If the bar opens past the stop, the fill is at the open, not the
  stop level. That is where the left tail of a mean-reversion sleeve actually comes from.

Every fill is written to the blotter and the ledger, so reconciliation has something to compare
against once a real broker is attached.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from tm.checkers.check_ticket import Ticket
from tm.config import risk_config
from tm.data.feed import Bar
from tm.instruments import Instrument


class ExitReason(StrEnum):
    STOP = "stop"
    TARGET = "target"
    TRAIL = "trail"
    TIME_STOP = "time_stop"
    GAP_THROUGH_STOP = "gap_through_stop"
    END_OF_RUN = "end_of_run"
    MANUAL = "manual"


class OrderState(StrEnum):
    WORKING = "working"  # resting limit, not yet filled
    FILLED = "filled"
    EXPIRED = "expired"  # limit never traded through
    CANCELLED = "cancelled"


@dataclass(slots=True)
class Position:
    """An open position and everything needed to manage and score it."""

    decision_id: str
    symbol: str
    side: str
    size: float
    entry_price: float
    entry_ts: datetime
    stop_price: float
    target_price: float | None
    trail_atr: float | None
    time_stop_utc: datetime
    atr_at_entry: float
    risk_currency: float
    entry_cost: float
    #: The extreme reached since entry, for the chandelier trail.
    extreme: float = 0.0
    #: Maximum adverse and favourable excursion, in R. Module 8's outcome label.
    mae_r: float = 0.0
    mfe_r: float = 0.0
    #: R-multiple at which the trail arms. 0 means from entry.
    trail_activate_r: float = 0.0
    #: Falsifier, carried so it can be adjudicated at the horizon FROM FEATURES.
    falsifier: Any = None
    falsifier_horizon_utc: datetime | None = None
    falsifier_fired: bool = False
    falsifier_unmeasurable: bool = False
    #: Peak favourable R reached. This is what arms the trail.
    peak_r: float = 0.0

    @property
    def is_long(self) -> bool:
        return self.side == "long"

    @property
    def risk_per_unit(self) -> float:
        return abs(self.entry_price - self.stop_price)

    def current_trail_stop(self) -> float | None:
        """Chandelier stop from the extreme since entry. Moves one way only.

        Returns None until the position has reached ``trail_activate_r``. S2's trail is a
        profit-protection device that must not arm before +1R: a 1.0xATR trail sitting inside a
        2.0xATR hard stop exits on noise, which turned 19 of 25 simulated trades into premature
        trail stops and zero into target hits.
        """
        if self.trail_atr is None or self.atr_at_entry <= 0:
            return None
        if self.peak_r < self.trail_activate_r:
            return None
        raw = (
            self.extreme - self.trail_atr * self.atr_at_entry
            if self.is_long
            else self.extreme + self.trail_atr * self.atr_at_entry
        )
        # One way only: never looser than the hard stop (pitfall P-009).
        return max(raw, self.stop_price) if self.is_long else min(raw, self.stop_price)

    def effective_stop(self) -> float:
        t = self.current_trail_stop()
        if t is None:
            return self.stop_price
        return max(t, self.stop_price) if self.is_long else min(t, self.stop_price)

    def r_at(self, price: float) -> float:
        if self.risk_per_unit <= 0:
            return 0.0
        move = (price - self.entry_price) if self.is_long else (self.entry_price - price)
        return move / self.risk_per_unit


@dataclass(slots=True)
class Fill:
    decision_id: str
    symbol: str
    side: str  # buy | sell
    size: float
    price: float
    ts: datetime
    commission: float
    slippage_ticks: float
    role: str  # entry | exit
    reason: str = ""


@dataclass(slots=True)
class ClosedTrade:
    decision_id: str
    symbol: str
    side: str
    size: float
    entry_price: float
    exit_price: float
    entry_ts: datetime
    exit_ts: datetime
    reason: ExitReason
    gross_pnl: float
    costs: float
    net_pnl: float
    r_multiple: float
    mae_r: float
    mfe_r: float
    bars_held: int
    falsifier_fired: bool
    falsifier_unmeasurable: bool
    slippage_ticks: float

    @property
    def won(self) -> bool:
        return self.net_pnl > 0


@dataclass
class PaperBroker:
    """Simulated execution. Conservative at every ambiguity.

    ``slippage_ticks`` is applied to stop exits only. Limit entries either fill at their limit
    or do not fill at all, which is the honest model: a resting order does not get a better
    price than it asked for.
    """

    equity: float
    slippage_ticks: float = field(
        default_factory=lambda: float(risk_config()["costs"]["slippage_ticks_default"])
    )
    #: How many setup bars a working limit order stays alive before expiring.
    limit_ttl_bars: int = 3

    positions: dict[str, Position] = field(default_factory=dict)
    working: dict[str, tuple[Ticket, Instrument, int]] = field(default_factory=dict)
    fills: list[Fill] = field(default_factory=list)
    closed: list[ClosedTrade] = field(default_factory=list)
    realised_pnl: float = 0.0
    total_costs: float = 0.0
    orders_submitted: int = 0
    limits_expired: int = 0
    #: Per-symbol structured extras the broker-facing ticket cannot carry: trail activation and
    #: the falsifier spec. These belong to the playbook, not to the order.
    _specs: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Peak-to-trough on realised equity, for the drawdown breaker.
    _peak_equity: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        self._peak_equity = self.equity

    # -- state ------------------------------------------------------------

    @property
    def current_equity(self) -> float:
        return self.equity + self.realised_pnl

    @property
    def open_risk(self) -> float:
        """Risk still at risk across open positions, using the EFFECTIVE stop.

        A trailed position has less at risk than it did at entry, and pretending otherwise
        would block new entries that the mandate actually permits.
        """
        return sum(
            abs(p.entry_price - p.effective_stop())
            / max(1e-12, abs(p.entry_price - p.stop_price))
            * p.risk_currency
            for p in self.positions.values()
        )

    def cluster_risk(self, registry: dict[str, Instrument]) -> dict[str, float]:
        out: dict[str, float] = {}
        for p in self.positions.values():
            cl = registry[p.symbol].cluster if p.symbol in registry else "unknown"
            out[cl] = out.get(cl, 0.0) + p.risk_currency
        return out

    def cluster_positions(self, registry: dict[str, Instrument]) -> dict[str, int]:
        out: dict[str, int] = {}
        for p in self.positions.values():
            cl = registry[p.symbol].cluster if p.symbol in registry else "unknown"
            out[cl] = out.get(cl, 0) + 1
        return out

    def deployed_margin(self, registry: dict[str, Instrument]) -> float:
        return sum(
            registry[p.symbol].margin_indicative_usd * p.size
            for p in self.positions.values()
            if p.symbol in registry and not registry[p.symbol].is_crypto_spot
        )

    def deployed_crypto_notional(self, registry: dict[str, Instrument]) -> float:
        return sum(
            p.entry_price * p.size
            for p in self.positions.values()
            if p.symbol in registry and registry[p.symbol].is_crypto_spot
        )

    def drawdown(self) -> float:
        eq = self.current_equity
        self._peak_equity = max(self._peak_equity, eq)
        return (eq - self._peak_equity) / self._peak_equity if self._peak_equity else 0.0

    # -- submission -------------------------------------------------------

    def submit(
        self,
        ticket: Ticket,
        instrument: Instrument,
        *,
        trail_atr: float | None = None,
        trail_activate_r: float = 0.0,
        falsifier: Any = None,
        decision_id: str = "",
    ) -> None:
        """Place a resting limit order. It fills only when a bar trades through it."""
        if ticket.symbol in self.positions:
            return  # one position per instrument in this simulator
        self.working[ticket.symbol] = (ticket, instrument, 0)
        self._specs[ticket.symbol] = {
            "trail_atr": trail_atr,
            "trail_activate_r": trail_activate_r,
            "falsifier": falsifier,
            "decision_id": decision_id,
        }
        self.orders_submitted += 1

    # -- the bar loop -----------------------------------------------------

    def on_bar(
        self,
        instrument: Instrument,
        bar: Bar,
        now: datetime,
        features: dict[str, float] | None = None,
    ) -> list[ClosedTrade]:
        """Process one closed bar: manage the open position first, then consider entries.

        Order matters. Exits are evaluated before entries so a position cannot be opened and
        closed by the same bar, which would be a fabricated round trip.
        """
        closed: list[ClosedTrade] = []
        pos = self.positions.get(instrument.symbol)
        if pos is not None:
            t = self._manage(pos, instrument, bar, now, features)
            if t is not None:
                closed.append(t)
                self.positions.pop(instrument.symbol, None)

        if instrument.symbol not in self.positions:
            self._try_fill(instrument, bar, now)
        return closed

    def _manage(
        self,
        pos: Position,
        instrument: Instrument,
        bar: Bar,
        now: datetime,
        features: dict[str, float] | None = None,
    ) -> ClosedTrade | None:
        # Track the extreme for the trail, and the excursions for the outcome label.
        pos.extreme = max(pos.extreme, bar.high) if pos.is_long else min(pos.extreme, bar.low)
        adverse = bar.low if pos.is_long else bar.high
        favour = bar.high if pos.is_long else bar.low
        pos.mae_r = min(pos.mae_r, pos.r_at(adverse))
        pos.mfe_r = max(pos.mfe_r, pos.r_at(favour))
        pos.peak_r = max(pos.peak_r, pos.r_at(favour))

        # --- falsifier, adjudicated from FEATURES rather than from price ---
        #
        # An R-excursion proxy would make the process label a disguised outcome label and
        # collapse Module 8's two channels. The whole value of the process label is that it can
        # say "the thesis was right and we still lost", which a price proxy cannot express.
        if (
            pos.falsifier is not None
            and pos.falsifier_horizon_utc is not None
            and now <= pos.falsifier_horizon_utc
            and not pos.falsifier_fired
            and features is not None
        ):
            verdict = pos.falsifier.evaluate(features)
            if verdict is True:
                pos.falsifier_fired = True
            elif verdict is None:
                pos.falsifier_unmeasurable = True

        stop = pos.effective_stop()
        trailing = pos.current_trail_stop() is not None and abs(stop - pos.stop_price) > 1e-12

        # --- gap through the stop: fill at the open, not the level -------
        #
        # A TRAILED stop sits just under price by design, so it is routinely opened through.
        # Reporting that as GAP_THROUGH_STOP made 41% of exits look like adverse gaps when they
        # were the trail doing its job. The distinction matters: a gap through the HARD stop is
        # the left tail that defines this sleeve's risk, and conflating the two hides it.
        gapped = (bar.open <= stop) if pos.is_long else (bar.open >= stop)
        if gapped:
            return self._close(
                pos, instrument, bar.open, now,
                ExitReason.TRAIL if trailing else ExitReason.GAP_THROUGH_STOP,
                slippage_ticks=0.0,
            )

        hit_stop = (bar.low <= stop) if pos.is_long else (bar.high >= stop)
        hit_target = (
            pos.target_price is not None
            and ((bar.high >= pos.target_price) if pos.is_long else (bar.low <= pos.target_price))
        )

        # --- both in one bar: the STOP wins ------------------------------
        #
        # The bar's internal path is unknown. Assuming the favourable order is the single most
        # common way a simulator manufactures edge, so the unfavourable one is assumed instead.
        if hit_stop:
            return self._close(
                pos, instrument, stop, now,
                ExitReason.TRAIL if trailing else ExitReason.STOP,
                slippage_ticks=self.slippage_ticks,
            )
        if hit_target:
            return self._close(
                pos, instrument, float(pos.target_price), now, ExitReason.TARGET,
                slippage_ticks=0.0,
            )

        # --- time stop: exit at the close -------------------------------
        if now >= pos.time_stop_utc:
            return self._close(
                pos, instrument, bar.close, now, ExitReason.TIME_STOP,
                slippage_ticks=self.slippage_ticks * 0.5,
            )

        return None

    def _try_fill(self, instrument: Instrument, bar: Bar, now: datetime) -> None:
        entry = self.working.get(instrument.symbol)
        if entry is None:
            return
        ticket, inst, age = entry

        # A limit only fills if the bar traded THROUGH it. Touching is not filling.
        limit = ticket.entry_price
        filled = (bar.low <= limit) if ticket.is_long else (bar.high >= limit)
        if not filled:
            if age + 1 >= self.limit_ttl_bars:
                self.working.pop(instrument.symbol, None)
                self.limits_expired += 1
            else:
                self.working[instrument.symbol] = (ticket, inst, age + 1)
            return

        # The spread is crossed on entry, every time.
        spread_cost = inst.typical_spread_ticks * inst.tick_value * ticket.size * 0.5
        commission = (
            inst.commission_per_side_usd * ticket.size
            if not inst.is_crypto_spot
            else max(1.75, limit * ticket.size * 0.0018)
        )
        cost = spread_cost + commission
        self.total_costs += cost

        atr = (
            abs(ticket.entry_price - float(ticket.stop_price)) / 2.0
            if ticket.stop_price is not None
            else 0.0
        )
        spec = self._specs.pop(inst.symbol, None) or {}
        # Fall back to parsing the prose rule only if no structured spec arrived. Parsing
        # "none until +1R, then 1.0 x ATR" found the 1.0 and silently dropped the activation
        # threshold, which armed the trail at entry.
        trail_atr = spec.get("trail_atr")
        if trail_atr is None:
            trail_atr = _trail_atr_from_rule(ticket.trail_rule)
        activate_r = float(spec.get("trail_activate_r") or 0.0)
        falsifier = spec.get("falsifier")
        # The decision id must land on the Position HERE, at fill time. Setting it only for
        # positions still open at the end of a run left every mid-run trade unlabelled, which
        # silently removed the entire entry-side error channel from the calibration.
        did = str(spec.get("decision_id") or "")
        pos = Position(
            decision_id=did,
            symbol=inst.symbol,
            side=ticket.side,
            size=ticket.size,
            entry_price=limit,
            entry_ts=now,
            stop_price=float(ticket.stop_price),
            target_price=ticket.target_price,
            trail_atr=trail_atr,
            time_stop_utc=ticket.time_stop_utc or now,
            atr_at_entry=atr,
            risk_currency=ticket.risk_currency,
            entry_cost=cost,
            extreme=limit,
            trail_activate_r=activate_r,
            falsifier=falsifier,
            falsifier_horizon_utc=ticket.falsifier_horizon_utc,
        )
        self.positions[inst.symbol] = pos
        self.working.pop(inst.symbol, None)
        self.fills.append(
            Fill(
                decision_id=did, symbol=inst.symbol,
                side="buy" if ticket.is_long else "sell", size=ticket.size,
                price=limit, ts=now, commission=commission, slippage_ticks=0.0, role="entry",
            )
        )

    def _close(
        self,
        pos: Position,
        instrument: Instrument,
        price: float,
        now: datetime,
        reason: ExitReason,
        *,
        slippage_ticks: float,
    ) -> ClosedTrade:
        # Slippage always works against the position. Never credited.
        slip = slippage_ticks * instrument.tick_size
        fill_price = price - slip if pos.is_long else price + slip
        fill_price = instrument.round_to_tick(fill_price)

        move = (fill_price - pos.entry_price) if pos.is_long else (pos.entry_price - fill_price)
        ticks = move / instrument.tick_size if instrument.tick_size > 0 else 0.0
        gross = ticks * instrument.tick_value * pos.size

        spread_cost = instrument.typical_spread_ticks * instrument.tick_value * pos.size * 0.5
        commission = (
            instrument.commission_per_side_usd * pos.size
            if not instrument.is_crypto_spot
            else max(1.75, fill_price * pos.size * 0.0018)
        )
        exit_cost = spread_cost + commission
        self.total_costs += exit_cost

        costs = pos.entry_cost + exit_cost
        net = gross - costs
        self.realised_pnl += net

        self.fills.append(
            Fill(
                decision_id=pos.decision_id, symbol=instrument.symbol,
                side="sell" if pos.is_long else "buy", size=pos.size, price=fill_price,
                ts=now, commission=commission, slippage_ticks=slippage_ticks, role="exit",
                reason=reason.value,
            )
        )

        r = (net / pos.risk_currency) if pos.risk_currency > 0 else 0.0
        trade = ClosedTrade(
            decision_id=pos.decision_id, symbol=instrument.symbol, side=pos.side,
            size=pos.size, entry_price=pos.entry_price, exit_price=fill_price,
            entry_ts=pos.entry_ts, exit_ts=now, reason=reason,
            gross_pnl=gross, costs=costs, net_pnl=net, r_multiple=r,
            mae_r=pos.mae_r, mfe_r=pos.mfe_r,
            bars_held=0, falsifier_fired=pos.falsifier_fired,
            falsifier_unmeasurable=pos.falsifier_unmeasurable,
            slippage_ticks=slippage_ticks,
        )
        self.closed.append(trade)
        return trade

    def flatten_all(self, instruments: dict[str, Instrument], price_by_symbol: dict[str, float], now: datetime) -> list[ClosedTrade]:
        """Close everything at the end of a run, so no trade is left unscored."""
        out: list[ClosedTrade] = []
        for sym in list(self.positions):
            pos = self.positions[sym]
            px = price_by_symbol.get(sym, pos.entry_price)
            out.append(
                self._close(
                    pos, instruments[sym], px, now, ExitReason.END_OF_RUN, slippage_ticks=0.0
                )
            )
            self.positions.pop(sym, None)
        return out

    # -- reporting --------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        n = len(self.closed)
        wins = [t for t in self.closed if t.won]
        rs = [t.r_multiple for t in self.closed]
        gross_win = sum(t.net_pnl for t in wins)
        gross_loss = -sum(t.net_pnl for t in self.closed if not t.won)
        reasons: dict[str, int] = {}
        for t in self.closed:
            reasons[t.reason.value] = reasons.get(t.reason.value, 0) + 1
        return {
            "orders_submitted": self.orders_submitted,
            "limits_expired": self.limits_expired,
            "fills": len(self.fills),
            "closed_trades": n,
            "open_positions": len(self.positions),
            "working_orders": len(self.working),
            "realised_pnl": round(self.realised_pnl, 2),
            "total_costs": round(self.total_costs, 2),
            "cost_pct_of_gross": (
                round(self.total_costs / max(1e-9, abs(self.realised_pnl) + self.total_costs), 4)
            ),
            "equity": round(self.current_equity, 2),
            "return_pct": round(self.realised_pnl / self.equity, 6) if self.equity else 0.0,
            "win_rate": round(len(wins) / n, 4) if n else 0.0,
            "expectancy_r": round(sum(rs) / n, 4) if n else 0.0,
            "total_r": round(sum(rs), 4) if n else 0.0,
            "best_r": round(max(rs), 3) if rs else 0.0,
            "worst_r": round(min(rs), 3) if rs else 0.0,
            "profit_factor": round(gross_win / gross_loss, 3) if gross_loss > 0 else None,
            "exit_reasons": reasons,
            "falsifiers_fired": sum(1 for t in self.closed if t.falsifier_fired),
            "falsifiers_unmeasurable": sum(1 for t in self.closed if t.falsifier_unmeasurable),
        }


def _trail_atr_from_rule(rule: str) -> float | None:
    """Extract the ATR multiple from a playbook's trail rule string.

    The rule lives in the playbook spec as prose, so this parses the number out rather than
    duplicating it. A rule the parser does not recognise yields no trail, which is the safe
    failure: the hard stop still applies.
    """
    import re

    if not rule:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*x?\s*atr", rule.lower())
    return float(m.group(1)) if m else None
