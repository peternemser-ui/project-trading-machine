"""Scoring and dashboard state assembly.

The empty-ledger path gets as much attention as the populated one, because it is the real first
screen: with no decisions the panels must say so rather than render blank frames or, worse,
compute a confident-looking statistic from four rows.
"""

from __future__ import annotations

import pytest

from tm.dashboard.app import SESSION_TOKEN, _is_loopback, build_state
from tm.ledger import score, store
from tm.ledger.schemas import Action, ProcessLabel


def add(**kw):
    row = {"decision_id": kw.pop("decision_id", store.new_decision_id())}
    row.update(kw)
    store.append_row("decisions.csv", row)
    return row["decision_id"]


# --- empty ledger ---------------------------------------------------------


def test_calibration_on_empty_ledger_reports_insufficient():
    c = score.calibration()
    assert c.n_resolved == 0
    assert not c.sufficient
    assert c.brier is None
    assert "insufficient sample" in c.verdict


def test_state_builds_on_an_empty_ledger():
    """The dashboard must render on day one without a single decision."""
    s = build_state()
    assert s["is_demo"] is False
    assert s["decisions"] == []
    assert s["gate_wall"] == []
    assert s["calibration"]["sufficient"] is False
    assert s["outcomes"]["n"] == 0
    assert s["n_chase"] == 0
    # The annunciators are the one thing that must be informative with no data at all.
    assert len(s["annunciators"]) >= 5
    specs = next(a for a in s["annunciators"] if a["key"] == "spec_verified")
    assert specs["status"] == "critical", "unverified specs must read as blocking"
    assert "nothing is tradeable" in specs["detail"].lower()


def test_empty_outcomes_do_not_divide_by_zero():
    o = score.outcomes()
    assert o.n == 0 and o.win_rate == 0.0 and o.profit_factor is None
    assert "no resolved trades" in o.reading


def test_abstention_rate_is_none_when_nothing_decided():
    assert score.abstention_rate() is None


# --- the insufficient-sample floor ---------------------------------------


def test_below_the_floor_no_number_is_reported():
    """Nine resolved rows must not produce a Brier score. Reading noise is the failure."""
    for i in range(9):
        add(action=Action.TRADE, probability=0.7, process_label=ProcessLabel.CONFIRMED, symbol="MES")
    c = score.calibration()
    assert c.n_resolved == 9
    assert not c.sufficient
    assert c.brier is None


def test_at_the_floor_a_number_appears():
    for i in range(10):
        add(
            action=Action.TRADE, probability=0.6 if i % 2 else 0.4, symbol="MES",
            process_label=ProcessLabel.CONFIRMED if i % 2 else ProcessLabel.REFUTED,
        )
    c = score.calibration()
    assert c.sufficient
    assert c.brier is not None and 0.0 <= c.brier <= 1.0


# --- probability semantics ------------------------------------------------


def test_abstentions_are_scored_via_the_counterfactual():
    """Scoring only taken trades would make calibration a selection effect on itself."""
    for i in range(12):
        add(action=Action.TRADE, probability=0.8, process_label=ProcessLabel.CONFIRMED, symbol="MES")
    for i in range(12):
        add(action=Action.NO_TRADE, probability=0.2, counterfactual_r=-0.5, symbol="MES")
    c = score.calibration()
    assert c.n_resolved == 24, "abstentions must contribute to the calibration curve"
    # Confident-and-right on both sides: a near-zero Brier.
    assert c.brier < 0.05


def test_unadjudicable_is_excluded_rather_than_scored_as_a_loss():
    for i in range(10):
        add(action=Action.TRADE, probability=0.7, process_label=ProcessLabel.CONFIRMED, symbol="MES")
    add(action=Action.TRADE, probability=0.9, process_label=ProcessLabel.UNADJUDICABLE, symbol="MES")
    c = score.calibration()
    assert c.n_resolved == 10
    assert c.n_unresolved == 1


def test_perfect_forecasts_score_zero_brier():
    for i in range(12):
        hit = i % 2 == 0
        add(
            action=Action.TRADE, probability=1.0 if hit else 0.0, symbol="MES",
            process_label=ProcessLabel.CONFIRMED if hit else ProcessLabel.REFUTED,
        )
    c = score.calibration()
    assert c.brier == pytest.approx(0.0)
    assert c.skill_score == pytest.approx(1.0)
    assert c.calibration_slope == pytest.approx(1.0)


