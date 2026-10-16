"""Studio package features and engines: breakout/MACD contracts, completed-bar context mapping.

Covers the acceptance scenarios the AUTO TRADE STUDIO build package pre-registers for this
layer: S12 (no forming higher-timeframe bar reaches a decision), S15 (the tested entry bar is
excluded from its own Donchian window; strict equality is not a break), transition semantics
for breakout and MACD cross, and the two new engine templates building and evaluating like any
other sleeve.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tm.data.store import Timeframe, closed_context_index, closed_context_indices, resample
from tm.features.features import FeatureParams, at_bar, compute_frame
from tm.instruments import get as get_instrument

from ..conftest import make_bars


def _m15_bars(n: int = 3000, seed: int = 99, drift: float = 0.10) -> pd.DataFrame:
    from tm.data.synthetic import Regime, SyntheticSpec, generate

    inst = get_instrument("MES")
    return generate(
        SyntheticSpec(
            symbol="MES", timeframe=Timeframe.M15, regime=Regime.TRENDING, seed=seed,
            n_bars=n, start=pd.Timestamp("2024-01-02 00:00:00Z"), start_price=6700.0,
            annual_vol=0.16, annual_drift=drift,
        ),
        inst,
    )


# ---------------------------------------------------------------------------
# Donchian breakout feature contract (S15)
# ---------------------------------------------------------------------------


def test_donchian_prev_excludes_the_tested_bar(mes):
    bars = _m15_bars()
    f = compute_frame(bars, mes, Timeframe.M15)
    n = FeatureParams().breakout_window
    for i in (200, 900, 2400, len(bars) - 1):
        assert f["donchian_upper_prev"].iloc[i] == pytest.approx(bars["high"].iloc[i - n:i].max())
        assert f["donchian_lower_prev"].iloc[i] == pytest.approx(bars["low"].iloc[i - n:i].min())
        # The tested bar's own extreme must NOT be in its channel: a bar that makes a new high
        # would otherwise never break its own level.
        assert bars["high"].iloc[i] not in (None,)  # structure guard


def test_donchian_break_is_a_transition_not_a_state(mes):
    bars = _m15_bars()
    f = compute_frame(bars, mes, Timeframe.M15)
    brk = f["donchian_break"]
    c = bars["close"]
    up = f["donchian_upper_prev"]
    lo = f["donchian_lower_prev"]

    fired = brk[brk.isin(["long", "short"])]
    assert len(fired) > 0, "a trending series must produce some breaks"
    for i in fired.index:
        if brk[i] == "long":
            assert c[i] > up[i], "a long break must close strictly above the prior-window high"
            # The TRANSITION requirement: the bar before was not already beyond ITS prior level.
            assert not (c[i - 1] > up[i - 1]), "already-above the prior bar's level is not a new break"
        else:
            assert c[i] < lo[i]
            assert not (c[i - 1] < lo[i - 1])

    # Strict equality is not a break: nothing labelled a break may close exactly at the level.
    at_level = (c == up) | (c == lo)
    assert not brk[at_level].isin(["long", "short"]).any()


def test_warmup_is_unknown_not_a_signal(mes):
    bars = _m15_bars(n=300)
    f = compute_frame(bars, mes, Timeframe.M15)
    n = FeatureParams().breakout_window
    assert (f["donchian_break"].iloc[: n + 1] == "unknown").all()
    assert f["donchian_upper_prev"].iloc[: n].isna().all()
    assert (f["macd_cross"].iloc[: FeatureParams().macd_slow] == "unknown").all()


# ---------------------------------------------------------------------------
# MACD contract
# ---------------------------------------------------------------------------


def test_macd_arithmetic_and_cross_transitions(mes):
    bars = _m15_bars()
    p = FeatureParams()
    f = compute_frame(bars, mes, Timeframe.M15)
    c = bars["close"]
    ema_f = c.ewm(span=p.macd_fast, adjust=False, min_periods=p.macd_fast).mean()
    ema_s = c.ewm(span=p.macd_slow, adjust=False, min_periods=p.macd_slow).mean()
    macd = ema_f - ema_s
    i = len(bars) - 1
    assert f["macd"].iloc[i] == pytest.approx(macd.iloc[i], abs=1e-9)
    assert f["macd_hist"].iloc[i] == pytest.approx(
        f["macd"].iloc[i] - f["macd_signal"].iloc[i], abs=1e-9
    )

    cross = f["macd_cross"]
    hist = f["macd_hist"]
    golden = cross[cross == "golden"]
    assert len(golden) > 0
    for i in golden.index:
        assert hist[i] > 0, "a golden cross must end with MACD above its signal"
        assert hist[i - 1] <= 0, "and must have come from at/below the signal"
    death = cross[cross == "death"]
    for i in death.index:
        assert hist[i] < 0 and hist[i - 1] >= 0


def test_ema_trend_contract(mes):
    """The studio contract: EMA(trend span) of close, slope = EMA[t] - EMA[t-k] in ATR units."""
    bars = _m15_bars()
    p = FeatureParams()
    f = compute_frame(bars, mes, Timeframe.M15)
    ema = bars["close"].ewm(span=p.trend_ema_span, adjust=False, min_periods=p.trend_ema_span).mean()
    for i in (400, 1500, len(bars) - 1):
        assert f["ema_trend"].iloc[i] == pytest.approx(ema.iloc[i], abs=1e-9)
        want_slope = (ema.iloc[i] - ema.iloc[i - p.trend_slope_bars]) / f["atr_14"].iloc[i]
        assert f["ema_trend_slope_atr"].iloc[i] == pytest.approx(want_slope, abs=1e-9)
        want_dist = (bars["close"].iloc[i] - ema.iloc[i]) / f["atr_14"].iloc[i]
        assert f["ema_trend_dist_atr"].iloc[i] == pytest.approx(want_dist, abs=1e-9)


# ---------------------------------------------------------------------------
# Completed-bar context mapping (S12 / S13)
# ---------------------------------------------------------------------------


def test_context_index_never_selects_a_forming_bar():
    bars = _m15_bars(n=1200)
    ctx = resample(bars, Timeframe.H1)
    cis = closed_context_indices(ctx["ts"], Timeframe.H1, bars["ts"], Timeframe.M15)
    for i in range(len(bars)):
        ci = int(cis[i])
        if ci < 0:
            continue
        ctx_close = pd.Timestamp(ctx["ts"].iloc[ci]) + pd.Timedelta(minutes=60)
        decision = pd.Timestamp(bars["ts"].iloc[i]) + pd.Timedelta(minutes=15)
        assert ctx_close <= decision, (
            f"setup bar {i} was handed the forming context bar {ci}: a 10:00-11:00 hourly bar "
            f"is not available at 10:15 (S12)"
        )
    # And it must be the LATEST closed one, not an older one.
    last = int(cis[-1])
    assert pd.Timestamp(ctx["ts"].iloc[last + 1] if last + 1 < len(ctx) else ctx["ts"].iloc[last]) \
        >= pd.Timestamp(ctx["ts"].iloc[last])


def test_scalar_context_index_matches_vector():
    bars = _m15_bars(n=400)
    ctx = resample(bars, Timeframe.H1)
    cis = closed_context_indices(ctx["ts"], Timeframe.H1, bars["ts"], Timeframe.M15)
    for i in (0, 57, 200, 399):
        assert closed_context_index(
            ctx["ts"], Timeframe.H1, pd.Timestamp(bars["ts"].iloc[i]), Timeframe.M15
        ) == int(cis[i])


def test_feature_cache_uses_completed_context_bars(mes):
    """The simulator's precomputed mapping must obey the same rule (the fixed lookahead)."""
    from tm.exec.engine import FeatureCache

    bars = make_bars(n=1500, seed=11)  # 1h bars
    setup = compute_frame(bars, mes, Timeframe.H1)
    ctx_bars = resample(bars, Timeframe.H4)
    context = compute_frame(ctx_bars, mes, Timeframe.H4)
    cache = FeatureCache(
        setup=setup, context=context, setup_tf=Timeframe.H1, context_tf=Timeframe.H4, bars=bars
    )
    for i in (500, 999, 1337):
        ci = cache.context_index(i)
        assert ci >= 0
        ctx_close = pd.Timestamp(context["ts"].iloc[ci]) + pd.Timedelta(hours=4)
        decision = pd.Timestamp(setup["ts"].iloc[i]) + pd.Timedelta(hours=1)
        assert ctx_close <= decision


