"""Negative tests: sizing must REFUSE, with a named reason.

Every test here asserts that something is *not* allowed. These are the tests that matter most,
because a sizing bug does not crash — it returns a plausible number and quietly multiplies risk.

Mapped to the hard rules and pitfalls they defend:
  H4/P-001  never round up
  H5/P-002  zero size is a no-trade, never a floor of one
  P-004     risk basis and deployment cap are independent gates
  P-005     cluster heat counts correlated positions as one bet
  P-006     Kelly only on a positive measured edge
  P-009     a stop on the wrong side is refused, not flipped
"""

from __future__ import annotations

import math

import pytest

from tm.alpha.sizing import (
    PortfolioState,
    SizingRejection,
    atr_stop,
    size_position,
)
from tm.instruments import get as get_instrument

REF_EQUITY = 45_000.0


def pf(**kw) -> PortfolioState:
    base = {"equity": REF_EQUITY, "free_margin": 11_000.0}
    base.update(kw)
    return PortfolioState(**base)


# --- H5 / P-002: zero is a no-trade ---------------------------------------


def test_size_rounding_to_zero_is_refused_not_floored(mes):
    """A sub-1 computed size must yield zero, never a 'minimum one contract'."""
    # Stop so wide that one contract exceeds the whole risk budget.
    r = size_position(mes, entry=6700.0, stop=6200.0, side="long", portfolio=pf())
    assert r.size == 0
    assert not r.is_tradeable
    assert SizingRejection.ROUNDS_TO_ZERO in r.rejections
    assert 0.0 < r.raw_size < 1.0
    # The reason must quantify what rounding up would have cost.
    assert "rounding up to 1 would risk" in str(r.detail["reason"])


def test_raw_size_is_preserved_for_audit(mes):
    """H4 is only checkable after the fact if the pre-rounding value is retained."""
    r = size_position(mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf())
    assert r.raw_size > 0
    assert r.size == int(math.floor(r.raw_size))


# --- H4 / P-001: never round up -------------------------------------------


@pytest.mark.parametrize("stop_offset", [12.0, 18.0, 24.0, 36.0, 48.0, 72.0, 100.0])
def test_never_rounds_up(mes, stop_offset):
    r = size_position(mes, entry=6700.0, stop=6700.0 - stop_offset, side="long", portfolio=pf())
    assert r.size <= r.raw_size, f"size {r.size} exceeds raw {r.raw_size}: rounded UP"
    assert r.size == int(math.floor(r.raw_size))


@pytest.mark.parametrize("equity", [5_000.0, 20_000.0, 45_000.0, 100_000.0, 250_000.0])
def test_actual_risk_never_exceeds_budget(mes, equity):
    """Across equity levels, realised risk must stay inside the per-trade ceiling."""
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(equity=equity, free_margin=equity * 0.25)
    )
    if r.is_tradeable:
        assert r.risk_pct_portfolio <= 0.0060 + 1e-12, (
            f"risk {r.risk_pct_portfolio:.4%} exceeds the 0.60% hard ceiling at equity {equity}"
        )


def test_risk_pct_override_cannot_exceed_hard_ceiling(mes):
    """A caller asking for 5% per trade gets the ceiling, not 5%."""
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(), risk_pct_override=0.05
    )
    assert r.detail["risk_pct_requested"] == pytest.approx(0.0060)
    if r.is_tradeable:
        assert r.risk_pct_portfolio <= 0.0060 + 1e-12


# --- P-009: stop placement ------------------------------------------------


def test_long_stop_above_entry_is_refused(mes):
    r = size_position(mes, entry=6700.0, stop=6750.0, side="long", portfolio=pf())
    assert r.rejections == (SizingRejection.STOP_WRONG_SIDE,)
    assert r.size == 0


def test_short_stop_below_entry_is_refused(mes):
    r = size_position(mes, entry=6700.0, stop=6650.0, side="short", portfolio=pf())
    assert r.rejections == (SizingRejection.STOP_WRONG_SIDE,)


def test_stop_equal_to_entry_is_refused(mes):
    r = size_position(mes, entry=6700.0, stop=6700.0, side="long", portfolio=pf())
    assert r.size == 0
    assert r.rejections[0] in (
        SizingRejection.STOP_WRONG_SIDE,
        SizingRejection.STOP_TOO_TIGHT,
    )


