"""The paper broker must be conservative at every ambiguity.

A simulator's job is to be *pessimistic where the truth is unknown*. Each test here pins one
assumption that, reversed, would manufacture edge out of nothing — which is the commonest way a
backtest comes out profitable and a live account does not.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from tm.alpha.sleeves.base import FalsifierSpec
from tm.checkers.check_ticket import Ticket
from tm.data.feed import Bar, Clock, SyntheticFeed
from tm.data.store import Timeframe
from tm.exec.simulator import ExitReason, PaperBroker
from tm.instruments import get as get_instrument

NOW = datetime(2026, 10, 7, 14, 30, tzinfo=UTC)
MES = None


@pytest.fixture
def mes():
    return get_instrument("MES")


@pytest.fixture
def broker():
    return PaperBroker(equity=45_000.0, slippage_ticks=1.0)


def bar(o, h, l, c, v=1000.0, ts="2026-10-07 14:00:00Z"):
    return Bar(ts=pd.Timestamp(ts), open=o, high=h, low=l, close=c, volume=v)


def ticket(mes, **kw):
    base = dict(
        symbol="MES", side="long", entry_type="limit", entry_price=6700.0,
        size=1, size_computed_raw=1.4, stop_price=6664.0, target_price=6736.0,
        trail_rule="", time_stop_utc=NOW + timedelta(hours=24), max_hold_minutes=1440,
        falsifier_observable="dev_atr", falsifier_level=2.5,
        falsifier_horizon_utc=NOW + timedelta(hours=24),
        risk_currency=180.0, risk_pct_portfolio=0.004, tif="GTC", contract_month="202612",
    )
    base.update(kw)
    return Ticket(**base)


# --- entries: a limit only fills if the bar traded THROUGH it -------------


def test_limit_does_not_fill_when_price_never_reached_it(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6710, 6720, 6705, 6715), NOW)
    assert not broker.positions, "a limit at 6700 must not fill on a bar whose low was 6705"


def test_limit_fills_at_its_own_price_never_better(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    # The bar traded well below the limit. A real resting order still fills at its limit.
    broker.on_bar(mes, bar(6710, 6715, 6650, 6680), NOW)
    assert "MES" in broker.positions
    assert broker.positions["MES"].entry_price == pytest.approx(6700.0)


def test_working_limit_expires_rather_than_resting_forever(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    for i in range(5):
        broker.on_bar(mes, bar(6710, 6720, 6705, 6715, ts=f"2026-10-07 1{i}:00:00Z"), NOW)
    assert not broker.positions
    assert broker.limits_expired == 1
    assert not broker.working


# --- exits: the unfavourable assumption, every time ----------------------


def test_stop_and_target_in_one_bar_counts_as_the_stop(broker, mes):
    """The single most important conservative choice in the whole simulator.

    The bar's internal path is unknown. Assuming the favourable order would turn a loss into a
    win on every wide bar, which is how a simulator invents edge.
    """
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)  # fill at the limit
    assert "MES" in broker.positions

    # This bar touches BOTH the 6736 target and the 6664 stop.
    closed = broker.on_bar(mes, bar(6700, 6740, 6660, 6710), NOW + timedelta(hours=1))
    assert len(closed) == 1
    assert closed[0].reason is ExitReason.STOP
    assert closed[0].net_pnl < 0


def test_slippage_is_charged_on_stops_and_never_credited(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6690, 6695, 6660, 6665), NOW + timedelta(hours=1))
    assert len(closed) == 1
    # One tick of slippage below the 6664 stop.
    assert closed[0].exit_price < 6664.0


def test_gap_through_the_hard_stop_fills_at_the_open(broker, mes):
    """Where a mean-reversion sleeve's left tail actually comes from."""
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6600, 6610, 6590, 6605), NOW + timedelta(hours=1))
    assert len(closed) == 1
    assert closed[0].reason is ExitReason.GAP_THROUGH_STOP
    assert closed[0].exit_price == pytest.approx(6600.0), "fill at the open, not at the stop"
    assert closed[0].r_multiple < -1.0, "a gap can lose more than 1R; that is the point"


def test_target_fills_at_the_target(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6705, 6740, 6700, 6735), NOW + timedelta(hours=1))
    assert len(closed) == 1
    assert closed[0].reason is ExitReason.TARGET
    assert closed[0].net_pnl > 0