def test_coin_flip_forecasts_have_no_skill():
    """Always saying 0.5 must score zero skill, not positive."""
    for i in range(20):
        hit = i % 2 == 0
        add(
            action=Action.TRADE, probability=0.5, symbol="MES",
            process_label=ProcessLabel.CONFIRMED if hit else ProcessLabel.REFUTED,
        )
    c = score.calibration()
    assert c.brier == pytest.approx(0.25)
    assert c.skill_score == pytest.approx(0.0, abs=1e-9)
    # Every forecast identical: a slope is undefined and must not be invented.
    assert c.calibration_slope is None


def test_inverted_forecasts_score_negative_skill():
    for i in range(20):
        hit = i % 2 == 0
        add(
            action=Action.TRADE, probability=0.1 if hit else 0.9, symbol="MES",
            process_label=ProcessLabel.CONFIRMED if hit else ProcessLabel.REFUTED,
        )
    c = score.calibration()
    assert c.skill_score < 0
    assert "no skill" in c.verdict


def _band(n, p, hit_rate):
    """Add n decisions all stating probability p, of which hit_rate actually worked."""
    hits = round(n * hit_rate)
    for i in range(n):
        add(
            action=Action.TRADE, probability=p, symbol="MES",
            process_label=ProcessLabel.CONFIRMED if i < hits else ProcessLabel.REFUTED,
        )


def test_overconfidence_is_named():
    """Extreme forecasts, less extreme outcomes -> slope below 1."""
    _band(40, 0.95, 0.80)
    _band(40, 0.05, 0.20)
    c = score.calibration()
    assert c.calibration_slope is not None
    assert c.calibration_slope < 0.9, f"slope {c.calibration_slope}"
    assert "over-confident" in c.verdict


def test_underconfidence_is_named():
    """Timid forecasts, decisive outcomes -> slope above 1."""
    _band(40, 0.70, 0.95)
    _band(40, 0.30, 0.05)
    c = score.calibration()
    assert c.calibration_slope is not None
    assert c.calibration_slope > 1.1, f"slope {c.calibration_slope}"
    assert "under-confident" in c.verdict


def test_well_calibrated_is_named():
    _band(40, 0.90, 0.90)
    _band(40, 0.50, 0.50)
    _band(40, 0.10, 0.10)
    c = score.calibration()
    assert c.calibration_slope == pytest.approx(1.0, abs=0.1)
    assert c.verdict == "well calibrated"


def test_narrow_forecast_range_refuses_to_report_a_slope():
    """A 0.03 spread produced a slope of 33, which is arithmetic rather than information.

    cov(p, y) / var(p) explodes as the forecasts cluster. Reporting it would label a system
    that always says roughly 0.96 as wildly 'under-confident'.
    """
    _band(30, 0.98, 0.70)
    _band(30, 0.95, 0.65)
    c = score.calibration()
    assert c.sufficient
    assert c.brier is not None, "the Brier score is still perfectly well defined"
    assert c.calibration_slope is None, "the slope is not estimable on this spread"
    assert "not estimable" in c.verdict or "no skill" in c.verdict


# --- miss direction -------------------------------------------------------


def test_miss_direction_never_nets_the_two_channels():
    add(action=Action.TRADE, probability=0.8, process_label=ProcessLabel.REFUTED, symbol="MES")
    add(action=Action.TRADE, probability=0.8, process_label=ProcessLabel.CONFIRMED, symbol="MES")
    add(action=Action.NO_TRADE, probability=0.2, counterfactual_r=1.4, symbol="MES")
    add(action=Action.NO_TRADE, probability=0.2, counterfactual_r=-0.8, symbol="MES")
    add(action=Action.GATE_BLOCKED, probability=0.3, counterfactual_r=0.9, gates_fired="stale_quote", symbol="MES")

    m = score.miss_direction()
    assert m.took_bad_trade == 1
    assert m.skipped_good_trade == 2
    assert m.correct_trade == 1
    assert m.correct_abstention == 1
    assert m.entry_error_rate == pytest.approx(0.5)
    assert m.abstention_error_rate == pytest.approx(2 / 3)
    assert "ABSTENTION" in m.reading()


def test_over_abstention_is_visible_even_with_no_trades():
    """A system that abstains on everything must not look flawless."""
    for i in range(10):
        add(action=Action.NO_TRADE, probability=0.2, counterfactual_r=1.2, symbol="MES")
    m = score.miss_direction()
    assert m.took_bad_trade == 0
    assert m.skipped_good_trade == 10
    assert m.entry_error_rate is None
    assert m.abstention_error_rate == pytest.approx(1.0)
    assert "missed a good trade" in m.reading()


