"""Validate the validator. Phase 1 acceptance test 3.

The cheapest real check in the whole build: before trusting the harness on a strategy I want to
believe in, confirm it correctly rejects a strategy that is provably nothing.

Two reference cases, both constructed so the right answer is known in advance:

* **Null panel** — N variants of pure driftless noise. No edge exists. The harness must report
  PBO near 0.5 and a Deflated Sharpe that fails its threshold, *even though the in-sample winner
  has an attractive Sharpe*.
* **Real-edge panel** — the same panel with one variant given a genuine persistent drift. The
  harness must report PBO near 0, full out-of-sample retention, and a passing DSR.

If these two cases are not separated, every number the harness produces later is decoration.
"""

from __future__ import annotations

import numpy as np
import pytest

from tm.config import risk_config
from tm.validate.metrics import (
    deflated_sharpe_ratio,
    expected_max_sharpe,
    min_track_record_length,
    performance_report,
    probabilistic_sharpe_ratio,
    sharpe_stats,
)
from tm.validate.pbo import probability_of_backtest_overfitting

V = risk_config()["validation"]
DSR_PROMOTE = float(V["dsr_threshold_promote"])
PBO_PROMOTE = float(V["pbo_threshold_promote"])
OOS_RETENTION = float(V["oos_retention_promote"])

T, N = 2000, 100


def null_panel(seed: int) -> np.ndarray:
    """N columns of pure driftless noise. No exploitable structure by construction."""
    return np.random.default_rng(seed).normal(0.0, 0.01, size=(T, N))


def edge_panel(seed: int, col: int = 42, drift: float = 0.0022) -> np.ndarray:
    rng = np.random.default_rng(seed)
    X = rng.normal(0.0, 0.01, size=(T, N))
    X[:, col] = rng.normal(drift, 0.01, T)
    return X


def _winner(X: np.ndarray) -> tuple[int, np.ndarray]:
    sr = X.mean(axis=0) / X.std(axis=0, ddof=1)
    best = int(sr.argmax())
    return best, sr


# ---------------------------------------------------------------------------
# The two reference cases.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1000, 1001, 1002, 1003, 1004])
def test_null_panel_is_rejected(seed):
    """Pure noise must fail. This is the test that makes the harness trustworthy."""
    X = null_panel(seed)
    best, sr_all = _winner(X)

    st = sharpe_stats(X[:, best], periods_per_year=252.0)
    # The in-sample winner looks good. That is the trap, and it must not be enough.
    assert st.sharpe_annual > 0.5, "null winner should still look attractive in-sample"

    d = deflated_sharpe_ratio(X[:, best], n_trials=N, trial_sharpes=sr_all, periods_per_year=252.0)
    assert d.dsr < DSR_PROMOTE, (
        f"seed {seed}: DSR {d.dsr:.4f} passed the {DSR_PROMOTE} bar on PURE NOISE. "
        f"The deflation is not working."
    )

    r = probability_of_backtest_overfitting(X, n_blocks=16)
    assert r.pbo > PBO_PROMOTE, (
        f"seed {seed}: PBO {r.pbo:.4f} passed the {PBO_PROMOTE} bar on PURE NOISE."
    )
    assert r.degradation < OOS_RETENTION, (
        f"seed {seed}: OOS retention {r.degradation:.1%} passed the {OOS_RETENTION:.0%} bar "
        f"on PURE NOISE."
    )


@pytest.mark.parametrize("seed", [99, 100, 101])
def test_real_edge_panel_is_accepted(seed):
    """A genuine persistent edge must survive all three gates."""
    X = edge_panel(seed)
    best, sr_all = _winner(X)
    assert best == 42, "the planted edge should be the in-sample winner"

    d = deflated_sharpe_ratio(X[:, best], n_trials=N, trial_sharpes=sr_all, periods_per_year=252.0)
    assert d.dsr >= DSR_PROMOTE, f"seed {seed}: real edge rejected, DSR {d.dsr:.4f}"

    r = probability_of_backtest_overfitting(X, n_blocks=16)
    assert r.pbo <= PBO_PROMOTE, f"seed {seed}: real edge rejected, PBO {r.pbo:.4f}"
    assert r.degradation >= OOS_RETENTION
    assert r.winner_repeat_rate > 0.5


def test_null_pbo_centres_on_one_half():
    """Theory says PBO ~ 0.5 under the null. If it does not, the implementation is wrong."""
    pbos = [probability_of_backtest_overfitting(null_panel(s), n_blocks=16).pbo for s in range(1000, 1008)]
    assert 0.40 <= float(np.median(pbos)) <= 0.60, f"null PBO median {np.median(pbos):.4f}"


# ---------------------------------------------------------------------------
# Deflation mechanics.
# ---------------------------------------------------------------------------


def test_searching_harder_lowers_the_dsr():
    """The same returns must score worse once more variants have been tried."""
    r = np.random.default_rng(5).normal(0.0010, 0.010, 1500)
    prev = None
    for n_trials in (1, 10, 100, 1000):
        d = deflated_sharpe_ratio(r, n_trials=n_trials, trial_sr_variance=0.004, periods_per_year=252.0)
        if prev is not None:
            assert d.dsr <= prev + 1e-12, f"DSR rose at n_trials={n_trials}"
        prev = d.dsr


def test_expected_max_sharpe_is_monotonic_and_zero_at_one_trial():
    assert expected_max_sharpe(1, 0.004) == 0.0
    vals = [expected_max_sharpe(n, 0.004) for n in (2, 10, 100, 1000, 10000)]
    assert vals == sorted(vals)


