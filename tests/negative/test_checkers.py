"""The five checkers must REFUSE. These are the tests that matter most.

Until this suite existed, every hard rule H1-H15 was `[PROSE-ONLY]` in the doctrine, which is an
honest label for "aspirational". A checker with no negative test is in the same position: it
looks like enforcement and has never been shown to refuse anything.

Each test names the rule it defends.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from tm.checkers import (
    Brief,
    BriefRefused,
    GateInputs,
    Ticket,
    check_brief,
    check_decision,
    check_gates,
    check_thesis,
    check_ticket,
    emit_brief,
)
from tm.instruments import get as get_instrument

NOW = datetime(2026, 10, 7, 14, 30, tzinfo=UTC)
EQUITY = 45_000.0


@pytest.fixture
def good_ticket():
    return Ticket(
        symbol="MES", side="long", entry_type="limit", entry_price=6700.0,
        size=1, size_computed_raw=1.43, stop_price=6664.0, target_price=6736.0,
        trail_rule="atr_2.0_after_1R", time_stop_utc=NOW + timedelta(hours=24),
        max_hold_minutes=1440, falsifier_observable="dev_atr", falsifier_level=2.5,
        falsifier_horizon_utc=NOW + timedelta(hours=24),
        risk_currency=180.0, risk_pct_portfolio=0.004, tif="GTC",
        contract_month="202612", edge_to_cost_ratio=3.1,
    )


@pytest.fixture
def good_decision():
    return {
        "decision_id": "d1", "risk_config_hash": "h", "code_version": "v",
        "probability": 0.62, "s1_provenance": "instrument_data",
        "s2_tradeability": "tradeable_as_is", "action": "trade", "size": 1,
        "size_computed_raw": 1.43, "n_hypotheses": 3, "n_excluded_by_observable": 2,
        "risk_currency": 180.0,
    }


# --- check_ticket: H2, the four-part exit ---------------------------------


def test_complete_ticket_transmits(good_ticket):
    r = check_ticket(good_ticket, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert r.transmits, r.explain()
    assert r.passed


@pytest.mark.parametrize(
    "label,kw,rule",
    [
        ("no hard stop", {"stop_price": None}, "H2"),
        ("no target and no trail", {"target_price": None, "trail_rule": ""}, "H2"),
        ("no time stop", {"time_stop_utc": None, "max_hold_minutes": 0}, "H2"),
        ("no falsifier", {"falsifier_observable": ""}, "H2"),
        ("falsifier is not a real feature", {"falsifier_observable": "it_feels_toppy"}, "H11"),
        ("no falsifier horizon", {"falsifier_horizon_utc": None}, "H11"),
    ],
)
def test_each_missing_exit_part_blocks(good_ticket, label, kw, rule):
    """All four exit parts are mandatory. This was the operator's own requirement."""
    t = dataclasses.replace(good_ticket, **kw)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits, f"{label} should block"
    assert rule in r.rules_fired(), f"{label} should fire {rule}, fired {r.rules_fired()}"


@pytest.mark.parametrize(
    "label,kw",
    [
        ("stop above entry on a long", {"stop_price": 6750.0}),
        ("stop closer than one tick", {"stop_price": 6699.95}),
        ("stop off the tick grid", {"stop_price": 6664.07}),
        ("target on the losing side", {"target_price": 6600.0}),
        ("entry off the tick grid", {"entry_price": 6700.07}),
        ("time stop in the past", {"time_stop_utc": NOW - timedelta(hours=1)}),
        ("no contract month on a future", {"contract_month": ""}),
        ("zero size", {"size": 0}),
    ],
)
def test_mechanically_broken_tickets_block(good_ticket, label, kw):
    t = dataclasses.replace(good_ticket, **kw)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits, f"{label} should block"


def test_size_rounded_up_blocks_h4(good_ticket):
    """H4/P-001: rounding 1.43 up to 2 silently multiplies intended risk."""
    t = dataclasses.replace(good_ticket, size=2)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits
    assert "H4" in r.rules_fired()


def test_risk_over_the_ceiling_blocks(good_ticket):
    t = dataclasses.replace(good_ticket, risk_pct_portfolio=0.02, risk_currency=900.0)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits
    assert "H4" in r.rules_fired()


