"""Bar feeds. One interface, three sources.

The engine does not know where bars come from, which is the point: the same loop runs on
synthetic bars today and on IBKR market data the moment Gateway is reachable, with no change to
the decision path. If the loop had the data source baked in, the thing you tested would not be
the thing that trades.

Three implementations:

* :class:`SyntheticFeed` -- deterministic generated bars, advanced by a controllable clock. Needs
  nothing installed and runs now.
* :class:`ReplayFeed` -- stored parquet bars replayed in order. The honest backtest feed.
* :class:`IBKRFeed` -- real market data. Declared here so the interface is fixed, and it raises
  a clear instruction rather than a mysterious import error until ``ib_async`` and a running
  Gateway exist.

**A feed may only ever return CLOSED bars.** Every implementation enforces that. Handing the
engine a partially-formed current bar is the single easiest way to build a system that looks
profitable in simulation and is not, because the live engine will never see that bar's final
high, low and close before deciding.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pandas as pd

from tm.data.store import Timeframe, available, read_bars, resample
from tm.instruments import Instrument


@dataclass(frozen=True, slots=True)
class Bar:
    """One closed bar."""

    ts: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def is_closed(self) -> bool:
        return True


class Feed(ABC):
    """A source of closed bars for one instrument at one timeframe."""

    #: Human-readable provenance. Goes into the run log so a result can always be traced to
    #: the data that produced it.
    source: str = ""
    #: True when the bars are generated rather than observed. The engine refuses to mark a run
    #: as anything but a simulation while this is set.
    synthetic: bool = True

    @abstractmethod
    def frame(self, timeframe: Timeframe) -> pd.DataFrame:
        """All bars available up to the feed's current position, at this timeframe."""

    @abstractmethod
    def advance(self) -> bool:
        """Move forward one setup bar. False when the feed is exhausted."""

    @abstractmethod
    def now(self) -> datetime:
        """The feed's current instant: the close of the most recent closed bar."""

    @abstractmethod
    def last(self) -> Bar | None:
        """The most recent closed bar at the setup timeframe."""

    @property
    @abstractmethod
    def exhausted(self) -> bool: ...

    @property
    @abstractmethod
    def position(self) -> tuple[int, int]:
        """``(current index, total)`` for progress reporting."""


