"""Feature computation. **Every number in the system originates here.**

Three rules govern this module, and all three are load-bearing:

1. **No lookahead, ever.** A feature at bar *i* may read bars 0..*i* and nothing else. Rolling
   windows are left-closed, higher-timeframe values are only available after the higher bar has
   *closed*, and any feature needing a forward return is computed in a separate labelling module
   that is never joined to the signal path.

2. **Provenance on everything.** Each feature carries a stable ``feature_id``, the source series
   and the bar timestamp it was computed from. That triple is what lets an assumption be tagged
   ``DATA-verified`` rather than ``CONVENTION`` (hard rule H1). A number without provenance is a
   convention wearing a chart.

3. **Determinism.** Same bars in, byte-identical features out. No wall clock, no global RNG, no
   dict-ordering dependence. The golden-replay test asserts this, and the whole claim that the
   backtest resembles live trading rests on it.

Seats never estimate a number from a chart (rule H8). They read this output.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

from tm.data.store import Timeframe
from tm.instruments import Instrument

#: Bumped whenever a feature definition changes meaning. Stamped into every feature set, so a
#: stored decision can always be traced to the feature semantics that produced it.
#: 1.1.0: added ema_trend (+distance/slope), prior-window Donchian breakout levels and
#: transition state, and MACD with crossover state. No existing feature changed meaning.
FEATURE_VERSION = "1.1.0"

#: Minimum bars before any feature is emitted. Insufficient history is a gate, not a reason to
#: shorten the lookback (gate: data_integrity.min_bars_for_features).
MIN_BARS = 250


class InsufficientHistory(ValueError):
    """Not enough bars to compute the feature set honestly."""


@dataclass(frozen=True, slots=True)
class FeatureDef:
    """A feature's identity and meaning. The registry is the documentation."""

    feature_id: str
    description: str
    source: str  # which input series it derives from
    window: int | None
    kind: Literal["level", "ratio", "zscore", "percentile", "state", "count"]


