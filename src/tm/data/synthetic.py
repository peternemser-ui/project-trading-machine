"""Deterministic synthetic bar generator.

Two jobs, both essential before IB Gateway is connected:

1. **Build and test the whole pipeline offline.** Features, sizing, backtest, validation and the
   golden-replay test all need bars. Waiting for a broker connection to start testing is how
   untested code reaches production.

2. **Validate the validator.** The Phase 1 acceptance test requires a *deliberately overfittable*
   series: pure noise with no edge whatsoever. Any strategy that looks profitable on it is
   overfit by construction, so PBO must come back near 1.0 and the Deflated Sharpe Ratio must
   fail. A validation harness that cannot detect a known-fake edge cannot be trusted on a real
   one, and that is the single cheapest check in the entire build.

Every series is a pure function of ``(symbol, seed, start, n_bars, regime)``. No wall clock, no
global RNG. Identical arguments always produce byte-identical parquet, because the golden-replay
test depends on it.

**This data is fake and is labelled as such.** ``generate`` stamps a marker attribute and
``write_synthetic`` writes to a separate ``data/bars/<symbol>`` tree only when explicitly told
to. Synthetic bars must never be mistaken for market data — a backtest run on noise that someone
later reads as real is worse than no backtest.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import pandas as pd

from tm.data.store import BAR_COLUMNS, Timeframe
from tm.instruments import Instrument


class Regime(StrEnum):
    """What the generated series is built to contain.

    ``NOISE`` is the important one: a random walk with no autocorrelation and therefore no
    exploitable structure. It is the control case for the validator.
    """

    NOISE = "noise"  # driftless random walk: NO edge exists. Validator control case.
    TRENDING = "trending"  # persistent drift with momentum autocorrelation
    MEAN_REVERTING = "mean_reverting"  # Ornstein-Uhlenbeck style pull to a moving level
    REGIME_SWITCHING = "regime_switching"  # alternating trend and range blocks
    VOL_CLUSTERED = "vol_clustered"  # GARCH-like vol persistence, no return predictability


@dataclass(frozen=True, slots=True)
class SyntheticSpec:
    symbol: str
    timeframe: Timeframe
    regime: Regime
    seed: int
    n_bars: int
    start: pd.Timestamp
    start_price: float
    annual_vol: float = 0.18
    annual_drift: float = 0.0
    # Regime-specific knobs.
    # AR(1) coefficient on returns, TRENDING only. 0.08 produces mild momentum that survives
    # an hourly autocorrelation test but does NOT register as a trend on a resampled daily
    # frame: the path stays inefficient, so a trend sleeve's context tier correctly refuses it.
    # 0.25 produces trends a daily efficiency_ratio test can actually see, which is what the
    # S1 inspection needs in order to be inspectable at all.
    momentum_phi: float = 0.25
    reversion_kappa: float = 0.05  # pull strength, MEAN_REVERTING only
    switch_every: int = 500  # bars per block, REGIME_SWITCHING only
    vol_persistence: float = 0.92  # GARCH beta, VOL_CLUSTERED only

    def fingerprint(self) -> str:
        """Stable identifier, so a test can assert which series it is looking at."""
        return (
            f"{self.symbol}:{self.timeframe.value}:{self.regime.value}:"
            f"seed{self.seed}:n{self.n_bars}:{self.start.strftime('%Y%m%dT%H%M%SZ')}"
        )


def _bars_per_year(timeframe: Timeframe, *, session: str) -> float:
    """Bars per year, used to scale annual vol down to per-bar vol."""
    days = 365.0 if session == "true_24_7" else 252.0
    hours_per_day = 24.0 if session == "true_24_7" else 23.0
    if timeframe is Timeframe.D1:
        return days
    return days * (hours_per_day * 60.0 / timeframe.minutes)


def _returns(spec: SyntheticSpec, per_bar_vol: float, per_bar_drift: float) -> np.ndarray:
    """Generate the return series for the requested regime."""
    rng = np.random.default_rng(spec.seed)
    n = spec.n_bars
    z = rng.standard_normal(n)

    if spec.regime is Regime.NOISE:
        # Driftless, independent. By construction there is nothing to find.
        return z * per_bar_vol

    if spec.regime is Regime.TRENDING:
        # AR(1) momentum plus a slow-switching drift regime. The switching matters: pure AR(1)
        # with constant drift wanders, and a trend sleeve needs sustained directional runs with
        # an efficient path, which is what a persistent drift sign produces.
        r = np.empty(n)
        phi = spec.momentum_phi
        rng2 = np.random.default_rng(spec.seed + 54321)
        # Mean run length of about 45 bars, so a resampled daily frame sees multi-week legs.
        flips = rng2.random(n) < (1.0 / 45.0)
        sign = 1.0
        # Drift calibrated so price stays a REALISTIC distance from a 40-bar anchor. At
        # 0.35 x vol the series ran 12+ ATRs from its anchor, which no market does, and the
        # trend sleeve correctly refused every bar as "already in the last third". Scaling the
        # strength of synthetic trends until a sleeve fires would be fitting the data to the
        # strategy; this is calibrating the generator to resemble a market, which is the
        # opposite. Target is roughly 2-5 ATRs of deviation at the peak of a run.
        drift_mag = max(abs(per_bar_drift), per_bar_vol * 0.08)
        r[0] = z[0] * per_bar_vol + sign * drift_mag
        for i in range(1, n):
            if flips[i]:
                sign = -sign
            r[i] = phi * r[i - 1] + z[i] * per_bar_vol + sign * drift_mag
        return r

    if spec.regime is Regime.MEAN_REVERTING:
        # Pull log-price toward a MOVING anchor (an EWMA of itself), not toward the start price.
        #
        # Reverting to a fixed origin confines the series to a narrow band forever, which is not
        # a market and gives the mean-reversion sleeve nothing realistic to trade. A moving
        # anchor lets the level wander while short-horizon deviations still revert, which is the
        # structure S2 actually depends on.
        r = np.empty(n)
        log_p = 0.0
        anchor = 0.0
        k = spec.reversion_kappa
        # Anchor half-life of ~40 bars: slow enough that reversion is exploitable at the
        # 1-24 hour horizon, fast enough that the level is free to drift over months.
        anchor_alpha = 1.0 - 0.5 ** (1.0 / 40.0)
        for i in range(n):
            r[i] = -k * (log_p - anchor) + z[i] * per_bar_vol + per_bar_drift
            log_p += r[i]
            anchor += anchor_alpha * (log_p - anchor)
        return r

    if spec.regime is Regime.REGIME_SWITCHING:
        r = np.empty(n)
        block = max(1, spec.switch_every)
        log_dev, phi, k = 0.0, spec.momentum_phi, spec.reversion_kappa
        prev = 0.0
        for i in range(n):
            trending_block = (i // block) % 2 == 0
            if trending_block:
                r[i] = phi * prev + z[i] * per_bar_vol + per_bar_drift
                log_dev = 0.0
            else:
                r[i] = -k * log_dev + z[i] * per_bar_vol
                log_dev += r[i]
            prev = r[i]
        return r

    if spec.regime is Regime.VOL_CLUSTERED:
        # Persistent variance, zero return predictability: the trap case. A strategy that
        # "works" here is fitting vol clustering, not direction.
        #
        # alpha + beta must be strictly < 1 or this is IGARCH: with no weight on the long-run
        # level the variance is a random walk that drifts to zero, and the series quietly comes
        # out at a fraction of the requested volatility.
        beta = min(spec.vol_persistence, 0.97)
        alpha = 0.08
        if alpha + beta >= 1.0:
            alpha = max(1e-6, 0.99 - beta)
        omega_weight = 1.0 - alpha - beta
        long_run = per_bar_vol**2
        r = np.empty(n)
        var = long_run
        for i in range(n):
            var = omega_weight * long_run + alpha * (r[i - 1] ** 2 if i else long_run) + beta * var
            r[i] = z[i] * np.sqrt(max(var, 1e-18))
        return r

    raise ValueError(f"Unhandled regime {spec.regime!r}")


def generate(spec: SyntheticSpec, instrument: Instrument | None = None) -> pd.DataFrame:
    """Build a synthetic OHLCV series.

    Intrabar high/low are derived from a separate RNG stream so that changing the bar count does
    not alter earlier bars' ranges. Prices are snapped to the instrument's tick grid when an
    instrument is supplied, because a backtest that fills at sub-tick prices reports edge that
    cannot be captured.
    """
    session = instrument.session.value if instrument is not None else "near_24_5"
    bpy = _bars_per_year(spec.timeframe, session=session)
    per_bar_vol = spec.annual_vol / np.sqrt(bpy)
    per_bar_drift = spec.annual_drift / bpy

    r = _returns(spec, per_bar_vol, per_bar_drift)
    close = spec.start_price * np.exp(np.cumsum(r))
    open_ = np.concatenate([[spec.start_price], close[:-1]])

    # Independent stream for intrabar extremes, keyed off the same seed.
    rng2 = np.random.default_rng(spec.seed + 1_000_003)
    body = np.abs(close - open_)
    wick = np.abs(rng2.standard_normal(spec.n_bars)) * per_bar_vol * close * 0.5
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - np.abs(rng2.standard_normal(spec.n_bars)) * per_bar_vol * close * 0.5
    low = np.minimum(low, np.minimum(open_, close))
    high = np.maximum(high, np.maximum(open_, close))

    volume = np.round(
        1000.0 * (1.0 + 2.0 * body / np.maximum(per_bar_vol * close, 1e-12))
        * (1.0 + 0.3 * np.abs(rng2.standard_normal(spec.n_bars)))
    )

    ts = pd.date_range(
        start=spec.start, periods=spec.n_bars, freq=spec.timeframe.pandas_freq, tz="UTC"
    )

    df = pd.DataFrame(
        {
            "ts": ts,
            "open": open_.astype("float64"),
            "high": high.astype("float64"),
            "low": low.astype("float64"),
            "close": close.astype("float64"),
            "volume": volume.astype("float64"),
        }
    )

    if instrument is not None:
        for col in ("open", "high", "low", "close"):
            df[col] = [instrument.round_to_tick(float(v)) for v in df[col]]
        # Re-impose OHLC consistency after snapping, which can otherwise push close outside
        # the rounded high/low by one tick.
        df["high"] = df[["open", "high", "low", "close"]].max(axis=1)
        df["low"] = df[["open", "high", "low", "close"]].min(axis=1)

    df.attrs["synthetic"] = True
    df.attrs["fingerprint"] = spec.fingerprint()
    df.attrs["regime"] = spec.regime.value
    return df.loc[:, list(BAR_COLUMNS)]


def noise_series(
    symbol: str = "SYNTH",
    *,
    timeframe: Timeframe = Timeframe.H1,
    n_bars: int = 20_000,
    seed: int = 20261011,
    start: str = "2022-01-03 00:00:00Z",
    start_price: float = 5000.0,
    annual_vol: float = 0.18,
) -> pd.DataFrame:
    """The validator's control case: a driftless random walk with no exploitable structure.

    Used by the Phase 1 acceptance test. Any apparent edge found here is overfitting, full stop,
    so the harness must report PBO near 1.0 and a failing DSR.
    """
    return generate(
        SyntheticSpec(
            symbol=symbol,
            timeframe=timeframe,
            regime=Regime.NOISE,
            seed=seed,
            n_bars=n_bars,
            start=pd.Timestamp(start),
            start_price=start_price,
            annual_vol=annual_vol,
        )
    )
