"""Core unit tests: config invariants, registry, calendars, store, ledger, throttle.

These cover the plumbing that everything else assumes is correct. A bug here is not a bad trade,
it is every trade being subtly wrong.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tm import instruments as I
from tm.config import capital_envelope, gate_config, risk_config
from tm.data import calendars as C
from tm.data.store import (
    DataIntegrityError,
    Timeframe,
    integrity,
    normalise,
    read_bars,
    write_bars,
)
from tm.data.throttle import HistoricalRequest, PacingLimits, PacingViolation, Throttle, request_key
from tm.ledger import store as L
from tm.ledger.schemas import DECISIONS_COLUMNS, LEDGER_FILES, STARTS_EMPTY_COLUMNS

from ..conftest import make_bars

# --- config ---------------------------------------------------------------


def test_envelope_invariants_hold():
    env = capital_envelope()
    assert env.reserve_pct + env.deployment_cap_pct == pytest.approx(1.0)
    assert env.risk_min_pct <= env.risk_base_pct <= env.risk_max_pct
    assert env.risk_max_pct <= env.open_heat_max_pct
    assert env.cluster_heat_max_pct <= env.open_heat_max_pct
    assert 0 < env.kelly_cap_fraction <= 1.0


def test_config_hash_is_stable_and_recorded():
    a, b = risk_config().content_hash, risk_config().content_hash
    assert a == b and len(a) == 16


def test_all_three_gate_panels_load():
    for ac in ("futures", "fx", "crypto"):
        cfg = gate_config(ac)
        assert cfg["asset_class"] == ac
        assert "hard_stops" in cfg.data
        assert "risk_budget" in cfg.data


def test_unknown_asset_class_is_refused():
    with pytest.raises(ValueError, match="Unknown asset class"):
        gate_config("equities")


def test_crypto_gate_prefers_futures_and_caps_spot():
    c = gate_config("crypto")
    assert c["routing"]["prefer_futures"] is True
    assert c["spot_controls"]["size_multiplier"] == 0.5
    assert c["spot_controls"]["flatten_untracked_positions"] is True
    assert "watchdog_not_alive" in c["hard_stops"]


# --- registry -------------------------------------------------------------


def test_registry_loads_and_is_internally_consistent():
    reg = I.registry()
    assert len(reg) >= 10
    for sym, inst in reg.items():
        assert inst.symbol == sym
        assert inst.tick_size > 0
        assert inst.tick_value > 0
        assert inst.spec_implausible() is None, f"{sym}: {inst.spec_implausible()}"


def test_nothing_is_tradeable_until_specs_are_verified():
    """spec_verified starts 'no' for everything; that is the designed state."""
    assert not any(i.tradeable for i in I.registry().values())


def test_crypto_spot_has_no_native_stops():
    """The load-bearing venue fact. If this ever flips, the watchdog design changes."""
    assert I.get("BTC").has_native_stops is False
    assert I.get("ETH").has_native_stops is False
    assert I.get("MBT").has_native_stops is True
    assert I.get("BTI").has_native_stops is True


def test_only_four_instruments_are_genuinely_24_7():
    syms = {i.symbol for i in I.always_open()}
    assert syms == {"BTI", "ETI", "BTC", "ETH"}


def test_unknown_symbol_is_a_hard_refusal():
    with pytest.raises(KeyError, match="not in the instrument registry"):
        I.get("TSLA")


@pytest.mark.parametrize(
    "sym,price,expected",
    [("MES", 6700.37, 6700.25), ("M2K", 2410.37, 2410.4), ("SIL", 31.2379, 31.24), ("MGC", 4000.07, 4000.1)],
)
def test_tick_rounding(sym, price, expected):
    assert I.get(sym).round_to_tick(price) == pytest.approx(expected)


def test_tick_rounding_directions():
    mes = I.get("MES")
    assert mes.round_to_tick(6700.30, direction="down") == pytest.approx(6700.25)
    assert mes.round_to_tick(6700.30, direction="up") == pytest.approx(6700.50)
    assert mes.round_to_tick(6700.25, direction="down") == pytest.approx(6700.25)


def test_tick_rounding_is_idempotent():
    for sym in ("MES", "M2K", "SIL", "M6E", "MCL"):
        inst = I.get(sym)
        for p in (inst.indicative_price_usd * f for f in (0.9, 1.0, 1.1)):
            once = inst.round_to_tick(p)
            assert inst.round_to_tick(once) == pytest.approx(once)


def test_risk_per_contract_matches_hand_calculation():
    # MES: 10 points / 0.25 tick = 40 ticks x USD 1.25 = USD 50
    assert I.get("MES").risk_per_contract(6700.0, 6690.0) == pytest.approx(50.0)
    # M2K: 10 points / 0.10 tick = 100 ticks x USD 0.50 = USD 50
    assert I.get("M2K").risk_per_contract(2400.0, 2390.0) == pytest.approx(50.0)


def test_crypto_spot_cost_reflects_the_published_minimum():
    """Phase 1 acceptance test 4: the cost model reproduces IBKR's published crypto pricing."""
    btc = I.get("BTC")
    # A small order is dominated by the USD 1.75 per-order minimum.
    assert btc.round_trip_cost(notional=200.0) / 200.0 > 0.015
    # At USD 1,500+ the percentage model takes over and the rate stabilises.
    big = btc.round_trip_cost(notional=5000.0) / 5000.0
    bigger = btc.round_trip_cost(notional=20000.0) / 20000.0
    assert big == pytest.approx(bigger, abs=2e-4)
    assert 0.003 < big < 0.005


