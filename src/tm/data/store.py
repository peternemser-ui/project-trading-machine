"""Parquet bar store with integrity checks on read.

Layout: ``data/bars/<symbol>/<timeframe>.parquet``, one file per symbol-timeframe, sorted by
timestamp, UTC throughout. Timestamps are tz-aware UTC and that is non-negotiable: every
session, roll and blackout calculation depends on an unambiguous instant, and naive local
timestamps are how a backtest ends up trading a bar that had not happened yet.

Integrity is checked on *read*, not only on write, because a file can be corrupted, partially
written, or hand-edited between the two. Pitfall P-016: unadjusted series and roll artefacts
silently manufacture returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pandas as pd

from tm.config import project_root

BAR_COLUMNS: tuple[str, ...] = ("ts", "open", "high", "low", "close", "volume")


class Timeframe(StrEnum):
    """Supported bar sizes, with the multi-timeframe tier each belongs to.

    Three tiers, never collapsed (plan section 3): context sets permission, setup forms the
    signal, trigger times the entry.
    """

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"

    @property
    def minutes(self) -> int:
        return {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}[self.value]

    @property
    def tier(self) -> str:
        if self in (Timeframe.D1, Timeframe.H4):
            return "context"
        if self in (Timeframe.H1, Timeframe.M15):
            return "setup"
        return "trigger"

    @property
    def pandas_freq(self) -> str:
        return {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1D"}[
            self.value
        ]


class DataIntegrityError(ValueError):
    """A bar series failed a structural check. Never silently repaired."""


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    """What a series looks like, structurally. Feeds the data-integrity gate."""

    symbol: str
    timeframe: Timeframe
    n_bars: int
    first_ts: pd.Timestamp | None
    last_ts: pd.Timestamp | None
    n_duplicate_ts: int
    n_non_monotonic: int
    n_ohlc_violations: int
    n_negative_volume: int
    n_zero_range_bars: int
    max_gap_multiple: float
    median_gap_minutes: float

    @property
    def clean(self) -> bool:
        return (
            self.n_duplicate_ts == 0
            and self.n_non_monotonic == 0
            and self.n_ohlc_violations == 0
            and self.n_negative_volume == 0
        )

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.n_duplicate_ts:
            out.append(f"{self.n_duplicate_ts} duplicate timestamps")
        if self.n_non_monotonic:
            out.append(f"{self.n_non_monotonic} non-monotonic timestamps")
        if self.n_ohlc_violations:
            out.append(f"{self.n_ohlc_violations} OHLC violations (high<low or close outside range)")
        if self.n_negative_volume:
            out.append(f"{self.n_negative_volume} negative volumes")
        return out


def bars_dir(*, holdout: bool = False) -> Path:
    """Bar root. The holdout lives in a separate tree so a careless glob cannot reach it.

    Pitfall P-014: the holdout's entire value is in never having been seen.
    """
    return project_root() / ("data/holdout" if holdout else "data/bars")


def bar_path(symbol: str, timeframe: Timeframe | str, *, holdout: bool = False) -> Path:
    tf = Timeframe(timeframe)
    return bars_dir(holdout=holdout) / symbol / f"{tf.value}.parquet"


def write_bars(
    symbol: str,
    timeframe: Timeframe | str,
    df: pd.DataFrame,
    *,
    holdout: bool = False,
    overwrite: bool = False,
) -> Path:
    """Write a bar series, normalising and validating first.

    Refuses to write a series that fails a structural check. Writing dirty data and fixing it on
    read is how a data bug becomes permanent.
    """
    tf = Timeframe(timeframe)
    out = normalise(df, symbol=symbol, timeframe=tf)
    report = integrity(out, symbol=symbol, timeframe=tf)
    if not report.clean:
        raise DataIntegrityError(
            f"refusing to write {symbol} {tf.value}: " + "; ".join(report.problems())
        )
    path = bar_path(symbol, tf, holdout=holdout)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists; pass overwrite=True to replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(path, index=False, compression="zstd")
    return path


def append_bars(symbol: str, timeframe: Timeframe | str, df: pd.DataFrame) -> Path:
    """Merge new bars into an existing series, de-duplicating on timestamp.

    Later data wins on a timestamp collision: a revised bar from the vendor is more trustworthy
    than the one captured live mid-formation.
    """
    tf = Timeframe(timeframe)
    new = normalise(df, symbol=symbol, timeframe=tf)
    path = bar_path(symbol, tf)
    if path.exists():
        old = pd.read_parquet(path)
        combined = pd.concat([old, new], ignore_index=True)
        combined = combined.drop_duplicates(subset="ts", keep="last")
    else:
        combined = new
    combined = combined.sort_values("ts", kind="stable").reset_index(drop=True)
    return write_bars(symbol, tf, combined, overwrite=True)


def read_bars(
    symbol: str,
    timeframe: Timeframe | str,
    *,
    start: pd.Timestamp | str | None = None,
    end: pd.Timestamp | str | None = None,
    holdout: bool = False,
    check: bool = True,
) -> pd.DataFrame:
    """Read a bar series, validating structure unless explicitly told not to.

    ``end`` is inclusive. Slicing happens after validation so that a gap introduced by the slice
    is not mistaken for a gap in the stored data.
    """
    tf = Timeframe(timeframe)
    path = bar_path(symbol, tf, holdout=holdout)
    if not path.exists():
        raise FileNotFoundError(
            f"No stored bars for {symbol} {tf.value} at {path}. "
            f"Insufficient history is a gate, not a reason to shorten the lookback."
        )
    df = pd.read_parquet(path)
    df = normalise(df, symbol=symbol, timeframe=tf)
    if check:
        report = integrity(df, symbol=symbol, timeframe=tf)
        if not report.clean:
            raise DataIntegrityError(
                f"{symbol} {tf.value} failed integrity on read: " + "; ".join(report.problems())
            )
    if start is not None:
        df = df[df["ts"] >= pd.Timestamp(start, tz="UTC")]
    if end is not None:
        df = df[df["ts"] <= pd.Timestamp(end, tz="UTC")]
    return df.reset_index(drop=True)


def normalise(df: pd.DataFrame, *, symbol: str, timeframe: Timeframe) -> pd.DataFrame:
    """Canonical form: exact columns, UTC timestamps, float64 prices, sorted, de-duplicated.

    Deterministic by construction — the same input always produces the same bytes. The golden
    replay test depends on that, so nothing here may depend on dict ordering or locale.
    """
    missing = set(BAR_COLUMNS) - set(df.columns)
    if missing:
        raise DataIntegrityError(f"{symbol} {timeframe.value}: missing columns {sorted(missing)}")

    out = df.loc[:, list(BAR_COLUMNS)].copy()

    ts = pd.to_datetime(out["ts"], utc=True, errors="coerce")
    if ts.isna().any():
        n = int(ts.isna().sum())
        raise DataIntegrityError(f"{symbol} {timeframe.value}: {n} unparseable timestamps")
    out["ts"] = ts

    for col in ("open", "high", "low", "close"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")
    out["volume"] = pd.to_numeric(out["volume"], errors="coerce").astype("float64")

    if out[["open", "high", "low", "close"]].isna().any().any():
        n = int(out[["open", "high", "low", "close"]].isna().any(axis=1).sum())
        raise DataIntegrityError(f"{symbol} {timeframe.value}: {n} bars with unparseable prices")

    out = out.sort_values("ts", kind="stable").drop_duplicates(subset="ts", keep="last")
    return out.reset_index(drop=True)


def integrity(df: pd.DataFrame, *, symbol: str, timeframe: Timeframe) -> IntegrityReport:
    """Structural report. Computes, never repairs."""
    tf = timeframe
    n = len(df)
    if n == 0:
        return IntegrityReport(
            symbol=symbol, timeframe=tf, n_bars=0, first_ts=None, last_ts=None,
            n_duplicate_ts=0, n_non_monotonic=0, n_ohlc_violations=0,
            n_negative_volume=0, n_zero_range_bars=0,
            max_gap_multiple=0.0, median_gap_minutes=0.0,
        )

    ts = df["ts"]
    n_dup = int(ts.duplicated().sum())
    n_non_mono = int((ts.diff().dropna() <= pd.Timedelta(0)).sum())

    hi, lo, op, cl = df["high"], df["low"], df["open"], df["close"]
    # Tolerance in absolute price terms, scaled to the series, so a float wobble in the last
    # decimal of a parquet round-trip is not reported as a data defect.
    tol = float(cl.abs().median()) * 1e-9 if n else 0.0
    violations = (
        (hi < lo - tol)
        | (cl > hi + tol)
        | (cl < lo - tol)
        | (op > hi + tol)
        | (op < lo - tol)
    )
    n_ohlc = int(violations.sum())
    n_neg_vol = int((df["volume"] < 0).sum())
    n_zero_range = int(((hi - lo).abs() <= tol).sum())

    gaps = ts.diff().dropna()
    if len(gaps):
        gap_min = gaps.dt.total_seconds() / 60.0
        median_gap = float(gap_min.median())
        expected = float(tf.minutes)
        # Measure against the expected interval, not the observed median: a series that is
        # mostly gaps would otherwise normalise its own defect away.
        max_gap_mult = float(gap_min.max() / expected) if expected > 0 else 0.0
    else:
        median_gap, max_gap_mult = 0.0, 0.0

    return IntegrityReport(
        symbol=symbol,
        timeframe=tf,
        n_bars=n,
        first_ts=ts.iloc[0],
        last_ts=ts.iloc[-1],
        n_duplicate_ts=n_dup,
        n_non_monotonic=n_non_mono,
        n_ohlc_violations=n_ohlc,
        n_negative_volume=n_neg_vol,
        n_zero_range_bars=n_zero_range,
        max_gap_multiple=max_gap_mult,
        median_gap_minutes=median_gap,
    )


def available(*, holdout: bool = False) -> dict[str, list[str]]:
    """What is in the store: symbol -> list of timeframes."""
    root = bars_dir(holdout=holdout)
    out: dict[str, list[str]] = {}
    if not root.exists():
        return out
    for sym_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        tfs = sorted(p.stem for p in sym_dir.glob("*.parquet"))
        if tfs:
            out[sym_dir.name] = tfs
    return out


def resample(df: pd.DataFrame, target: Timeframe | str) -> pd.DataFrame:
    """Aggregate bars to a coarser timeframe.

    Label and closed are both ``left``, so a bar timestamped 10:00 covers [10:00, 10:05) and is
    only complete once that window has elapsed. Right-labelled bars are the classic way to leak
    one bar of future information into a backtest.
    """
    tf = Timeframe(target)
    out = (
        df.set_index("ts")
        .resample(tf.pandas_freq, label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()
    )
    return out.loc[:, list(BAR_COLUMNS)]


def closed_context_indices(
    ctx_ts: "pd.Series | pd.DatetimeIndex",
    ctx_tf: Timeframe | str,
    setup_ts: "pd.Series | pd.DatetimeIndex",
    setup_tf: Timeframe | str,
) -> "np.ndarray":
    """For each setup bar, the index of the latest context bar whose window has CLOSED by the
    time that setup bar closes. -1 where no context bar has closed yet.

    Bars are left-labelled: a bar stamped ``ts`` covers ``[ts, ts + tf)`` and is only usable
    once that window has elapsed. Selecting the context bar by *open* time (``ctx_ts <=
    setup_ts``) picks the bar still forming around the decision instant — and when that bar was
    aggregated over the full series, as every precomputed backtest frame is, the decision reads
    up to one whole context window of the future. A 1h decision against a 1d context frame saw
    the rest of the day. This is the S12-class lookahead ("at 10:15 a 10:00-11:00 bar is not
    available"), and every context lookup must route through here.
    """
    import numpy as np

    ctx_close = pd.DatetimeIndex(ctx_ts).asi8 + Timeframe(ctx_tf).minutes * 60_000_000_000
    decision = pd.DatetimeIndex(setup_ts).asi8 + Timeframe(setup_tf).minutes * 60_000_000_000
    return np.searchsorted(ctx_close, decision, side="right") - 1


def closed_context_index(
    ctx_ts: "pd.Series | pd.DatetimeIndex",
    ctx_tf: Timeframe | str,
    bar_ts: "pd.Timestamp",
    setup_tf: Timeframe | str,
) -> int:
    """Scalar form of :func:`closed_context_indices` for one setup bar."""
    return int(closed_context_indices(ctx_ts, ctx_tf, [bar_ts], setup_tf)[0])