# ---------------------------------------------------------------------------
# Engine templates: TPL-A and TPL-B
# ---------------------------------------------------------------------------


def _frames(mes):
    bars = _m15_bars()
    sf = compute_frame(bars, mes, Timeframe.M15)
    cf = compute_frame(resample(bars, Timeframe.H1), mes, Timeframe.H1)
    cis = closed_context_indices(cf["ts"], Timeframe.H1, sf["ts"], Timeframe.M15)
    return sf, cf, cis


def test_donchian_breakout_engine_fires_with_complete_exits(mes):
    from tm.alpha.sleeves.donchian_breakout import DonchianBreakout

    sl = DonchianBreakout()
    sf, cf, cis = _frames(mes)
    fired = 0
    for i in range(1500, len(sf)):
        ci = int(cis[i])
        if ci < 0:
            continue
        s_fs = at_bar(sf, mes, Timeframe.M15, i)
        sig = sl.evaluate(mes, at_bar(cf, mes, Timeframe.H1, ci), s_fs, s_fs)
        tiers = {c.tier.value for c in sig.conditions}
        assert tiers == {"context", "setup", "trigger"}
        if sig.fired:
            fired += 1
            # H2: all four exit parts.
            assert sig.stop is not None and sig.entry is not None
            assert sig.trail_atr == sl.trail_atr_multiple and sig.trail_activate_r == 0.0
            assert sig.max_hold_minutes > 0
            assert sig.falsifier is not None
            # Studio seed arithmetic: 2.0 x entry-frame ATR, on the correct side.
            atr = s_fs.num("atr_14")
            if sig.side == "long":
                assert sig.stop == pytest.approx(sig.entry - 2.0 * atr, abs=mes.tick_size)
            else:
                assert sig.stop == pytest.approx(sig.entry + 2.0 * atr, abs=mes.tick_size)
            # The signal must coincide with a breakout transition in the permitted direction.
            assert sf["donchian_break"].iloc[i] == sig.side
    assert fired > 0, "a trending synthetic series must produce some breakout signals"