def test_stated_risk_must_match_the_arithmetic(good_ticket):
    """A ticket whose stated risk disagrees with entry/stop/size/spec is incoherent."""
    t = dataclasses.replace(good_ticket, risk_currency=90.0, risk_pct_portfolio=0.002)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits


def test_edge_below_cost_floor_blocks_h15(good_ticket):
    t = dataclasses.replace(good_ticket, edge_to_cost_ratio=1.2)
    r = check_ticket(t, get_instrument("MES"), portfolio_equity=EQUITY, now=NOW)
    assert not r.transmits
    assert "H15" in r.rules_fired()


def test_crypto_spot_order_type_limits_are_enforced():
    """The venue fact that drives the whole crypto design (doctrine section 4)."""
    btc = get_instrument("BTC")
    base = Ticket(
        symbol="BTC", side="long", entry_type="market", entry_price=110_000.0,
        size=0.02, size_computed_raw=0.02, stop_price=104_500.0, target_price=118_000.0,
        trail_rule="", time_stop_utc=NOW + timedelta(hours=24), max_hold_minutes=1440,
        falsifier_observable="dev_atr", falsifier_horizon_utc=NOW + timedelta(hours=24),
        # 110 / 45000 = 0.0024444. Stating 0.0024 made the checker fire TK7, correctly:
        # a ticket whose currency risk and percentage risk disagree is incoherent.
        risk_currency=110.0, risk_pct_portfolio=110.0 / EQUITY, tif="IOC",
    )
    assert check_ticket(base, btc, portfolio_equity=EQUITY, now=NOW).transmits

    # GTC is impossible on IBKR crypto: no resting order can exist.
    bad = dataclasses.replace(base, tif="GTC")
    assert not check_ticket(bad, btc, portfolio_equity=EQUITY, now=NOW).transmits

    # A market order must be IOC.
    bad2 = dataclasses.replace(base, entry_type="market", tif="DAY")
    assert not check_ticket(bad2, btc, portfolio_equity=EQUITY, now=NOW).transmits


def test_crypto_spot_below_min_order_blocks():
    """A USD 200 crypto order pays 0.875% round trip; the minimum exists for that reason."""
    btc = get_instrument("BTC")
    tiny = Ticket(
        symbol="BTC", side="long", entry_type="limit", entry_price=110_000.0,
        size=0.002, size_computed_raw=0.002, stop_price=104_500.0, target_price=118_000.0,
        time_stop_utc=NOW + timedelta(hours=24), max_hold_minutes=1440,
        falsifier_observable="dev_atr", falsifier_horizon_utc=NOW + timedelta(hours=24),
        risk_currency=11.0, risk_pct_portfolio=0.0002, tif="IOC",
    )
    assert not check_ticket(tiny, btc, portfolio_equity=EQUITY, now=NOW).transmits


# --- check_decision: H1, H3, H6, H10 -------------------------------------


def test_coherent_decision_passes(good_decision):
    assert check_decision(good_decision).transmits


@pytest.mark.parametrize(
    "label,kw,rule",
    [
        ("no-trade carrying an order", {"action": "no_trade"}, "H3"),
        ("load-bearing CONVENTION with a trade", {"load_bearing_convention": "true"}, "H1"),
        ("load-bearing MODEL-DEFAULT with a trade", {"load_bearing_model_default": "true"}, "H1"),
        ("undiscriminable with a trade", {"undiscriminable": "true"}, "DS1"),
        ("gate fired with a trade", {"gates_fired": "stale_quote", "n_gates_fired": 1}, "H6"),
        ("ruled already-in-price with a trade", {"s2_tradeability": "already_in_price"}, "DC2"),
        ("ruled not-tradeable with a trade", {"s2_tradeability": "not_tradeable"}, "DC2"),
        ("narrative provenance with a trade", {"s1_provenance": "imported_narrative"}, "S1"),
        ("only one hypothesis", {"n_hypotheses": 1, "n_excluded_by_observable": 0}, "DS2"),
        ("blind verifier disagreed on direction", {"mismatch_type": "direction"}, "H10"),
        ("sub-one computed size became a trade", {"size_computed_raw": 0.4}, "H5"),
        ("no stated probability", {"probability": ""}, "PR1"),
    ],
)
def test_self_contradicting_decisions_block(good_decision, label, kw, rule):
    r = check_decision({**good_decision, **kw})
    assert not r.transmits, f"{label} should block"
    assert rule in r.rules_fired(), f"{label} should fire {rule}, fired {r.rules_fired()}"