def test_sub_tick_stop_is_refused(mes):
    """A stop closer than one tick is noise, not an invalidation level."""
    r = size_position(mes, entry=6700.0, stop=6699.9, side="long", portfolio=pf())
    assert SizingRejection.STOP_TOO_TIGHT in r.rejections


def test_non_finite_inputs_are_refused(mes):
    for bad in (float("nan"), float("inf"), float("-inf")):
        r = size_position(mes, entry=6700.0, stop=bad, side="long", portfolio=pf())
        assert r.rejections == (SizingRejection.INVALID_INPUT,)


def test_invalid_side_raises(mes):
    with pytest.raises(ValueError, match="side must be"):
        size_position(mes, entry=6700.0, stop=6664.0, side="sideways", portfolio=pf())


def test_non_positive_equity_raises():
    with pytest.raises(ValueError, match="equity must be positive"):
        PortfolioState(equity=0.0)


# --- P-004 / H13: envelope gates are independent --------------------------


def test_deployment_cap_breach_is_gated(mes):
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(deployed_margin=REF_EQUITY * 0.25),
    )
    assert SizingRejection.DEPLOYMENT_CAP in r.rejections


def test_open_heat_breach_is_gated(mes):
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(open_risk=REF_EQUITY * 0.020),
    )
    assert SizingRejection.OPEN_HEAT in r.rejections


def test_cluster_heat_breach_is_gated(mes):
    """P-005: three long equity-index positions are one bet, not three."""
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(cluster_risk={"equity_index": REF_EQUITY * 0.010}),
    )
    assert SizingRejection.CLUSTER_HEAT in r.rejections


def test_max_positions_is_gated(mes):
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(n_positions=6)
    )
    assert SizingRejection.MAX_POSITIONS in r.rejections


def test_max_positions_per_cluster_is_gated(mes):
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(cluster_positions={"equity_index": 2}),
    )
    assert SizingRejection.MAX_POSITIONS_CLUSTER in r.rejections


def test_margin_headroom_requires_two_times(mes):
    """A position sized to the last dollar of margin is one tick from a call."""
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(free_margin=mes.margin_indicative_usd * 1.5),
    )
    assert SizingRejection.MARGIN_HEADROOM in r.rejections


def test_gates_accumulate_rather_than_short_circuit(mes):
    """A fully-loaded book must report every breached gate, for the logged row (H6)."""
    r = size_position(
        mes, entry=6700.0, stop=6664.0, side="long",
        portfolio=pf(
            open_risk=REF_EQUITY * 0.020,
            cluster_risk={"equity_index": REF_EQUITY * 0.010},
            n_positions=6,
            cluster_positions={"equity_index": 2},
            deployed_margin=REF_EQUITY * 0.25,
            free_margin=0.0,
        ),
    )
    assert len(r.rejections) >= 4, f"expected several gates, got {r.gate_names}"
    assert ";" in r.gate_names


# --- P-006: Kelly discipline ----------------------------------------------


def test_non_positive_measured_edge_is_a_no_trade(mes):
    for edge in (0.0, -0.01, -1.0):
        r = size_position(
            mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(), kelly_edge=edge
        )
        assert r.size == 0
        assert SizingRejection.EDGE_BELOW_COST_FLOOR in r.rejections


def test_kelly_scalar_never_exceeds_one(mes):
    for edge in (0.001, 0.01, 0.1, 1.0, 10.0):
        r = size_position(
            mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(), kelly_edge=edge
        )
        assert r.kelly_scalar <= 1.0 + 1e-12


def test_tiny_measured_edge_shrinks_size(mes):
    """Quarter-Kelly on a near-zero edge must shrink the position, not keep it."""
    big = size_position(mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(), kelly_edge=1.0)
    tiny = size_position(mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(), kelly_edge=0.002)
    assert tiny.raw_size < big.raw_size


# --- vol targeting --------------------------------------------------------


def test_vol_scalar_is_clamped(mes):
    """Vol targeting is a sizing input, not a leverage engine."""
    calm = size_position(
        mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(realised_annual_vol=0.001)
    )
    wild = size_position(
        mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(realised_annual_vol=5.0)
    )
    assert calm.vol_scalar == pytest.approx(2.0)
    assert wild.vol_scalar == pytest.approx(0.25)