def test_crypto_spot_cost_requires_notional():
    with pytest.raises(ValueError, match="notional"):
        I.get("BTC").round_trip_cost()


# --- calendars ------------------------------------------------------------


@pytest.mark.parametrize(
    "sym,ts,expect_open,label",
    [
        ("MES", "2026-10-07 14:30:00Z", True, "open_liquid"),
        ("MES", "2026-10-07 21:30:00Z", False, "closed_halt"),
        ("MES", "2026-10-10 12:00:00Z", False, "closed_weekend"),
        ("MES", "2026-10-11 21:30:00Z", False, "closed_weekend"),
        ("MES", "2026-12-25 15:00:00Z", False, "closed_holiday"),
        ("MES", "2026-11-27 15:00:00Z", True, "open_thin"),
        ("BTC", "2026-10-10 12:00:00Z", True, "open_thin"),
        ("BTI", "2026-10-09 21:30:00Z", False, "maintenance"),
        ("BTI", "2026-10-10 12:00:00Z", True, "open_thin"),
        ("M6E", "2026-10-09 20:30:00Z", False, "closed_weekend"),
    ],
)
def test_session_states(sym, ts, expect_open, label):
    st = C.session_state(I.get(sym), pd.Timestamp(ts))
    assert st.is_open is expect_open
    assert st.label == label


def test_naive_timestamp_is_refused():
    """Assuming a timezone is how a backtest trades a closed market."""
    from datetime import datetime

    with pytest.raises(ValueError, match="Naive timestamp"):
        C.session_state(I.get("MES"), datetime(2026, 10, 7, 14, 30))


def test_dates_outside_the_maintained_calendar_are_refused():
    with pytest.raises(C.CalendarRangeError, match="outside the maintained"):
        C.session_state(I.get("MES"), pd.Timestamp("2031-01-06 15:00Z"))


def test_crypto_is_open_every_hour_of_a_full_week():
    """The 24/7 claim, checked rather than asserted."""
    btc = I.get("BTC")
    ts = pd.date_range("2026-10-05 00:00Z", "2026-10-11 23:00Z", freq="1h", tz="UTC")
    closed = [t for t in ts if not C.session_state(btc, t).is_open]
    assert closed == [], f"crypto spot was closed at {closed[:3]}"