#: The feature registry. ``feature_id`` strings appear verbatim in assumption ledgers and in
#: falsifier observables, so they are an API: renaming one breaks historical decision rows.
REGISTRY: dict[str, FeatureDef] = {
    d.feature_id: d
    for d in [
        # --- price and range -------------------------------------------
        FeatureDef("close", "Bar close", "ohlcv.close", None, "level"),
        FeatureDef("tr", "True range", "ohlcv.hlc", 1, "level"),
        FeatureDef("atr_14", "Wilder ATR, 14", "ohlcv.hlc", 14, "level"),
        FeatureDef("atr_pct_14", "ATR as fraction of close", "ohlcv.hlc", 14, "ratio"),
        # --- volatility -------------------------------------------------
        FeatureDef("ret_log", "Log return, bar over bar", "ohlcv.close", 1, "ratio"),
        FeatureDef("vol_ewma", "EWMA stdev of log returns", "ret_log", None, "ratio"),
        FeatureDef("vol_ewma_ann", "EWMA vol, annualised", "ret_log", None, "ratio"),
        FeatureDef("vol_pct_rank", "Vol percentile within lookback", "vol_ewma", 252, "percentile"),
        FeatureDef("vol_regime", "low | normal | high | extreme", "vol_pct_rank", 252, "state"),
        # --- trend ------------------------------------------------------
        FeatureDef("ema_fast", "EMA, fast span", "ohlcv.close", None, "level"),
        FeatureDef("ema_slow", "EMA, slow span", "ohlcv.close", None, "level"),
        FeatureDef("ema_spread_atr", "(fast-slow) in ATR units", "ema_fast", None, "ratio"),
        FeatureDef("tsmom", "Log return over the momentum lookback", "ohlcv.close", None, "ratio"),
        FeatureDef("tsmom_vol_scaled", "tsmom / (vol * sqrt(lookback))", "tsmom", None, "ratio"),
        FeatureDef("efficiency_ratio", "Net move / summed absolute moves (0..1)", "ohlcv.close", None, "ratio"),
        FeatureDef("donchian_pos", "Position in the N-bar high-low channel (0..1)", "ohlcv.hl", None, "ratio"),
        FeatureDef("trend_state", "up | down | range", "ema_spread_atr", None, "state"),
        # --- trend direction / breakout (feature contracts from the AUTO TRADE STUDIO
        # --- package, 2026-10-16; completed bars only, prior-window Donchian) ---
        FeatureDef("ema_trend", "EMA, trend span (directional filter)", "ohlcv.close", None, "level"),
        FeatureDef("ema_trend_dist_atr", "(close - ema_trend) in ATR units", "ema_trend", None, "ratio"),
        FeatureDef("ema_trend_slope_atr", "(ema_trend[t] - ema_trend[t-k]) in ATR units", "ema_trend", None, "ratio"),
        FeatureDef("donchian_upper_prev", "Max high of the PRIOR n bars — the tested bar is excluded from its own channel", "ohlcv.hl", None, "level"),
        FeatureDef("donchian_lower_prev", "Min low of the PRIOR n bars — the tested bar is excluded from its own channel", "ohlcv.hl", None, "level"),
        FeatureDef("donchian_break", "long | short | none — a TRANSITION into the breakout on this completed close, not a level being continuously exceeded", "donchian_upper_prev", None, "state"),
        FeatureDef("macd", "EMA(fast) - EMA(slow) of close", "ohlcv.close", None, "level"),
        FeatureDef("macd_signal", "EMA(signal span) of MACD", "macd", None, "level"),
        FeatureDef("macd_hist", "MACD - signal", "macd", None, "level"),
        FeatureDef("macd_cross", "golden | death | none — MACD crossed its signal on this completed bar", "macd_hist", None, "state"),
        # --- mean reversion ---------------------------------------------
        FeatureDef("anchor_ewma", "EWMA price anchor", "ohlcv.close", None, "level"),
        FeatureDef("dev_atr", "(close - anchor) in ATR units", "anchor_ewma", None, "zscore"),
        FeatureDef("zscore", "Z-score of close vs rolling mean/stdev", "ohlcv.close", None, "zscore"),
        FeatureDef("rsi_14", "Wilder RSI, 14", "ohlcv.close", 14, "ratio"),
        FeatureDef("bb_pos", "Position within Bollinger band (0..1)", "ohlcv.close", None, "ratio"),
        # --- microstructure / liquidity ---------------------------------
        FeatureDef("range_pct", "(high-low)/close", "ohlcv.hl", 1, "ratio"),
        FeatureDef("volume", "Bar volume", "ohlcv.volume", None, "level"),
        FeatureDef("volume_rel", "Volume / rolling median volume", "ohlcv.volume", None, "ratio"),
        FeatureDef("gap_atr", "(open - prior close) in ATR units", "ohlcv.oc", 1, "zscore"),
        FeatureDef("spread_proxy_ticks", "Corwin-Schultz style spread estimate, in ticks. RELATIVE USE ONLY -- conflates volatility with spread on volatile bars", "ohlcv.hl", 2, "level"),
        FeatureDef("spread_proxy_median", "Rolling median of spread_proxy_ticks, the baseline the proxy is read against", "spread_proxy_ticks", 120, "level"),
        # --- bar bookkeeping --------------------------------------------
        FeatureDef("bars_available", "Bars used to compute this set", "ohlcv", None, "count"),
    ]
}


@dataclass(frozen=True, slots=True)
class Provenance:
    """Where one feature value came from. Attached to every emitted number."""

    feature_id: str
    source: str
    symbol: str
    timeframe: str
    bar_ts: str  # ISO8601 UTC of the bar the value was computed from
    feature_version: str

    def tag(self) -> str:
        """The ``@feature_id / source / timestamp`` form the assumption ledger expects."""
        return f"@{self.feature_id}/{self.symbol}:{self.timeframe}/{self.bar_ts}"