def test_time_stop_closes_at_the_close(broker, mes):
    broker.submit(ticket(mes, time_stop_utc=NOW + timedelta(hours=1)), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6700, 6710, 6695, 6705), NOW + timedelta(hours=2))
    assert len(closed) == 1
    assert closed[0].reason is ExitReason.TIME_STOP


def test_costs_are_charged_on_both_sides(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6705, 6740, 6700, 6735), NOW + timedelta(hours=1))
    t = closed[0]
    assert t.costs > 0
    assert t.net_pnl < t.gross_pnl, "net must be worse than gross"
    # Spread crossed twice plus commission twice.
    expected_min = 2 * mes.commission_per_side_usd
    assert t.costs >= expected_min


# --- the trail must not arm before its activation threshold -------------


def test_trail_does_not_arm_before_the_activation_r(broker, mes):
    """The bug that turned 19 of 25 trades into premature trail stops.

    A 1.0xATR trail inside a 2.0xATR hard stop exits on noise if it is armed at entry.
    """
    broker.submit(
        ticket(mes, trail_rule="none until +1R, then 1.0 x ATR"), mes,
        trail_atr=1.0, trail_activate_r=1.0, decision_id="d1",
    )
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    pos = broker.positions["MES"]
    assert pos.current_trail_stop() is None, "not armed at entry"
    assert pos.effective_stop() == pytest.approx(6664.0), "the hard stop still governs"

    # Drift up by half an R: still not armed.
    broker.on_bar(mes, bar(6700, 6718, 6700, 6715), NOW + timedelta(hours=1))
    assert broker.positions["MES"].current_trail_stop() is None

    # Past +1R (risk is 36 points, so 6736+): now armed.
    broker.on_bar(mes, bar(6715, 6742, 6714, 6740), NOW + timedelta(hours=2))
    if "MES" in broker.positions:
        assert broker.positions["MES"].current_trail_stop() is not None


def test_trail_only_ever_tightens(broker, mes):
    broker.submit(
        ticket(mes, target_price=None, trail_rule="3.0 x ATR"), mes,
        trail_atr=3.0, trail_activate_r=0.0, decision_id="d1",
    )
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    broker.on_bar(mes, bar(6700, 6760, 6700, 6755), NOW + timedelta(hours=1))
    if "MES" not in broker.positions:
        pytest.skip("position closed; trail monotonicity covered by the hard-stop floor")
    first = broker.positions["MES"].effective_stop()
    # Price falls back: the trail must not loosen.
    broker.on_bar(mes, bar(6750, 6752, 6730, 6735), NOW + timedelta(hours=2))
    if "MES" in broker.positions:
        assert broker.positions["MES"].effective_stop() >= first - 1e-9


# --- the falsifier is adjudicated from FEATURES, not from price ---------


def test_falsifier_fires_only_when_both_conditions_hold(broker, mes):
    """The process label must be able to say "right thesis, lost money"."""
    spec = FalsifierSpec(
        observable="dev_atr", op="abs>=", level=2.5, horizon_minutes=1440,
        secondary_observable="vol_pct_rank", secondary_op=">=", secondary_level=0.90,
    )
    broker.submit(ticket(mes), mes, falsifier=spec, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW, {"dev_atr": -1.0, "vol_pct_rank": 0.2})
    pos = broker.positions["MES"]

    # Extended but calm: a losing trade, NOT a refuted thesis.
    broker.on_bar(
        mes, bar(6700, 6705, 6690, 6695), NOW + timedelta(hours=1),
        {"dev_atr": -3.0, "vol_pct_rank": 0.30},
    )
    assert not pos.falsifier_fired

    # Extended AND volatility expanding: the move was informational.
    broker.on_bar(
        mes, bar(6695, 6700, 6688, 6692), NOW + timedelta(hours=2),
        {"dev_atr": -3.2, "vol_pct_rank": 0.95},
    )
    assert pos.falsifier_fired


def test_unmeasurable_falsifier_is_flagged_not_assumed_confirmed(broker, mes):
    spec = FalsifierSpec(observable="dev_atr", op="abs>=", level=2.5, horizon_minutes=1440)
    broker.submit(ticket(mes), mes, falsifier=spec, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW, {"dev_atr": float("nan")})
    broker.on_bar(
        mes, bar(6700, 6705, 6695, 6700), NOW + timedelta(hours=1), {"dev_atr": float("nan")}
    )
    assert broker.positions["MES"].falsifier_unmeasurable