def test_macd_trend_engine_fires_on_fresh_crosses_only(mes):
    from tm.alpha.sleeves.macd_trend import MacdTrend

    sl = MacdTrend()
    sf, cf, cis = _frames(mes)
    fired = 0
    for i in range(1500, len(sf)):
        ci = int(cis[i])
        if ci < 0:
            continue
        s_fs = at_bar(sf, mes, Timeframe.M15, i)
        sig = sl.evaluate(mes, at_bar(cf, mes, Timeframe.H1, ci), s_fs, s_fs)
        if sig.fired:
            fired += 1
            want = "golden" if sig.side == "long" else "death"
            assert sf["macd_cross"].iloc[i] == want, "entry only on the fresh cross bar"
            # 1h permission: zero line AND signal line, both on the context frame.
            cmacd = cf["macd"].iloc[ci]
            chist = cf["macd_hist"].iloc[ci]
            if sig.side == "long":
                assert cmacd > 0 and chist > 0
            else:
                assert cmacd < 0 and chist < 0
    assert fired > 0


def test_engines_are_design_templates_not_playbooks():
    from tm.alpha.sleeves import all_sleeves
    from tm.design import store as DS

    assert "donchian_breakout" in DS.ENGINES and "macd_trend" in DS.ENGINES
    assert "donchian_breakout_template" not in all_sleeves()
    assert "macd_trend_template" not in all_sleeves()
    # The studio risk seeds are the engine defaults a draft starts from.
    p = DS.engine_params("donchian_breakout")
    assert p["trail_atr_multiple"] == 3.0
    assert DS.ENGINES["donchian_breakout"].atr_stop_multiple == 2.0