def test_unresolved_decisions_are_counted_separately():
    add(action=Action.TRADE, probability=0.7, symbol="MES")
    add(action=Action.NO_TRADE, probability=0.3, symbol="MES")
    m = score.miss_direction()
    assert m.unresolved == 2
    assert m.n_scored == 0


# --- gate wall ------------------------------------------------------------


def test_gate_wall_counts_and_sorts():
    add(action=Action.GATE_BLOCKED, gates_fired="spec_not_verified;stale_quote", symbol="MES")
    add(action=Action.GATE_BLOCKED, gates_fired="spec_not_verified", symbol="MNQ")
    add(action=Action.GATE_BLOCKED, gates_fired="spec_not_verified", symbol="MGC")
    add(action=Action.NO_TRADE, gates_fired="", symbol="MCL")
    w = score.gate_wall()
    assert w[0].gate == "spec_not_verified" and w[0].count == 3
    assert w[0].is_hard_stop is True
    assert [g.gate for g in w] == ["spec_not_verified", "stale_quote"]


# --- outcomes -------------------------------------------------------------


def test_outcomes_are_aggregate_only_and_track_drawdown():
    for r in (1.5, -1.0, 2.0, -3.0, 0.5):
        add(action=Action.TRADE, probability=0.6, process_label=ProcessLabel.CONFIRMED, outcome_r=r, symbol="MES")
    o = score.outcomes()
    assert o.n == 5
    assert o.total_r == pytest.approx(0.0)
    assert o.expectancy_r == pytest.approx(0.0)
    assert o.win_rate == pytest.approx(0.6)
    assert o.max_drawdown_r == pytest.approx(-3.0)
    assert o.worst_r == pytest.approx(-3.0)
    assert len(o.equity_r) == 5
    # No per-decision accessor exists; that is the point of P-026.
    assert not hasattr(o, "r_for_decision")


def test_negative_skew_shape_is_called_out():
    """High hit rate, long left tail: the reading must name the pitfall."""
    for _ in range(14):
        add(action=Action.TRADE, probability=0.7, process_label=ProcessLabel.CONFIRMED, outcome_r=0.4, symbol="MES")
    for _ in range(4):
        add(action=Action.TRADE, probability=0.7, process_label=ProcessLabel.REFUTED, outcome_r=-2.5, symbol="MES")
    o = score.outcomes()
    assert o.win_rate > 0.7
    assert "P-039" in o.reading


def test_no_trades_excluded_from_outcome_aggregates():
    add(action=Action.NO_TRADE, counterfactual_r=5.0, symbol="MES")
    assert score.outcomes().n == 0


# --- chase ----------------------------------------------------------------


def test_chase_lists_both_kinds_and_sorts_by_overdue():
    add(action=Action.TRADE, probability=0.7, symbol="MES",
        falsifier_observable="dev_atr", falsifier_horizon_utc="2020-01-01T00:00:00Z")
    add(action=Action.NO_TRADE, probability=0.3, symbol="MNQ",
        falsifier_observable="zscore", falsifier_horizon_utc="2099-01-01T00:00:00Z")
    c = score.chase()
    assert len(c) == 2
    assert c[0].kind == "unresolved_falsifier"
    assert c[0].overdue_hours > 0
    assert c[1].overdue_hours < 0


def test_resolved_decisions_leave_the_chase_queue():
    did = add(action=Action.TRADE, probability=0.7, symbol="MES")
    assert len(score.chase()) == 1
    store.fill_labels(did, {"process_label": ProcessLabel.CONFIRMED})
    assert len(score.chase()) == 0


# --- access control -------------------------------------------------------


def test_loopback_detection():
    assert _is_loopback("127.0.0.1")
    assert _is_loopback("::1")
    assert _is_loopback("localhost")
    assert not _is_loopback("192.168.1.42")
    assert not _is_loopback("10.0.0.1")
    assert not _is_loopback("8.8.8.8")
    assert not _is_loopback(None)
    assert not _is_loopback("")


def test_session_token_is_long_and_random():
    assert len(SESSION_TOKEN) >= 32


