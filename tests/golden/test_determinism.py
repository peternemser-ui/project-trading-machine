"""Golden determinism replay. The backbone of trusting the backtest at all.

Pitfall P-035: if the backtest computes a feature one way and the live engine another, the
divergence is discovered by losing money. The defence is that there is exactly one
implementation, and that identical inputs produce **byte-identical** outputs.

The cross-process test is the one that matters. An in-process repeat can pass while hash
randomisation, dict ordering or a cached global still make the output environment-dependent;
only a fresh interpreter proves otherwise.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import textwrap

import pandas as pd
import pytest

from tm.data.store import Timeframe, normalise, resample
from tm.features.features import FeatureParams, at_bar, compute_frame
from tm.instruments import get as get_instrument

from ..conftest import make_bars

pytestmark = pytest.mark.golden


def _digest(obj) -> str:
    if isinstance(obj, pd.DataFrame):
        return hashlib.sha256(obj.to_parquet(index=False)).hexdigest()
    return hashlib.sha256(str(obj).encode()).hexdigest()


def test_synthetic_bars_are_byte_identical_in_process():
    a = make_bars(n=2000, seed=777)
    b = make_bars(n=2000, seed=777)
    assert _digest(a) == _digest(b)


def test_feature_frame_is_byte_identical_in_process(mes):
    bars = make_bars(n=2000, seed=777)
    f1 = compute_frame(bars, mes, Timeframe.H1)
    f2 = compute_frame(bars, mes, Timeframe.H1)
    assert _digest(f1) == _digest(f2)


def test_feature_json_is_byte_identical_in_process(mes):
    bars = make_bars(n=2000, seed=777)
    frame = compute_frame(bars, mes, Timeframe.H1)
    j1 = at_bar(frame, mes, Timeframe.H1, -1).to_json()
    j2 = at_bar(frame, mes, Timeframe.H1, -1).to_json()
    assert j1 == j2


# ---------------------------------------------------------------------------
# Cross-process: a fresh interpreter must reproduce the same bytes.
# ---------------------------------------------------------------------------

_REPLAY = textwrap.dedent(
    """
    import hashlib, sys
    import pandas as pd
    sys.path.insert(0, %(src)r)
    from tm.data.store import Timeframe
    from tm.data.synthetic import generate, SyntheticSpec, Regime
    from tm.features.features import compute_frame, at_bar
    from tm.instruments import get

    mes = get("MES")
    bars = generate(SyntheticSpec("MES", Timeframe.H1, Regime.NOISE, 777, 2000,
                                  pd.Timestamp("2024-01-03 00:00:00Z"), 6700.0,
                                  annual_vol=0.18, annual_drift=0.0), mes)
    frame = compute_frame(bars, mes, Timeframe.H1)
    fs = at_bar(frame, mes, Timeframe.H1, -1)
    print(hashlib.sha256(bars.to_parquet(index=False)).hexdigest())
    print(hashlib.sha256(frame.to_parquet(index=False)).hexdigest())
    print(hashlib.sha256(fs.to_json().encode()).hexdigest())
    """
)


def _run_replay(src: str, env_extra: dict[str, str] | None = None) -> list[str]:
    import os

    env = dict(os.environ)
    env.update(env_extra or {})
    out = subprocess.run(
        [sys.executable, "-c", _REPLAY % {"src": src}],
        capture_output=True, text=True, timeout=300, env=env, check=False,
    )
    if out.returncode != 0:
        raise AssertionError(f"replay subprocess failed:\n{out.stderr}")
    return out.stdout.strip().splitlines()


def test_cross_process_determinism(tmp_path):
    """Two fresh interpreters, different PYTHONHASHSEED, must agree byte for byte."""
    from tm.config import project_root

    src = str(project_root() / "src")
    a = _run_replay(src, {"PYTHONHASHSEED": "0"})
    b = _run_replay(src, {"PYTHONHASHSEED": "12345"})
    assert len(a) == 3 and len(b) == 3
    assert a == b, (
        "feature output differs across processes with different hash seeds. Something in the "
        "pipeline depends on dict ordering or a hash-dependent iteration order, which breaks "
        "the claim that the backtest reproduces live behaviour."
    )


# ---------------------------------------------------------------------------
# No-lookahead: features at bar i must not change when later bars are added.
# ---------------------------------------------------------------------------


def test_features_do_not_change_when_future_bars_are_appended(mes):
    """The decisive no-lookahead test.

    Compute features on the first 1,500 bars, then on all 2,500, and compare the overlapping
    region. Any difference means a feature is reading the future — which a rolling window with
    the wrong alignment, or a centred moving average, would do silently.
    """
    bars = make_bars(n=2500, seed=404)
    short = compute_frame(bars.iloc[:1500].reset_index(drop=True), mes, Timeframe.H1)
    full = compute_frame(bars, mes, Timeframe.H1)

    overlap = full.iloc[:1500].reset_index(drop=True)
    numeric = [c for c in short.columns if c != "ts" and short[c].dtype.kind == "f"]

    for col in numeric:
        s, f = short[col], overlap[col]
        both = s.notna() & f.notna()
        if not both.any():
            continue
        diff = (s[both] - f[both]).abs().max()
        assert diff < 1e-9, (
            f"feature {col!r} changed by {diff:.3g} when future bars were appended: "
            f"it is reading ahead."
        )

    state_cols = [c for c in short.columns if short[c].dtype == object]
    for col in state_cols:
        mismatches = (short[col] != overlap[col]).sum()
        assert mismatches == 0, f"state feature {col!r} changed in {mismatches} rows"


def test_resample_is_left_labelled_and_closed():
    """A right-labelled resample leaks one bar of the future into the backtest."""
    bars = make_bars(n=240, seed=55)
    h4 = resample(bars, Timeframe.H4)
    # Each 4h bar must be timestamped at the START of its window.
    first = h4.iloc[0]
    window = bars[(bars["ts"] >= first["ts"]) & (bars["ts"] < first["ts"] + pd.Timedelta("4h"))]
    assert first["open"] == pytest.approx(window["open"].iloc[0])
    assert first["close"] == pytest.approx(window["close"].iloc[-1])
    assert first["high"] == pytest.approx(window["high"].max())
    assert first["low"] == pytest.approx(window["low"].min())


# ---------------------------------------------------------------------------
# Parquet round-trip must not perturb values.
# ---------------------------------------------------------------------------


def test_parquet_round_trip_is_lossless(tmp_path, mes):
    bars = make_bars(n=1200, seed=909)
    p = tmp_path / "rt.parquet"
    bars.to_parquet(p, index=False, compression="zstd")
    back = normalise(pd.read_parquet(p), symbol="MES", timeframe=Timeframe.H1)
    assert _digest(bars) == _digest(back)

    f1 = compute_frame(bars, mes, Timeframe.H1)
    f2 = compute_frame(back, mes, Timeframe.H1)
    assert _digest(f1) == _digest(f2)


# ---------------------------------------------------------------------------
# Changing a feature parameter MUST change the output (so trials are real).
# ---------------------------------------------------------------------------


def test_parameter_change_changes_output(mes):
    """If a parameter change were a no-op, the trial counter would be logging nothing."""
    bars = make_bars(n=2000, seed=777)
    base = compute_frame(bars, mes, Timeframe.H1, FeatureParams())
    tweaked = compute_frame(bars, mes, Timeframe.H1, FeatureParams(ema_fast=25))
    assert _digest(base) != _digest(tweaked)
    assert not base["ema_fast"].equals(tweaked["ema_fast"])