def test_globex_is_closed_for_roughly_a_fifth_of_the_week():
    """The honest counterpart: 'near 24/5' is not 24/7."""
    mes = I.get("MES")
    ts = pd.date_range("2026-10-05 00:00Z", "2026-10-11 23:00Z", freq="1h", tz="UTC")
    closed = sum(1 for t in ts if not C.session_state(mes, t).is_open)
    assert 40 <= closed <= 60, f"{closed} of {len(ts)} hours closed"


def test_roll_window_detection():
    mes = I.get("MES")
    assert C.in_roll_window(mes, pd.Timestamp("2026-12-16 15:00Z")) is True
    assert C.in_roll_window(mes, pd.Timestamp("2026-10-07 15:00Z")) is False


def test_third_friday():
    assert C._third_friday(2026, 12) == pd.Timestamp("2026-12-18").date()
    assert C._third_friday(2026, 3) == pd.Timestamp("2026-03-20").date()


def test_unknown_roll_rule_is_refused():
    from dataclasses import replace

    bad = replace(I.get("MES"), contract_month_rule="every_tuesday")
    with pytest.raises(KeyError, match="unknown contract_month_rule"):
        C.roll_months(bad)


# --- bar store ------------------------------------------------------------


def test_normalise_is_canonical():
    bars = make_bars(n=400)
    out = normalise(bars, symbol="MES", timeframe=Timeframe.H1)
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert str(out["ts"].dt.tz) == "UTC"
    assert out["ts"].is_monotonic_increasing
    assert not out["ts"].duplicated().any()


def test_missing_columns_are_refused():
    bars = make_bars(n=300).drop(columns=["volume"])
    with pytest.raises(DataIntegrityError, match="missing columns"):
        normalise(bars, symbol="MES", timeframe=Timeframe.H1)


def test_ohlc_violations_are_detected_not_repaired():
    bars = make_bars(n=300).copy()
    bars.loc[10, "high"] = bars.loc[10, "low"] - 5.0
    rep = integrity(bars, symbol="MES", timeframe=Timeframe.H1)
    assert not rep.clean
    assert rep.n_ohlc_violations >= 1
    assert "OHLC violations" in "; ".join(rep.problems())


def test_write_refuses_dirty_data(tmp_path, monkeypatch):
    monkeypatch.setenv("TM_LEDGER_ROOT", str(tmp_path))
    bars = make_bars(n=300).copy()
    bars.loc[5, "high"] = bars.loc[5, "low"] - 1.0
    with pytest.raises(DataIntegrityError, match="refusing to write"):
        write_bars("ZZTEST", Timeframe.H1, bars, overwrite=True)


def test_missing_series_raises_rather_than_returning_empty():
    with pytest.raises(FileNotFoundError, match="Insufficient history is a gate"):
        read_bars("NOSUCH", Timeframe.H1)


def test_duplicate_timestamps_are_deduplicated_last_wins():
    bars = make_bars(n=300)
    dup = pd.concat([bars, bars.iloc[[100]]], ignore_index=True)
    out = normalise(dup, symbol="MES", timeframe=Timeframe.H1)
    assert len(out) == len(bars)


def test_timeframe_tiers_are_assigned():
    assert Timeframe.D1.tier == "context"
    assert Timeframe.H4.tier == "context"
    assert Timeframe.H1.tier == "setup"
    assert Timeframe.M15.tier == "setup"
    assert Timeframe.M5.tier == "trigger"
    assert Timeframe.M1.tier == "trigger"


# --- ledger ---------------------------------------------------------------


def test_all_ledger_files_create_with_frozen_headers():
    for name in LEDGER_FILES:
        L.ensure_exists(name)
        L.verify_header(name)
    assert L.count_rows("decisions.csv") == 0


def test_unknown_column_is_refused_not_dropped():
    L.ensure_exists("decisions.csv")
    with pytest.raises(KeyError, match="unknown columns"):
        L.append_row("decisions.csv", {"decision_id": "x", "nonexistent_field": 1})


def test_header_drift_is_detected():
    p = L.ensure_exists("decisions.csv")
    p.write_text("decision_id,ts_utc,WRONG\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match the frozen schema"):
        L.verify_header("decisions.csv")


