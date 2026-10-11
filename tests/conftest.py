"""Shared fixtures.

The critical one is ``isolated_ledger``, applied automatically to every test. Without it a test
run appends rows to the real ``decisions.csv`` and ``trials.csv``. That is not merely untidy: test
rows inflate the trial count, which raises the Deflated Sharpe bar for every future real
evaluation, silently and permanently. Pitfall P-040 territory.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tm.config import LEDGER_ROOT_ENV
from tm.data.store import Timeframe
from tm.data.synthetic import Regime, SyntheticSpec, generate
from tm.instruments import Instrument
from tm.instruments import get as get_instrument


@pytest.fixture(autouse=True)
def isolated_ledger(tmp_path, monkeypatch):
    """Redirect all mutable output to a temp directory for every test."""
    monkeypatch.setenv(LEDGER_ROOT_ENV, str(tmp_path / "ledger"))
    (tmp_path / "ledger").mkdir(parents=True, exist_ok=True)
    yield tmp_path / "ledger"


@pytest.fixture
def mes() -> Instrument:
    return get_instrument("MES")


@pytest.fixture
def btc_spot() -> Instrument:
    """Crypto spot: the instrument with no broker-held stop."""
    return get_instrument("BTC")


def make_bars(
    symbol: str = "MES",
    regime: Regime = Regime.NOISE,
    *,
    n: int = 3000,
    seed: int = 12345,
    start: str = "2024-01-03 00:00:00Z",
    price: float = 6700.0,
    vol: float = 0.18,
    drift: float = 0.0,
    snap_to_tick: bool = True,
) -> pd.DataFrame:
    """Deterministic bars for tests. Same args always produce identical bytes."""
    inst = get_instrument(symbol) if snap_to_tick else None
    return generate(
        SyntheticSpec(
            symbol=symbol,
            timeframe=Timeframe.H1,
            regime=regime,
            seed=seed,
            n_bars=n,
            start=pd.Timestamp(start),
            start_price=price,
            annual_vol=vol,
            annual_drift=drift,
        ),
        inst,
    )


@pytest.fixture
def bars_noise() -> pd.DataFrame:
    return make_bars(regime=Regime.NOISE)


@pytest.fixture
def bars_trending() -> pd.DataFrame:
    return make_bars(regime=Regime.TRENDING, drift=0.10)


@pytest.fixture
def bars_mean_reverting() -> pd.DataFrame:
    return make_bars(regime=Regime.MEAN_REVERTING)
