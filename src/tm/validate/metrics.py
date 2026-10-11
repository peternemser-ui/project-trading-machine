"""Performance statistics, including the ones that account for how hard you looked.

The Deflated Sharpe Ratio is the centrepiece. A plain Sharpe ratio answers "did this do well?"
The DSR answers "did this do well *given that I tried N things and picked the best one*?" — which
is the only version of the question that matters once a search has happened.

References:
  Bailey & Lopez de Prado (2014), "The Deflated Sharpe Ratio: Correcting for Selection Bias,
  Backtest Overfitting and Non-Normality", Journal of Portfolio Management.
  Bailey & Lopez de Prado (2012), "The Sharpe Ratio Efficient Frontier" (PSR).

Both corrections matter here and for different reasons: selection bias because the trial counter
will grow every time a parameter is touched (hard rule H12), and non-normality because the
mean-reversion sleeve has negative skew by construction, which inflates a naive Sharpe exactly
where it is most dangerous (pitfall P-039).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import stats

#: Euler-Mascheroni constant, used in the expected-maximum-Sharpe approximation.
EULER_GAMMA = 0.5772156649015329


@dataclass(frozen=True, slots=True)
class SharpeStats:
    """Sharpe and the moments the deflation needs."""

    sharpe: float  # per-observation, NOT annualised
    sharpe_annual: float
    n_obs: int
    mean: float
    stdev: float
    skew: float
    kurtosis: float  # non-excess (normal = 3.0)
    periods_per_year: float

    def __str__(self) -> str:
        return (
            f"SR={self.sharpe_annual:.3f}/yr (raw {self.sharpe:.4f}/obs, n={self.n_obs}) "
            f"skew={self.skew:+.3f} kurt={self.kurtosis:.3f}"
        )


def sharpe_stats(returns: np.ndarray, *, periods_per_year: float = 252.0) -> SharpeStats:
    """Sharpe ratio and distribution moments of a return series.

    Returns are *excess* returns in the strategy's native period. The risk-free rate is assumed
    already subtracted; at the horizons this system trades (hours to days) and the sizes it
    trades, that assumption is immaterial, but it is an assumption and so it is stated.
    """
    r = np.asarray(returns, dtype="float64")
    r = r[np.isfinite(r)]
    n = r.size
    if n < 3:
        raise ValueError(f"need at least 3 finite returns, got {n}")

    mean = float(r.mean())
    sd = float(r.std(ddof=1))
    if sd <= 0.0:
        raise ValueError(
            "return series has zero variance; a Sharpe ratio is undefined. This usually means "
            "the strategy never traded, which is a result worth reporting rather than a metric."
        )

    sr = mean / sd
    return SharpeStats(
        sharpe=sr,
        sharpe_annual=sr * math.sqrt(periods_per_year),
        n_obs=n,
        mean=mean,
        stdev=sd,
        skew=float(stats.skew(r, bias=False)),
        kurtosis=float(stats.kurtosis(r, fisher=False, bias=False)),
        periods_per_year=periods_per_year,
    )


def probabilistic_sharpe_ratio(
    stats_: SharpeStats, *, benchmark_sr: float = 0.0
) -> float:
    """PSR: probability the true Sharpe exceeds ``benchmark_sr``.

    Accounts for track-record length and for non-normality. Negative skew and fat tails both
    *reduce* the PSR for a given observed Sharpe, which is the correct direction: a 60%-win-rate
    mean-reversion series with a long left tail deserves less confidence than its headline
    Sharpe suggests.

    ``benchmark_sr`` is in the same per-observation units as ``stats_.sharpe``.
    """
    sr, n = stats_.sharpe, stats_.n_obs
    g3, g4 = stats_.skew, stats_.kurtosis

    # Standard error of the Sharpe estimator under non-normality (Mertens / Opdyke).
    variance = 1.0 - g3 * sr + ((g4 - 1.0) / 4.0) * sr**2
    if variance <= 0.0:
        # Can occur with extreme skew/kurtosis and a large Sharpe. Refuse rather than return a
        # confident-looking number from a broken denominator.
        raise ValueError(
            f"PSR variance term is non-positive ({variance:.6g}) for SR={sr:.4f}, "
            f"skew={g3:.3f}, kurtosis={g4:.3f}. The asymptotic approximation has broken down; "
            f"treat this track record as unmeasurable rather than significant."
        )

    z = (sr - benchmark_sr) * math.sqrt(n - 1) / math.sqrt(variance)
    return float(stats.norm.cdf(z))


def expected_max_sharpe(n_trials: int, trial_sr_variance: float) -> float:
    """Expected maximum Sharpe across ``n_trials`` independent trials under the null.

    This is the bar a strategy must clear to be interesting. Searching harder raises it, which
    is the entire point: it converts "I tried 200 variants" from a hidden advantage into an
    explicit cost.

    Uses the Bailey-Lopez de Prado extreme-value approximation:
        E[max SR] ~ sqrt(V) * [ (1-g) * Z^-1(1 - 1/N) + g * Z^-1(1 - 1/(N*e)) ]
    """
    if n_trials < 1:
        raise ValueError(f"n_trials must be >= 1, got {n_trials}")
    if trial_sr_variance < 0.0:
        raise ValueError(f"trial_sr_variance must be non-negative, got {trial_sr_variance}")
    if n_trials == 1:
        return 0.0
    if trial_sr_variance == 0.0:
        return 0.0

    n = float(n_trials)
    q1 = stats.norm.ppf(1.0 - 1.0 / n)
    q2 = stats.norm.ppf(1.0 - 1.0 / (n * math.e))
    return float(math.sqrt(trial_sr_variance) * ((1.0 - EULER_GAMMA) * q1 + EULER_GAMMA * q2))


@dataclass(frozen=True, slots=True)
class DeflatedSharpe:
    """DSR result, with every input retained so the number can be audited."""

    dsr: float  # probability the strategy's true Sharpe > 0 after deflation
    psr_vs_zero: float  # PSR against a zero benchmark, for comparison
    observed_sharpe: float
    observed_sharpe_annual: float
    expected_max_sharpe: float
    expected_max_sharpe_annual: float
    n_trials: int
    trial_sr_variance: float
    n_obs: int
    skew: float
    kurtosis: float

    def passes(self, threshold: float) -> bool:
        return self.dsr >= threshold

    def explain(self) -> str:
        return (
            f"DSR={self.dsr:.4f} (PSR vs zero {self.psr_vs_zero:.4f}). "
            f"Observed SR {self.observed_sharpe_annual:.3f}/yr had to beat an expected-max of "
            f"{self.expected_max_sharpe_annual:.3f}/yr across {self.n_trials} trials "
            f"(trial SR variance {self.trial_sr_variance:.5f}); n={self.n_obs}, "
            f"skew={self.skew:+.3f}, kurtosis={self.kurtosis:.3f}."
        )


def deflated_sharpe_ratio(
    returns: np.ndarray,
    *,
    n_trials: int,
    trial_sharpes: np.ndarray | None = None,
    trial_sr_variance: float | None = None,
    periods_per_year: float = 252.0,
) -> DeflatedSharpe:
    """Deflated Sharpe Ratio.

    Supply either ``trial_sharpes`` (the Sharpe of every variant evaluated, which is what
    ``trials.csv`` accumulates) or ``trial_sr_variance`` directly.

    ``n_trials`` must be the **total** number of variants evaluated, including abandoned ones.
    Passing only the trials that survived is the most common way to inflate a DSR, and it does so
    invisibly: the statistic looks rigorous while the input lies.
    """
    st = sharpe_stats(returns, periods_per_year=periods_per_year)

    if trial_sr_variance is None:
        if trial_sharpes is None:
            raise ValueError(
                "pass either trial_sharpes or trial_sr_variance. The DSR is undefined without "
                "knowing the dispersion of the trials that were searched over."
            )
        ts = np.asarray(trial_sharpes, dtype="float64")
        ts = ts[np.isfinite(ts)]
        if ts.size < 2:
            trial_sr_variance = 0.0
        else:
            trial_sr_variance = float(ts.var(ddof=1))

    sr_star = expected_max_sharpe(n_trials, trial_sr_variance)
    dsr = probabilistic_sharpe_ratio(st, benchmark_sr=sr_star)
    psr0 = probabilistic_sharpe_ratio(st, benchmark_sr=0.0)
    ann = math.sqrt(periods_per_year)

    return DeflatedSharpe(
        dsr=dsr,
        psr_vs_zero=psr0,
        observed_sharpe=st.sharpe,
        observed_sharpe_annual=st.sharpe_annual,
        expected_max_sharpe=sr_star,
        expected_max_sharpe_annual=sr_star * ann,
        n_trials=n_trials,
        trial_sr_variance=trial_sr_variance,
        n_obs=st.n_obs,
        skew=st.skew,
        kurtosis=st.kurtosis,
    )


def min_track_record_length(
    stats_: SharpeStats, *, target_sr: float = 0.0, confidence: float = 0.95
) -> float:
    """Observations needed before the Sharpe is distinguishable from ``target_sr``.

    Reported alongside every backtest so that "promising" results on short samples are labelled
    as what they are. The doctrine's "insufficient sample" rule exists because of this number.
    """
    sr, g3, g4 = stats_.sharpe, stats_.skew, stats_.kurtosis
    if sr <= target_sr:
        return float("inf")
    z = stats.norm.ppf(confidence)
    variance = 1.0 - g3 * sr + ((g4 - 1.0) / 4.0) * sr**2
    if variance <= 0.0:
        return float("inf")
    return float(1.0 + variance * (z / (sr - target_sr)) ** 2)


# ---------------------------------------------------------------------------
# Supporting statistics. Reported together because any one of them alone misleads.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PerformanceReport:
    n_obs: int
    total_return: float
    cagr: float
    sharpe_annual: float
    sortino_annual: float
    max_drawdown: float
    calmar: float
    win_rate: float
    profit_factor: float
    skew: float
    kurtosis: float
    best: float
    worst: float
    avg_win: float
    avg_loss: float
    expectancy: float

    def __str__(self) -> str:
        return (
            f"n={self.n_obs} SR={self.sharpe_annual:.2f} Sortino={self.sortino_annual:.2f} "
            f"MaxDD={self.max_drawdown:.1%} Calmar={self.calmar:.2f} "
            f"win={self.win_rate:.1%} PF={self.profit_factor:.2f} "
            f"expectancy={self.expectancy:+.4f} skew={self.skew:+.2f}"
        )


def performance_report(
    returns: np.ndarray, *, periods_per_year: float = 252.0
) -> PerformanceReport:
    """Full performance picture.

    Win rate is reported but deliberately sits next to skew, expectancy and max drawdown. A high
    win rate with negative skew is the comfortable way to lose an account (pitfall P-039), and
    presenting the hit rate alone is how that happens.
    """
    r = np.asarray(returns, dtype="float64")
    r = r[np.isfinite(r)]
    n = r.size
    if n < 3:
        raise ValueError(f"need at least 3 finite returns, got {n}")

    st = sharpe_stats(r, periods_per_year=periods_per_year)
    equity = np.cumprod(1.0 + r)
    total = float(equity[-1] - 1.0)
    years = n / periods_per_year
    cagr = float(equity[-1] ** (1.0 / years) - 1.0) if years > 0 and equity[-1] > 0 else float("nan")

    peak = np.maximum.accumulate(equity)
    dd = equity / peak - 1.0
    max_dd = float(dd.min())

    downside = r[r < 0.0]
    dstd = float(downside.std(ddof=1)) if downside.size > 1 else float("nan")
    sortino = float(st.mean / dstd * math.sqrt(periods_per_year)) if dstd and dstd > 0 else float("nan")

    wins, losses = r[r > 0.0], r[r < 0.0]
    gross_win, gross_loss = float(wins.sum()), float(-losses.sum())

    return PerformanceReport(
        n_obs=n,
        total_return=total,
        cagr=cagr,
        sharpe_annual=st.sharpe_annual,
        sortino_annual=sortino,
        max_drawdown=max_dd,
        calmar=float(cagr / abs(max_dd)) if max_dd < 0 and cagr == cagr else float("nan"),
        win_rate=float(wins.size / n),
        profit_factor=float(gross_win / gross_loss) if gross_loss > 0 else float("inf"),
        skew=st.skew,
        kurtosis=st.kurtosis,
        best=float(r.max()),
        worst=float(r.min()),
        avg_win=float(wins.mean()) if wins.size else 0.0,
        avg_loss=float(losses.mean()) if losses.size else 0.0,
        expectancy=float(r.mean()),
    )