def test_negative_skew_is_penalised_holding_sharpe_fixed():
    """Negative skew must reduce confidence at an IDENTICAL observed Sharpe.

    Tested by varying only ``skew`` in the stats object. Comparing two *sampled* series does not
    isolate the claim: their Sharpes differ, and MinTRL depends on Sharpe far more strongly than
    on skew, so the comparison measures the wrong thing.
    """
    from dataclasses import replace

    base = sharpe_stats(np.random.default_rng(11).normal(0.0009, 0.010, 4000))
    neg = replace(base, skew=-1.0)
    sym = replace(base, skew=0.0)
    pos = replace(base, skew=+1.0)

    assert probabilistic_sharpe_ratio(neg) < probabilistic_sharpe_ratio(sym)
    assert probabilistic_sharpe_ratio(sym) < probabilistic_sharpe_ratio(pos)
    assert min_track_record_length(neg) > min_track_record_length(sym)


def test_fat_tails_are_penalised_holding_sharpe_fixed():
    """Excess kurtosis must also reduce confidence at an identical Sharpe."""
    from dataclasses import replace

    base = sharpe_stats(np.random.default_rng(13).normal(0.0009, 0.010, 4000))
    normal_tails = replace(base, kurtosis=3.0)
    fat_tails = replace(base, kurtosis=9.0)

    assert probabilistic_sharpe_ratio(fat_tails) < probabilistic_sharpe_ratio(normal_tails)
    assert min_track_record_length(fat_tails) > min_track_record_length(normal_tails)


def test_realistic_mean_reversion_shape_is_penalised():
    """The actual S2 danger shape: high win rate, fat LEFT tail.

    Built with a Student-t loss tail so the series is both left-skewed and leptokurtic, which is
    what a short-horizon mean-reversion book really produces. A binary win/loss construction is
    left-skewed but *platykurtic*, and its thin tails flatter the PSR enough to mask the skew
    penalty entirely — which is why this test specifies the tail rather than just the sign.
    """
    rng = np.random.default_rng(17)
    n = 6000
    wins = rng.normal(0.0030, 0.0008, n)
    losses = -np.abs(rng.standard_t(2.5, n)) * 0.0045
    r = np.where(rng.random(n) < 0.72, wins, losses)

    st = sharpe_stats(r)
    assert st.skew < -1.0, f"expected a fat left tail, got skew {st.skew:.3f}"
    assert st.kurtosis > 4.0, f"expected leptokurtic, got kurtosis {st.kurtosis:.3f}"

    rep = performance_report(r)
    assert rep.win_rate > 0.65, "the flattering statistic"
    # And the penalty is real: the same Sharpe with normal moments would be believed sooner.
    from dataclasses import replace

    pretend_normal = replace(st, skew=0.0, kurtosis=3.0)
    assert min_track_record_length(st) > min_track_record_length(pretend_normal), (
        "a fat left tail must demand a longer track record than a normal series "
        "with the same Sharpe"
    )


def test_win_rate_alone_is_misleading():
    """The negative-skew trap: high hit rate, thin expectancy (P-039)."""
    rng = np.random.default_rng(12)
    n = 4000
    r = np.where(rng.random(n) < 0.72, 0.003, -0.0080) + rng.normal(0, 0.0004, n)
    rep = performance_report(r)
    assert rep.win_rate > 0.65
    assert rep.skew < 0.0
    # The report must expose skew and drawdown next to the flattering win rate.
    assert rep.max_drawdown < 0.0
    assert "skew" in str(rep)


# ---------------------------------------------------------------------------
# Refusals.
# ---------------------------------------------------------------------------


def test_zero_variance_returns_are_refused():
    with pytest.raises(ValueError, match="zero variance"):
        sharpe_stats(np.zeros(100))


def test_too_few_observations_are_refused():
    with pytest.raises(ValueError, match="at least 3"):
        sharpe_stats(np.array([0.01, 0.02]))


def test_pbo_requires_at_least_two_variants():
    with pytest.raises(ValueError, match="at least 2 variants"):
        probability_of_backtest_overfitting(np.random.default_rng(1).normal(size=(500, 1)))


def test_pbo_requires_even_blocks():
    X = np.random.default_rng(1).normal(size=(500, 5))
    with pytest.raises(ValueError, match="must be even"):
        probability_of_backtest_overfitting(X, n_blocks=15)


def test_pbo_refuses_non_finite_input():
    X = np.random.default_rng(1).normal(size=(500, 5))
    X[10, 2] = np.nan
    with pytest.raises(ValueError, match="non-finite"):
        probability_of_backtest_overfitting(X, n_blocks=8)


def test_pbo_refuses_too_few_observations():
    X = np.random.default_rng(1).normal(size=(30, 5))
    with pytest.raises(ValueError, match="at least"):
        probability_of_backtest_overfitting(X, n_blocks=16)


def test_dsr_requires_trial_dispersion_information():
    with pytest.raises(ValueError, match="trial_sharpes or trial_sr_variance"):
        deflated_sharpe_ratio(np.random.default_rng(1).normal(0.001, 0.01, 500), n_trials=10)


def test_psr_is_a_probability():
    for seed in range(5):
        r = np.random.default_rng(seed).normal(0.0005, 0.01, 1000)
        p = probabilistic_sharpe_ratio(sharpe_stats(r))
        assert 0.0 <= p <= 1.0


def test_pbo_subsampling_is_deterministic():
    X = null_panel(7)
    a = probability_of_backtest_overfitting(X, n_blocks=16, max_splits=500)
    b = probability_of_backtest_overfitting(X, n_blocks=16, max_splits=500)
    assert a.pbo == b.pbo
    assert a.n_splits == b.n_splits <= 500