def test_higher_vol_never_increases_size(mes):
    prev = None
    for rv in (0.05, 0.10, 0.20, 0.40, 0.80):
        r = size_position(
            mes, entry=6700.0, stop=6664.0, side="long", portfolio=pf(realised_annual_vol=rv)
        )
        if prev is not None:
            assert r.raw_size <= prev + 1e-12
        prev = r.raw_size


# --- crypto spot controls -------------------------------------------------


def test_crypto_spot_below_min_order_is_refused(btc_spot):
    """A small crypto order is dominated by the USD 1.75 commission minimum."""
    r = size_position(
        btc_spot, entry=110_000.0, stop=104_500.0, side="long",
        portfolio=pf(equity=20_000.0),
    )
    assert SizingRejection.CRYPTO_SPOT_MIN_ORDER in r.rejections


def test_crypto_spot_notional_cap_is_enforced(btc_spot):
    r = size_position(
        btc_spot, entry=110_000.0, stop=109_000.0, side="long",
        portfolio=pf(deployed_crypto_notional=REF_EQUITY * 0.08),
    )
    assert SizingRejection.CRYPTO_SPOT_NOTIONAL in r.rejections


def test_crypto_spot_size_multiplier_is_applied(btc_spot):
    r = size_position(
        btc_spot, entry=110_000.0, stop=104_500.0, side="long", portfolio=pf()
    )
    assert r.detail["crypto_spot_multiplier"] == pytest.approx(0.5)


# --- atr_stop rounds conservatively ---------------------------------------


def test_atr_stop_rounds_away_from_entry(mes):
    """A stop rounded toward entry silently tightens risk."""
    long_stop = atr_stop(mes, entry=6700.0, atr=17.3, side="long", multiple=2.0)
    short_stop = atr_stop(mes, entry=6700.0, atr=17.3, side="short", multiple=2.0)
    assert long_stop <= 6700.0 - 2.0 * 17.3 + 1e-9
    assert short_stop >= 6700.0 + 2.0 * 17.3 - 1e-9
    assert long_stop == mes.round_to_tick(long_stop)
    assert short_stop == mes.round_to_tick(short_stop)


def test_atr_stop_rejects_non_positive_atr(mes):
    for bad in (0.0, -1.0, float("nan")):
        with pytest.raises(ValueError, match="ATR must be positive"):
            atr_stop(mes, entry=6700.0, atr=bad, side="long")


# --- seeded randomised invariant sweep ------------------------------------
#
# Stands in for a hypothesis property test: hypothesis is not installed (doctrine C3), and a
# seeded sweep keeps the determinism the golden-replay test requires.


def test_randomised_invariant_sweep():
    import random

    rng = random.Random(20261011)
    symbols = ["MES", "MNQ", "M2K", "MGC", "MCL", "M6E", "M6A", "MET"]
    checked = 0
    for _ in range(600):
        inst = get_instrument(rng.choice(symbols))
        entry = inst.indicative_price_usd * rng.uniform(0.85, 1.15)
        stop_frac = rng.uniform(0.0005, 0.08)
        side = rng.choice(["long", "short"])
        stop = entry * (1 - stop_frac) if side == "long" else entry * (1 + stop_frac)
        equity = rng.uniform(5_000.0, 500_000.0)
        p = PortfolioState(equity=equity, free_margin=equity * rng.uniform(0.0, 0.3))

        r = size_position(inst, entry=entry, stop=stop, side=side, portfolio=p)
        checked += 1

        # Invariants that must hold for EVERY input, tradeable or not.
        assert r.size >= 0, "size went negative"
        assert r.size <= max(0.0, r.raw_size) + 1e-9, "rounded up"
        assert r.risk_currency >= 0.0
        if r.is_tradeable:
            assert r.size >= 1 or inst.is_crypto_spot
            assert r.risk_pct_portfolio <= 0.0060 + 1e-9, (
                f"{inst.symbol}: risk {r.risk_pct_portfolio:.5%} over ceiling"
            )
            assert r.risk_currency <= equity * 0.0060 + 1e-6
            assert not r.rejections
        else:
            assert r.rejections, "not tradeable but no reason given"
    assert checked == 600