@dataclass(frozen=True, slots=True)
class FeatureSet:
    """Computed features for one instrument at one instant, with full provenance.

    This object is what a seat reads. It contains no chart, no image and no prose, which is the
    structural reason a seat cannot eyeball a level.
    """

    symbol: str
    timeframe: str
    bar_ts: pd.Timestamp
    values: dict[str, float | str | int]
    provenance: dict[str, Provenance]
    params: dict[str, Any]
    feature_version: str = FEATURE_VERSION

    def __getitem__(self, key: str) -> float | str | int:
        try:
            return self.values[key]
        except KeyError:
            raise KeyError(
                f"{key!r} is not a computed feature. Known: {sorted(self.values)}. "
                f"A number that is not in the feature set must not be estimated."
            ) from None

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def num(self, key: str) -> float:
        """Fetch a numeric feature, refusing silently-NaN values."""
        v = self[key]
        if isinstance(v, str):
            raise TypeError(f"{key!r} is a state feature ({v!r}), not numeric")
        f = float(v)
        if f != f:
            raise ValueError(
                f"{key!r} is NaN at {self.bar_ts}. A NaN feature must gate the decision, not "
                f"propagate into sizing as a zero."
            )
        return f

    def data_verified_tag(self, key: str) -> str:
        return self.provenance[key].tag()

    def to_json(self, *, indent: int = 2) -> str:
        """Canonical JSON. Sorted keys and fixed float formatting, for byte-identical replay."""
        payload = {
            "schema": "tm.featureset/1",
            "feature_version": self.feature_version,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "bar_ts": self.bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "params": self.params,
            "values": {k: _round_for_json(v) for k, v in sorted(self.values.items())},
            "provenance": {
                k: self.provenance[k].tag() for k in sorted(self.provenance)
            },
        }
        return json.dumps(payload, indent=indent, sort_keys=True, ensure_ascii=True)


def _round_for_json(v: float | str | int) -> float | str | int:
    """Fixed precision in serialised output.

    Full float repr would make the golden replay test sensitive to the last bit of a platform's
    libm, which is noise rather than a real regression.
    """
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        return v
    f = float(v)
    if f != f or f in (float("inf"), float("-inf")):
        return None  # type: ignore[return-value]
    return float(f"{f:.10g}")


@dataclass(frozen=True, slots=True)
class FeatureParams:
    """All lookbacks in one place.

    Changing any of these is a new trial (hard rule H12) and must be logged in ``trials.csv``.
    Defaults are deliberately round numbers, not optimised ones: a lookback tuned before the
    validation harness exists is a free parameter spent on nothing.
    """

    atr_lookback: int = 14
    vol_halflife: int = 20
    vol_rank_window: int = 252
    ema_fast: int = 20
    ema_slow: int = 60
    tsmom_lookback: int = 60
    efficiency_window: int = 20
    donchian_window: int = 40
    anchor_halflife: int = 40
    zscore_window: int = 40
    rsi_lookback: int = 14
    bb_window: int = 20
    bb_sigma: float = 2.0
    volume_median_window: int = 40
    # Studio package contracts (research starting values, not claims of optimal settings):
    # EMA(50) direction with slope over k=3 completed bars; prior-20-bar breakout channel;
    # MACD 12/26/9.
    trend_ema_span: int = 50
    trend_slope_bars: int = 3
    breakout_window: int = 20
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    bars_per_year: float = 252.0 * 23.0  # near-24/5 default; overridden per instrument

    def to_dict(self) -> dict[str, Any]:
        return {
            "atr_lookback": self.atr_lookback,
            "vol_halflife": self.vol_halflife,
            "vol_rank_window": self.vol_rank_window,
            "ema_fast": self.ema_fast,
            "ema_slow": self.ema_slow,
            "tsmom_lookback": self.tsmom_lookback,
            "efficiency_window": self.efficiency_window,
            "donchian_window": self.donchian_window,
            "anchor_halflife": self.anchor_halflife,
            "zscore_window": self.zscore_window,
            "rsi_lookback": self.rsi_lookback,
            "bb_window": self.bb_window,
            "bb_sigma": self.bb_sigma,
            "volume_median_window": self.volume_median_window,
            "trend_ema_span": self.trend_ema_span,
            "trend_slope_bars": self.trend_slope_bars,
            "breakout_window": self.breakout_window,
            "macd_fast": self.macd_fast,
            "macd_slow": self.macd_slow,
            "macd_signal": self.macd_signal,
            "bars_per_year": self.bars_per_year,
        }