def test_gate_blocked_without_a_named_gate_blocks():
    """H6: a fired gate must be NAMED. A silent skip is the thing the rule forbids."""
    r = check_decision({
        "decision_id": "d", "risk_config_hash": "h", "code_version": "v",
        "probability": 0.3, "s1_provenance": "instrument_data",
        "s2_tradeability": "not_tradeable", "action": "gate_blocked",
        "size": 0, "gates_fired": "",
    })
    assert not r.transmits
    assert "H6" in r.rules_fired()


def test_abstention_carrying_risk_blocks(good_decision):
    r = check_decision({**good_decision, "action": "no_trade", "size": 0, "risk_currency": 180.0})
    assert not r.transmits
    assert "H3" in r.rules_fired()


# --- check_thesis: H8, H11 -----------------------------------------------


def test_falsifiable_thesis_passes():
    r = check_thesis(
        "dev_atr is stretched below the anchor while vol_pct_rank stays subdued",
        falsifier_observable="dev_atr", falsifier_horizon="2026-10-12T00:00:00Z",
    )
    assert r.transmits, r.explain()


@pytest.mark.parametrize(
    "phrase",
    ["it is due for a bounce", "this should resume its uptrend", "it always bounces here",
     "oversold so it will reverse", "this is guaranteed to work", "feels like a top"],
)
def test_unfalsifiable_phrases_block(phrase):
    r = check_thesis(phrase, falsifier_observable="dev_atr", falsifier_horizon="2026-10-12T00:00:00Z")
    assert not r.transmits
    assert "TH2" in r.rules_fired()


@pytest.mark.parametrize(
    "text",
    ["my position needs this to work", "we are down 3R on the week",
     "the analyst called this a range", "already long from lower",
     "this will make back yesterday", "averaging down here"],
)
def test_contaminated_theses_block(text):
    r = check_thesis(text, falsifier_observable="dev_atr", falsifier_horizon="2026-10-12T00:00:00Z")
    assert not r.transmits
    assert "TH3" in r.rules_fired()


def test_falsifier_must_name_a_real_feature():
    r = check_thesis("dev_atr is stretched", falsifier_observable="vibes",
                     falsifier_horizon="2026-10-12T00:00:00Z")
    assert not r.transmits
    assert "H11" in r.rules_fired()


def test_a_literal_price_in_the_prose_warns_but_does_not_block():
    """H8: a warning, because a cited feature value legitimately looks like this."""
    r = check_thesis("the level at 6700.25 matters", falsifier_observable="dev_atr",
                     falsifier_horizon="2026-10-12T00:00:00Z")
    assert r.transmits
    assert "H8" in r.rules_fired()


# --- check_brief: H9, and it REFUSES ------------------------------------


@pytest.fixture
def clean_brief():
    return Brief(
        symbol="MES", timeframe="1h", slug="mes-range-edge",
        features_json='{"dev_atr": -1.82, "zscore": -1.91}',
        intake_notes="1h candles; a 40-bar channel is visible; the last bar sits at the lower boundary.",
        status_line="verifier pending", crop_files=("mes-1h-price.png",),
    )


def test_clean_brief_is_emitted(clean_brief):
    assert check_brief(clean_brief).transmits
    out = emit_brief(clean_brief)
    assert "Verifier brief" in out and "mes-range-edge" in out


@pytest.mark.parametrize(
    "label,kw",
    [
        ("slug encodes the lean", {"slug": "mes-breakout-long"}),
        ("intake notes assert a meaning", {"intake_notes": "price is clearly bullish here"}),
        ("intake notes leak the book", {"intake_notes": "our position is already sized at 2"}),
        ("intake references another seat", {"intake_notes": "the analyst thinks this is a range"}),
        ("status line leaks a level", {"status_line": "verifier pending; the 6,700 level held"}),
        ("status line leaks a read", {"status_line": "waiting on the breakout"}),
        ("crop shows the order form", {"crop_files": ("mes-with-order-form.png",)}),
        ("crop comes from the reveal quarantine", {"crop_files": ("reveal/mes-after.png",)}),
        ("crop filename encodes a lean", {"crop_files": ("mes-short-setup.png",)}),
        ("feature json carries a side", {"features_json": '{"side": "long"}'}),
        ("no feature set at all", {"features_json": ""}),
    ],
)
def test_contaminated_briefs_are_refused_not_warned(clean_brief, label, kw):
    """H9 says refused, not warned. A warning on contamination gets clicked past."""
    b = dataclasses.replace(clean_brief, **kw)
    assert not check_brief(b).transmits, f"{label} should block"
    with pytest.raises(BriefRefused):
        emit_brief(b)