def test_open_access_default_and_gate_restore(monkeypatch):
    """Operator decision 2026-10-17: the token gate is off unless FREEDONIA_REQUIRE_LOGIN=1.
    The loopback checks are not covered by this flag and stay mandatory."""
    from tm.dashboard.app import REQUIRE_LOGIN_ENV, _open_access

    monkeypatch.delenv(REQUIRE_LOGIN_ENV, raising=False)
    assert _open_access()
    monkeypatch.setenv(REQUIRE_LOGIN_ENV, "1")
    assert not _open_access()
    monkeypatch.setenv(REQUIRE_LOGIN_ENV, "0")
    assert _open_access()


def test_valid_key_accepts_token_and_optional_passphrase(monkeypatch):
    """The sign-in gate accepts the per-process session key, and an operator passphrase only
    when one is actually configured. An empty passphrase is never a key."""
    from tm.dashboard.app import PASSWORD_ENV, _valid_key

    monkeypatch.delenv(PASSWORD_ENV, raising=False)
    assert _valid_key(SESSION_TOKEN)
    assert not _valid_key("")
    assert not _valid_key("wrong")
    assert not _valid_key(SESSION_TOKEN[:-1])

    monkeypatch.setenv(PASSWORD_ENV, "hail-hail-freedonia")
    assert _valid_key("hail-hail-freedonia")
    assert _valid_key(SESSION_TOKEN), "the session key must keep working alongside a passphrase"
    assert not _valid_key("wrong")

    monkeypatch.setenv(PASSWORD_ENV, "")
    assert not _valid_key(""), "an empty configured passphrase must not admit an empty key"


# --- state payload --------------------------------------------------------


def test_state_payload_is_json_serialisable_and_complete():
    import json

    for i in range(12):
        add(action=Action.TRADE, probability=0.65, process_label=ProcessLabel.CONFIRMED,
            outcome_r=0.8, symbol="MES", playbook="pb", risk_currency=180.0)
    s = build_state()
    json.dumps(s)  # must not raise
    for key in (
        "annunciators", "capital", "calibration", "miss_direction", "outcomes",
        "gate_wall", "decisions", "validation", "universe", "thresholds", "chase",
    ):
        assert key in s, f"state payload missing {key}"
    assert s["capital"]["reserve_pct"] + s["capital"]["deployment_cap_pct"] == pytest.approx(1.0)
    assert s["thresholds"]["dsr_promote"] == 0.95
    assert s["thresholds"]["pbo_promote"] == 0.20


def test_universe_payload_marks_the_247_instruments_and_stop_support():
    s = build_state()
    uni = {u["symbol"]: u for u in s["universe"]}
    assert {k for k, v in uni.items() if v["always_open"]} == {"BTI", "ETI", "BTC", "ETH"}
    assert uni["BTC"]["native_stops"] is False
    assert uni["MBT"]["native_stops"] is True
    assert all(v["spec_verified"] is False for v in uni.values())


def test_shell_payload_is_demo_and_entry_blocked():
    """AUTO_TRADE_SPEC 4.2: the environment label is computed, never a toggle, and DEMO must be
    technically incapable of transmitting an order. With no broker adapter and unverified specs
    the entry mode must be BLOCKED with named reasons."""
    s = build_state()
    sh = s["shell"]
    assert sh["environment"] == "DEMO"
    assert sh["entry_mode"]["state"] == "BLOCKED"
    assert any("spec" in r for r in sh["entry_mode"]["reasons"])
    assert sh["services"]["execution"]["state"] == "absent"
    # The proposed Friday boundary is display material and must say it is unconfirmed.
    assert sh["friday"]["confirmed"] is False
    assert "America/Denver" in sh["friday"]["policy"]


def test_readiness_items_distinguish_states_and_record_the_capital_conflict():
    """Spec section 3: unknown, unconfigured, unverified, conflict are different states and
    none means approved. The R13-vs-mandate conflict (doctrine C4) must be visible."""
    from tm.dashboard.views import readiness_payload

    r = readiness_payload()
    states = {i["key"]: i["state"] for i in r["items"]}
    assert states["capital_accounting"] == "conflict"
    assert states["contract_specs"] == "unverified"
    assert states["friday_boundary"] == "proposed"
    assert r["n_open"] >= 8, "nearly everything must read as unresolved today"
    cap = next(i for i in r["items"] if i["key"] == "capital_accounting")
    assert "C4" in cap["detail"]


def test_demo_rows_are_flagged_in_the_payload():
    add(action=Action.NO_TRADE, symbol="MES", code_version="SYNTHETIC-DEMO")
    s = build_state()
    assert s["is_demo"] is True
    assert s["n_demo_rows"] == 1