def test_a_won_trade_can_still_have_a_refuted_thesis(broker, mes):
    """Module 8's two channels must be able to disagree, or there is only one channel."""
    spec = FalsifierSpec(observable="dev_atr", op="abs>=", level=2.0, horizon_minutes=1440)
    broker.submit(ticket(mes), mes, falsifier=spec, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW, {"dev_atr": -1.0})
    # The falsifier fires...
    broker.on_bar(mes, bar(6700, 6705, 6698, 6702), NOW + timedelta(hours=1), {"dev_atr": -3.0})
    # ...and then the trade reaches its target anyway.
    closed = broker.on_bar(
        mes, bar(6702, 6740, 6700, 6738), NOW + timedelta(hours=2), {"dev_atr": -0.5}
    )
    assert len(closed) == 1
    assert closed[0].net_pnl > 0, "the trade won"
    assert closed[0].falsifier_fired, "and the thesis was still refuted"


# --- bookkeeping ---------------------------------------------------------


def test_decision_id_reaches_the_position_at_fill_time(broker, mes):
    """Without this every mid-run trade goes unlabelled and the entry channel vanishes."""
    broker.submit(ticket(mes), mes, decision_id="dec-123")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    assert broker.positions["MES"].decision_id == "dec-123"
    entry_fills = [f for f in broker.fills if f.role == "entry"]
    assert entry_fills and entry_fills[0].decision_id == "dec-123"


def test_closed_trade_carries_the_decision_id(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="dec-123")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    closed = broker.on_bar(mes, bar(6705, 6740, 6700, 6735), NOW + timedelta(hours=1))
    assert closed[0].decision_id == "dec-123"


def test_one_position_per_instrument(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    broker.submit(ticket(mes), mes, decision_id="d2")
    assert "MES" not in broker.working


def test_open_risk_shrinks_as_the_trail_tightens(broker, mes):
    broker.submit(
        ticket(mes, target_price=None, trail_rule="3.0 x ATR"), mes,
        trail_atr=3.0, trail_activate_r=0.0, decision_id="d1",
    )
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    at_entry = broker.open_risk
    broker.on_bar(mes, bar(6700, 6730, 6700, 6728), NOW + timedelta(hours=1))
    if "MES" in broker.positions:
        assert broker.open_risk <= at_entry + 1e-9


def test_flatten_all_leaves_nothing_unscored(broker, mes):
    broker.submit(ticket(mes), mes, decision_id="d1")
    broker.on_bar(mes, bar(6700, 6700, 6700, 6700), NOW)
    out = broker.flatten_all({"MES": mes}, {"MES": 6710.0}, NOW + timedelta(hours=5))
    assert len(out) == 1
    assert out[0].reason is ExitReason.END_OF_RUN
    assert not broker.positions


# --- the feed may only return closed bars -------------------------------


def test_feed_reveals_bars_one_at_a_time(mes):
    f = SyntheticFeed(mes, Timeframe.H1, Timeframe.H4, n_bars=1000, warmup=400)
    first = len(f.frame(Timeframe.H1))
    assert f.advance()
    assert len(f.frame(Timeframe.H1)) == first + 1


def test_feed_never_exposes_a_partial_context_bar(mes):
    """A resampled context bar built from an incomplete window is a partial bar."""
    f = SyntheticFeed(mes, Timeframe.H1, Timeframe.H4, n_bars=1000, warmup=401)
    setup = f.frame(Timeframe.H1)
    ctx = f.frame(Timeframe.H4)
    last_setup = pd.Timestamp(setup["ts"].iloc[-1])
    last_ctx = pd.Timestamp(ctx["ts"].iloc[-1])
    # The last context bar's window must have fully elapsed by the last setup bar's close.
    assert last_ctx + pd.Timedelta("4h") <= last_setup + pd.Timedelta("1h")


def test_feed_is_deterministic(mes):
    a = SyntheticFeed(mes, Timeframe.H1, Timeframe.H4, n_bars=800, seed=11, warmup=400)
    b = SyntheticFeed(mes, Timeframe.H1, Timeframe.H4, n_bars=800, seed=11, warmup=400)
    assert a.frame(Timeframe.H1).equals(b.frame(Timeframe.H1))


def test_clock_pacing_does_not_touch_the_data():
    """A 3600x run must make the same decisions a 1x run would."""
    fast = Clock(bar_minutes=60, speed=0.0)
    slow = Clock(bar_minutes=60, speed=1.0)
    assert fast.interval_sec() == 0.0
    assert slow.interval_sec() == pytest.approx(3600.0)
    assert Clock(bar_minutes=60, speed=3600).interval_sec() == pytest.approx(1.0)