# ---------------------------------------------------------------------------
# Vectorised feature frame. One pass, no lookahead.
# ---------------------------------------------------------------------------


def compute_frame(
    bars: pd.DataFrame,
    instrument: Instrument,
    timeframe: Timeframe | str,
    params: FeatureParams | None = None,
) -> pd.DataFrame:
    """Compute the full feature frame for a bar series.

    Returns a frame indexed positionally with a ``ts`` column and one column per feature. Every
    column at row *i* depends only on rows 0..*i*.
    """
    tf = Timeframe(timeframe)
    p = params or FeatureParams()
    if len(bars) < MIN_BARS:
        raise InsufficientHistory(
            f"{instrument.symbol} {tf.value}: {len(bars)} bars, need at least {MIN_BARS}. "
            f"Insufficient history is a gate, not a reason to shorten the lookback."
        )

    df = bars.reset_index(drop=True).copy()
    o, h, l, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
    prev_c = c.shift(1)

    out = pd.DataFrame({"ts": df["ts"]})
    out["close"] = c
    out["volume"] = v

    # --- true range and ATR (Wilder) -----------------------------------
    tr = pd.concat([(h - l).abs(), (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    out["tr"] = tr
    # Wilder smoothing is an EWM with alpha = 1/n, adjust=False. min_periods guards the warmup
    # so the first bars are NaN rather than a partially-formed average pretending to be an ATR.
    out["atr_14"] = tr.ewm(alpha=1.0 / p.atr_lookback, adjust=False, min_periods=p.atr_lookback).mean()
    out["atr_pct_14"] = out["atr_14"] / c

    # --- returns and volatility ----------------------------------------
    ret = np.log(c / prev_c)
    out["ret_log"] = ret
    vol = ret.ewm(halflife=p.vol_halflife, adjust=False, min_periods=p.vol_halflife).std()
    out["vol_ewma"] = vol
    out["vol_ewma_ann"] = vol * np.sqrt(p.bars_per_year)
    # Percentile rank within a trailing window, computed on the window ENDING at this bar.
    out["vol_pct_rank"] = vol.rolling(p.vol_rank_window, min_periods=p.vol_rank_window // 2).rank(pct=True)
    out["vol_regime"] = _classify_vol(out["vol_pct_rank"])

    # --- trend ----------------------------------------------------------
    ema_f = c.ewm(span=p.ema_fast, adjust=False, min_periods=p.ema_fast).mean()
    ema_s = c.ewm(span=p.ema_slow, adjust=False, min_periods=p.ema_slow).mean()
    out["ema_fast"] = ema_f
    out["ema_slow"] = ema_s
    out["ema_spread_atr"] = (ema_f - ema_s) / out["atr_14"]

    out["tsmom"] = np.log(c / c.shift(p.tsmom_lookback))
    # Vol-scaled momentum: the comparable-across-instruments form. A 2% move in MES and a 2%
    # move in MBT are not the same signal, and sizing on the raw number concentrates risk in
    # whatever happens to be most volatile (pitfall P-003).
    out["tsmom_vol_scaled"] = out["tsmom"] / (vol * np.sqrt(p.tsmom_lookback))

    net = (c - c.shift(p.efficiency_window)).abs()
    path = c.diff().abs().rolling(p.efficiency_window, min_periods=p.efficiency_window).sum()
    out["efficiency_ratio"] = (net / path).replace([np.inf, -np.inf], np.nan)

    hh = h.rolling(p.donchian_window, min_periods=p.donchian_window).max()
    ll = l.rolling(p.donchian_window, min_periods=p.donchian_window).min()
    span = (hh - ll).replace(0.0, np.nan)
    out["donchian_pos"] = ((c - ll) / span).clip(0.0, 1.0)

    out["trend_state"] = _classify_trend(out["ema_spread_atr"], out["efficiency_ratio"])

    # --- trend direction filter (studio contract: EMA span 50, slope over k completed bars) --
    ema_t = c.ewm(span=p.trend_ema_span, adjust=False, min_periods=p.trend_ema_span).mean()
    out["ema_trend"] = ema_t
    out["ema_trend_dist_atr"] = (c - ema_t) / out["atr_14"]
    out["ema_trend_slope_atr"] = (ema_t - ema_t.shift(p.trend_slope_bars)) / out["atr_14"]

    # --- prior-window Donchian breakout (studio contract) ----------------
    # The tested bar is EXCLUDED from its own channel: at bar t the levels come from bars
    # [t-n, t-1]. A channel that includes the tested bar's own high can never be broken by it,
    # and a channel recomputed including t is the subtle variant of the same error.
    up_prev = h.shift(1).rolling(p.breakout_window, min_periods=p.breakout_window).max()
    lo_prev = l.shift(1).rolling(p.breakout_window, min_periods=p.breakout_window).min()
    out["donchian_upper_prev"] = up_prev
    out["donchian_lower_prev"] = lo_prev
    # Transition semantics: the break fires on the completed close that first exceeds the
    # level, not continuously while price stays beyond it. Strict inequality: touching the
    # level exactly is not a break.
    above = c > up_prev
    below = c < lo_prev
    break_known = (
        up_prev.notna() & lo_prev.notna()
        & up_prev.shift(1).notna() & lo_prev.shift(1).notna()
    )
    brk = np.where(
        above & ~above.shift(1, fill_value=False), "long",
        np.where(below & ~below.shift(1, fill_value=False), "short", "none"),
    )
    out["donchian_break"] = pd.Series(brk, index=c.index).where(break_known, other="unknown")

    # --- MACD (studio contract: 12/26/9, shared explicit seeding) --------
    macd = (
        c.ewm(span=p.macd_fast, adjust=False, min_periods=p.macd_fast).mean()
        - c.ewm(span=p.macd_slow, adjust=False, min_periods=p.macd_slow).mean()
    )
    macd_sig = macd.ewm(span=p.macd_signal, adjust=False, min_periods=p.macd_signal).mean()
    out["macd"] = macd
    out["macd_signal"] = macd_sig
    out["macd_hist"] = macd - macd_sig
    hist_pos = out["macd_hist"] > 0
    hist_neg = out["macd_hist"] < 0
    cross_known = out["macd_hist"].notna() & out["macd_hist"].shift(1).notna()
    crossed = np.where(
        hist_pos & ~hist_pos.shift(1, fill_value=False), "golden",
        np.where(hist_neg & ~hist_neg.shift(1, fill_value=False), "death", "none"),
    )
    out["macd_cross"] = pd.Series(crossed, index=c.index).where(cross_known, other="unknown")

    # --- mean reversion -------------------------------------------------
    anchor = c.ewm(halflife=p.anchor_halflife, adjust=False, min_periods=p.anchor_halflife).mean()
    out["anchor_ewma"] = anchor
    out["dev_atr"] = (c - anchor) / out["atr_14"]

    roll_mean = c.rolling(p.zscore_window, min_periods=p.zscore_window).mean()
    roll_std = c.rolling(p.zscore_window, min_periods=p.zscore_window).std(ddof=0).replace(0.0, np.nan)
    out["zscore"] = (c - roll_mean) / roll_std

    out["rsi_14"] = _wilder_rsi(c, p.rsi_lookback)

    bb_mean = c.rolling(p.bb_window, min_periods=p.bb_window).mean()
    bb_std = c.rolling(p.bb_window, min_periods=p.bb_window).std(ddof=0)
    bb_lo, bb_hi = bb_mean - p.bb_sigma * bb_std, bb_mean + p.bb_sigma * bb_std
    bb_span = (bb_hi - bb_lo).replace(0.0, np.nan)
    out["bb_pos"] = ((c - bb_lo) / bb_span).clip(-1.0, 2.0)

    # --- microstructure -------------------------------------------------
    out["range_pct"] = (h - l) / c
    med_v = v.rolling(p.volume_median_window, min_periods=p.volume_median_window).median().replace(0.0, np.nan)
    out["volume_rel"] = v / med_v
    out["gap_atr"] = (o - prev_c) / out["atr_14"]
    out["spread_proxy_ticks"] = _spread_proxy(h, l, c, instrument.tick_size)
    # The proxy is only meaningful against its own history, so the baseline is a feature too.
    out["spread_proxy_median"] = (
        out["spread_proxy_ticks"].rolling(120, min_periods=60).median()
    )

    out["bars_available"] = np.arange(1, len(df) + 1, dtype="int64")

    return out


def _classify_vol(pct_rank: pd.Series) -> pd.Series:
    """Vol regime from the trailing percentile. NaN stays NaN — unknown is not 'normal'."""
    conditions = [pct_rank < 0.25, pct_rank < 0.75, pct_rank < 0.95]
    choices = ["low", "normal", "high"]
    result = np.select(conditions, choices, default="extreme")
    return pd.Series(result, index=pct_rank.index).where(pct_rank.notna(), other="unknown")


def _classify_trend(spread_atr: pd.Series, efficiency: pd.Series) -> pd.Series:
    """Trend state requires BOTH directional separation and path efficiency.

    EMA separation alone labels a choppy drift as a trend, which is precisely the state where
    the trend sleeve bleeds and the mean-reversion sleeve earns. Requiring efficiency as well is
    what makes the regime router do real work rather than relabel the same thing twice.
    """
    strong = spread_atr.abs() >= 0.5
    efficient = efficiency >= 0.3
    up = strong & efficient & (spread_atr > 0)
    down = strong & efficient & (spread_atr < 0)
    result = np.where(up, "up", np.where(down, "down", "range"))
    known = spread_atr.notna() & efficiency.notna()
    return pd.Series(result, index=spread_atr.index).where(known, other="unknown")


def _wilder_rsi(close: pd.Series, n: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # All-gain window: RS is infinite, RSI is 100. Leave a true all-loss window at 0.
    rsi = rsi.where(avg_loss.ne(0.0) | avg_gain.isna(), 100.0)
    return rsi


def _spread_proxy(high: pd.Series, low: pd.Series, close: pd.Series, tick: float) -> pd.Series:
    """Corwin-Schultz high-low spread estimator, expressed in ticks.

    A proxy, and labelled as one. It estimates an *effective* spread from bar extremes and is no
    substitute for a real quoted spread, which only arrives with live market data in Phase 4.
    The liquidity gate uses the real quote when available and this estimate only for historical
    gate replay, where no quote exists.
    """
    hl = np.log(high / low)
    beta = (hl**2).rolling(2, min_periods=2).sum()
    h2 = high.rolling(2, min_periods=2).max()
    l2 = low.rolling(2, min_periods=2).min()
    gamma = np.log(h2 / l2) ** 2

    k = 3.0 - 2.0 * np.sqrt(2.0)
    alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / k - np.sqrt(gamma / k)
    spread = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))
    # Negative estimates are a known artefact of the estimator, not a negative spread.
    spread = spread.clip(lower=0.0)
    return (spread * close / tick) if tick > 0 else pd.Series(np.nan, index=close.index)


# ---------------------------------------------------------------------------
# Point-in-time extraction.
# ---------------------------------------------------------------------------


def at_bar(
    frame: pd.DataFrame,
    instrument: Instrument,
    timeframe: Timeframe | str,
    index: int = -1,
    params: FeatureParams | None = None,
) -> FeatureSet:
    """Extract one bar's features as a provenance-carrying FeatureSet."""
    tf = Timeframe(timeframe)
    p = params or FeatureParams()
    row = frame.iloc[index]
    bar_ts = pd.Timestamp(row["ts"])
    ts_iso = bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ")

    values: dict[str, float | str | int] = {}
    prov: dict[str, Provenance] = {}
    for col in frame.columns:
        if col == "ts":
            continue
        raw = row[col]
        values[col] = raw if isinstance(raw, str) else float(raw)
        definition = REGISTRY.get(col)
        prov[col] = Provenance(
            feature_id=col,
            source=definition.source if definition else "derived",
            symbol=instrument.symbol,
            timeframe=tf.value,
            bar_ts=ts_iso,
            feature_version=FEATURE_VERSION,
        )

    return FeatureSet(
        symbol=instrument.symbol,
        timeframe=tf.value,
        bar_ts=bar_ts,
        values=values,
        provenance=prov,
        params=p.to_dict(),
    )


def unknown_features(fs: FeatureSet) -> list[str]:
    """Features that came out NaN or ``unknown``.

    The caller must treat a non-empty result as a gate, not as a set of zeros. A NaN that
    becomes a zero becomes a position size, and nobody ever finds out why.
    """
    bad: list[str] = []
    for k, v in fs.values.items():
        if isinstance(v, str):
            if v == "unknown":
                bad.append(k)
        elif float(v) != float(v):
            bad.append(k)
    return sorted(bad)


# ---------------------------------------------------------------------------
# CLI. Phase 1 acceptance test 1.
#
#   python -m tm.features.features --symbol MES --asof 2024-06-03T14:00:00Z
#   python -m tm.features.features --symbol MES --synthetic --asof last
#
# Emits the feature JSON a seat would read. Hand-check three values against a broker chart:
# any divergence is a data-layer bug, not a rounding quirk.
# ---------------------------------------------------------------------------


def _main(argv: list[str] | None = None) -> int:
    import argparse

    from tm.data.store import read_bars
    from tm.instruments import get as get_instrument

    ap = argparse.ArgumentParser(
        prog="python -m tm.features.features",
        description="Compute the feature set for one instrument at one instant.",
    )
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--timeframe", default="1h", choices=[t.value for t in Timeframe])
    ap.add_argument("--asof", default="last", help="ISO8601 UTC instant, or 'last'")
    ap.add_argument(
        "--synthetic",
        action="store_true",
        help="generate deterministic synthetic bars instead of reading the store "
        "(for pipeline checks before IBKR data exists; output is clearly marked)",
    )
    ap.add_argument("--bars", type=int, default=3000, help="synthetic bar count")
    ap.add_argument("--seed", type=int, default=20261011)
    ap.add_argument("--show-unknown", action="store_true", help="list NaN/unknown features")
    a = ap.parse_args(argv)

    try:
        inst = get_instrument(a.symbol)
    except KeyError as e:
        # A clean message, not a traceback: outside the approved universe is a hard gate, and
        # the operator should read the reason rather than a stack.
        print(f"error: {e.args[0]}", file=sys.stderr)
        return 2
    tf = Timeframe(a.timeframe)

    if a.synthetic:
        from tm.data.synthetic import Regime, SyntheticSpec, generate

        bars = generate(
            SyntheticSpec(
                symbol=a.symbol,
                timeframe=tf,
                regime=Regime.REGIME_SWITCHING,
                seed=a.seed,
                n_bars=a.bars,
                start=pd.Timestamp("2024-01-03 00:00:00Z"),
                start_price=inst.indicative_price_usd,
                annual_vol=0.18,
            ),
            inst,
        )
    else:
        bars = read_bars(a.symbol, tf)

    frame = compute_frame(bars, inst, tf)

    if a.asof == "last":
        idx = -1
    else:
        want = pd.Timestamp(a.asof)
        if want.tzinfo is None:
            want = want.tz_localize("UTC")
        eligible = frame.index[frame["ts"] <= want]
        if len(eligible) == 0:
            print(
                f"error: no bar at or before {want}; series starts {frame['ts'].iloc[0]}",
                file=sys.stderr,
            )
            return 2
        # The LAST bar at or before the instant: using a later bar would be lookahead.
        idx = int(eligible[-1])

    fs = at_bar(frame, inst, tf, idx)

    if a.synthetic:
        print("# WARNING: SYNTHETIC DATA. Not market data. For pipeline checks only.", file=sys.stderr)
    print(fs.to_json())

    unknown = unknown_features(fs)
    if unknown:
        print(
            f"# {len(unknown)} feature(s) unknown/NaN at this bar -- these must GATE the "
            f"decision, not become zeros",
            file=sys.stderr,
        )
        if a.show_unknown:
            for u in unknown:
                print(f"#   {u}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