# --- check_gates: the mandate gate is first ------------------------------


def test_unverified_spec_short_circuits_at_triage():
    """Nothing downstream is evaluated. That is the designed behaviour, not a bug."""
    r = check_gates(get_instrument("MES"), GateInputs(now=NOW, equity=EQUITY, free_margin=11_000.0))
    assert not r.transmits
    assert "MANDATE" in r.rules_fired()
    assert any(f.field == "spec_not_verified" for f in r.blocking())
    # Short-circuited, so only the hard stops ran.
    assert r.checks_run <= 5


def test_simulate_downgrades_the_spec_gate_but_marks_it():
    r = check_gates(
        get_instrument("MES"),
        GateInputs(now=NOW, equity=EQUITY, free_margin=11_000.0, simulate=True),
    )
    assert r.transmits, "simulate should let the pipeline be inspected"
    assert any("SIMULATE" in f.message for f in r.findings)
    assert r.checks_run > 15, "the rest of the panel should now actually run"


def test_crypto_spot_without_a_watchdog_is_gated_h14():
    r = check_gates(
        get_instrument("BTC"),
        GateInputs(
            now=NOW, equity=EQUITY, simulate=True, crypto_permission=True,
            watchdog_alive=False, spot_explicitly_enabled=True,
        ),
    )
    assert not r.transmits
    assert "H14" in r.rules_fired()


def test_cross_vendor_disagreement_is_a_no_trade_h7():
    r = check_gates(
        get_instrument("MES"),
        GateInputs(
            now=NOW, equity=EQUITY, free_margin=11_000.0, simulate=True,
            vendor_disagreement_bps=50.0,
        ),
    )
    assert not r.transmits
    assert "H7" in r.rules_fired()


@pytest.mark.parametrize(
    "label,kw",
    [
        ("daily loss limit reached", {"daily_loss_pct": 0.02}),
        ("weekly loss limit reached", {"weekly_loss_pct": 0.05}),
        ("consecutive-loss breaker tripped", {"consecutive_losses": 9}),
        ("open heat at the cap", {"open_risk": EQUITY * 0.03}),
        ("deployment cap consumed", {"deployed_margin": EQUITY * 0.30}),
        ("max positions reached", {"n_positions": 9}),
        ("hourly order rate reached", {"orders_this_hour": 99}),
        ("stale quote", {"quote_age_sec": 300.0}),
        ("insufficient history", {"bars_available": 10}),
    ],
)
def test_risk_budget_breaches_are_gated_h13(label, kw):
    base = {
        "now": NOW, "equity": EQUITY, "free_margin": 11_000.0, "simulate": True,
    }
    r = check_gates(get_instrument("MES"), GateInputs(**{**base, **kw}))
    assert not r.transmits, f"{label} should gate"


def test_market_closed_is_gated():
    saturday = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
    r = check_gates(
        get_instrument("MES"),
        GateInputs(now=saturday, equity=EQUITY, free_margin=11_000.0, simulate=True),
    )
    assert not r.transmits
    assert any(f.field == "market_closed" for f in r.blocking())


def test_crypto_is_open_on_a_saturday():
    """The 24/7 claim, checked through the gate panel rather than asserted."""
    saturday = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
    r = check_gates(
        get_instrument("BTC"),
        GateInputs(
            now=saturday, equity=EQUITY, simulate=True, crypto_permission=True,
            watchdog_alive=True, watchdog_heartbeat_age_sec=2.0, spot_explicitly_enabled=True,
        ),
    )
    assert not any(f.field == "market_closed" for f in r.blocking())


def test_instrument_outside_the_registry_is_a_hard_stop():
    with pytest.raises(KeyError, match="not in the instrument registry"):
        get_instrument("TSLA")