def test_label_columns_start_empty():
    """The empty falsifier-outcome column is what converts opinions into a track record."""
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "symbol": "MES", "action": "no_trade"})
    row = L.read_rows("decisions.csv")[0]
    for col in STARTS_EMPTY_COLUMNS:
        assert row[col] == "", f"{col} should start empty, got {row[col]!r}"


def test_fill_labels_refuses_non_label_columns():
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "symbol": "MES"})
    with pytest.raises(KeyError, match="may only write adjudicable label columns"):
        L.fill_labels(did, {"size": 99})


def test_fill_labels_refuses_silent_overwrite():
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "symbol": "MES"})
    L.fill_labels(did, {"process_label": "confirmed"})
    with pytest.raises(ValueError, match="already"):
        L.fill_labels(did, {"process_label": "refuted"})
    # Explicit re-adjudication is permitted and must be deliberate.
    L.fill_labels(did, {"process_label": "refuted"}, allow_overwrite=True)
    assert L.read_rows("decisions.csv")[0]["process_label"] == "refuted"


def test_fill_comments_only_touches_operator_columns():
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "symbol": "MES"})
    L.fill_comments(did, {"operator_comment": "looked thin to me"})
    assert L.read_rows("decisions.csv")[0]["operator_comment"] == "looked thin to me"
    with pytest.raises(KeyError, match="operator-owned"):
        L.fill_comments(did, {"stop_price": 1.0})


def test_float_formatting_is_deterministic():
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "entry_price": 1.0 / 3.0, "size": 2})
    row = L.read_rows("decisions.csv")[0]
    assert row["entry_price"] == "0.3333333333"
    assert row["size"] == "2"


def test_nan_is_written_as_empty_not_the_string_nan():
    did = L.new_decision_id()
    L.append_row("decisions.csv", {"decision_id": did, "outcome_r": float("nan")})
    assert L.read_rows("decisions.csv")[0]["outcome_r"] == ""


def test_decisions_schema_includes_every_required_group():
    cols = set(DECISIONS_COLUMNS)
    for required in (
        "s2_tradeability", "load_bearing_convention", "undiscriminable",
        "falsifier_observable", "falsifier_outcome", "time_stop_utc", "stop_price",
        "counterfactual_r", "operator_comment", "gates_fired", "risk_config_hash",
        "scan_id", "mtf_context_state", "verifier_agreed", "process_label",
    ):
        assert required in cols, f"frozen schema is missing {required}"


# --- throttle -------------------------------------------------------------


def test_throttle_enforces_requests_per_second():
    clock = {"t": 0.0}
    th = Throttle(
        limits=PacingLimits(requests_per_second=10.0),
        clock=lambda: clock["t"],
        sleep=lambda s: clock.__setitem__("t", clock["t"] + s),
    )
    for _ in range(10):
        th.acquire()
    assert th.wait_time() > 0.0


def test_identical_historical_request_is_cooled_down():
    clock = {"t": 0.0}
    th = Throttle(clock=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
    key = request_key("MES", "1 hour", "1 Y", "20260101 00:00:00")
    with HistoricalRequest(th, key):
        pass
    assert th.wait_time(historical=True, request_key=key) > 15.0
    assert th.wait_time(historical=True, request_key=request_key("MNQ", "1 hour", "1 Y", "x")) == 0.0


def test_leaked_historical_request_surfaces_as_a_violation():
    """An unreleased request must raise, not hang forever."""
    th = Throttle(limits=PacingLimits(max_concurrent_historical=2))
    th.acquire(historical=True, request_key="a")
    th.acquire(historical=True, request_key="b")
    with pytest.raises(PacingViolation, match="already open"):
        th.wait_time(historical=True, request_key="c")


def test_historical_request_context_manager_releases():
    th = Throttle(limits=PacingLimits(max_concurrent_historical=1))
    with HistoricalRequest(th, "k1"):
        assert th.open_historical == 1
    assert th.open_historical == 0
    with HistoricalRequest(th, "k2"):
        pass  # would raise if the first had leaked