@dataclass
class SyntheticFeed(Feed):
    """Deterministic generated bars, revealed one at a time.

    Used for the self-contained simulator. The whole series is generated up front and then
    *revealed* bar by bar, which is what makes it a fair test: the engine cannot see past the
    cursor, so a lookahead bug shows up as a wrong answer rather than a good one.
    """

    instrument: Instrument
    setup_tf: Timeframe
    context_tf: Timeframe
    regime: str = "regime_switching"
    seed: int = 7
    n_bars: int = 6000
    start: pd.Timestamp = field(default_factory=lambda: pd.Timestamp("2024-01-02 00:00Z"))
    annual_vol: float = 0.16
    warmup: int = 0

    _bars: pd.DataFrame = field(init=False, repr=False)
    _i: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        from tm.data.synthetic import Regime, SyntheticSpec, generate

        self.source = (
            f"SYNTHETIC {self.regime} seed={self.seed} n={self.n_bars} "
            f"{self.setup_tf.value} from {self.start:%Y-%m-%d}"
        )
        self.synthetic = True
        self._bars = generate(
            SyntheticSpec(
                symbol=self.instrument.symbol, timeframe=self.setup_tf,
                regime=Regime(self.regime), seed=self.seed, n_bars=self.n_bars,
                start=self.start, start_price=self.instrument.indicative_price_usd,
                annual_vol=self.annual_vol,
            ),
            self.instrument,
        )
        if self.warmup <= 0:
            # Enough that the CONTEXT frame's features are computable, not merely the setup
            # frame's. A daily context frame needs ~24x the hourly bars an hourly setup does.
            ratio = max(1, self.context_tf.minutes // self.setup_tf.minutes)
            self.warmup = min(len(self._bars) - 2, max(320, 300 * ratio))
        self._i = self.warmup

    def frame(self, timeframe: Timeframe) -> pd.DataFrame:
        visible = self._bars.iloc[: self._i + 1]
        if timeframe == self.setup_tf:
            return visible
        out = resample(visible, timeframe)
        # Drop the final aggregated bar unless the window it covers has fully elapsed. A
        # resampled bar built from a partial window is a partial bar, and the context tier must
        # only ever read closed bars.
        if len(out):
            span = pd.Timedelta(minutes=timeframe.minutes)
            if pd.Timestamp(out["ts"].iloc[-1]) + span > pd.Timestamp(visible["ts"].iloc[-1]) + pd.Timedelta(minutes=self.setup_tf.minutes):
                out = out.iloc[:-1]
        return out.reset_index(drop=True)

    def advance(self) -> bool:
        if self._i >= len(self._bars) - 1:
            return False
        self._i += 1
        return True

    def now(self) -> datetime:
        ts = pd.Timestamp(self._bars["ts"].iloc[self._i])
        # The bar's CLOSE instant, not its open. A decision taken on a bar happens when that
        # bar closes.
        return (ts + pd.Timedelta(minutes=self.setup_tf.minutes)).to_pydatetime()

    def last(self) -> Bar | None:
        if self._i < 0:
            return None
        r = self._bars.iloc[self._i]
        return Bar(
            ts=pd.Timestamp(r["ts"]), open=float(r["open"]), high=float(r["high"]),
            low=float(r["low"]), close=float(r["close"]), volume=float(r["volume"]),
        )

    @property
    def exhausted(self) -> bool:
        return self._i >= len(self._bars) - 1

    @property
    def position(self) -> tuple[int, int]:
        return self._i, len(self._bars) - 1


@dataclass
class ReplayFeed(Feed):
    """Stored parquet bars, replayed in order."""

    instrument: Instrument
    setup_tf: Timeframe
    context_tf: Timeframe
    start: pd.Timestamp | None = None
    end: pd.Timestamp | None = None
    warmup: int = 0

    _bars: pd.DataFrame = field(init=False, repr=False)
    _i: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        have = available().get(self.instrument.symbol, [])
        if self.setup_tf.value not in have:
            raise FileNotFoundError(
                f"no stored {self.setup_tf.value} bars for {self.instrument.symbol}. "
                f"Available: {have or 'none'}. Ingest data first, or use the synthetic feed."
            )
        self._bars = read_bars(
            self.instrument.symbol, self.setup_tf, start=self.start, end=self.end
        )
        self.source = (
            f"REPLAY data/bars/{self.instrument.symbol}/{self.setup_tf.value}.parquet "
            f"({len(self._bars)} bars)"
        )
        self.synthetic = False
        if self.warmup <= 0:
            ratio = max(1, self.context_tf.minutes // self.setup_tf.minutes)
            self.warmup = min(len(self._bars) - 2, max(320, 300 * ratio))
        self._i = self.warmup

    frame = SyntheticFeed.frame
    advance = SyntheticFeed.advance
    now = SyntheticFeed.now
    last = SyntheticFeed.last
    exhausted = SyntheticFeed.exhausted
    position = SyntheticFeed.position


class IBKRFeed(Feed):
    """Real IBKR market data. Interface fixed; implementation lands with the connection.

    Deliberately raises with instructions rather than failing on an import deep in the engine.
    The four things it needs are each something only the operator can provide, so saying so
    plainly is more useful than a traceback.
    """

    def __init__(self, instrument: Instrument, setup_tf: Timeframe, context_tf: Timeframe) -> None:
        from tm.exec import connection as CX

        st = CX.status()
        missing: list[str] = []
        if not st.ib_async_installed:
            missing.append("ib_async is not installed  ->  pip install ib_async")
        if not st.socket_open:
            missing.append(
                f"nothing listening on {st.config.host}:{st.config.port}  ->  start TWS or "
                f"IB Gateway and enable Settings > API > Enable ActiveX and Socket Clients"
            )
        if not instrument.spec_verified:
            missing.append(
                f"{instrument.symbol} specs are unverified  ->  run tools/verify_specs.py once "
                f"connected"
            )
        raise NotImplementedError(
            "The IBKR feed is not usable yet:\n  "
            + "\n  ".join(missing or ["(no blocker detected; the adapter itself is unwritten)"])
            + "\n\nUntil then use --source synthetic, which exercises the identical decision "
            "path on generated bars."
        )

    def frame(self, timeframe: Timeframe) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def advance(self) -> bool:  # pragma: no cover
        raise NotImplementedError

    def now(self) -> datetime:  # pragma: no cover
        raise NotImplementedError

    def last(self) -> Bar | None:  # pragma: no cover
        raise NotImplementedError

    @property
    def exhausted(self) -> bool:  # pragma: no cover
        raise NotImplementedError

    @property
    def position(self) -> tuple[int, int]:  # pragma: no cover
        raise NotImplementedError


def make_feed(
    source: str,
    instrument: Instrument,
    setup_tf: Timeframe,
    context_tf: Timeframe,
    **kw,
) -> Feed:
    """Build a feed by name: ``synthetic``, ``replay`` or ``ibkr``."""
    if source == "synthetic":
        return SyntheticFeed(instrument, setup_tf, context_tf, **kw)
    if source == "replay":
        return ReplayFeed(
            instrument, setup_tf, context_tf,
            **{k: v for k, v in kw.items() if k in ("start", "end", "warmup")},
        )
    if source == "ibkr":
        return IBKRFeed(instrument, setup_tf, context_tf)
    raise ValueError(f"unknown feed source {source!r}; expected synthetic, replay or ibkr")


# ---------------------------------------------------------------------------
# Clock. Separated from the feed so pacing never affects the decisions.
# ---------------------------------------------------------------------------


@dataclass
class Clock:
    """Controls how fast the engine walks the feed.

    Pacing is deliberately isolated from the decision path: a run at 500x must produce the same
    decisions as a run at 1x on the same bars, and keeping the speed knob out here is what makes
    that true. The golden-replay test would catch it if it were not.

    ``speed`` is a multiplier on bar duration. 1.0 means one real hour per hourly bar; 3600
    means one real second per hourly bar; 0 means as fast as the CPU allows.
    """

    bar_minutes: int
    speed: float = 0.0
    _sleep = staticmethod(lambda s: __import__("time").sleep(s))

    def interval_sec(self) -> float:
        if self.speed <= 0:
            return 0.0
        return (self.bar_minutes * 60.0) / self.speed

    def wait(self) -> None:
        iv = self.interval_sec()
        if iv > 0:
            self._sleep(iv)

    def describe(self) -> str:
        if self.speed <= 0:
            return "as fast as possible"
        iv = self.interval_sec()
        if iv >= 60:
            return f"{self.speed:g}x real time ({iv / 60:.1f} min per {self.bar_minutes}m bar)"
        return f"{self.speed:g}x real time ({iv:.2f}s per {self.bar_minutes}m bar)"


def wallclock_now() -> datetime:
    return datetime.now(UTC)


def next_bar_close(tf: Timeframe, now: datetime | None = None) -> datetime:
    """When the current bar at this timeframe closes. For real-time pacing."""
    n = now or wallclock_now()
    minutes = tf.minutes
    if minutes >= 1440:
        return (n.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    floor = n.replace(second=0, microsecond=0)
    floor -= timedelta(minutes=floor.minute % minutes)
    return floor + timedelta(minutes=minutes)
