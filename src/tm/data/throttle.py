"""IBKR pacing throttle.

Pitfall P-034: an unthrottled data layer earns a pacing violation and gets the connection
throttled or cut mid-session. The published limits (doctrine section 4) are:

* ~50 requests/second overall (market data lines / 2; 100 lines by default)
* at most 50 *simultaneous* open historical data requests
* an **identical** historical request repeated within 15 seconds is a violation
* ~60 historical requests per 10 minutes

All four are enforced here rather than in the ingest loop, so there is exactly one place where
the rules live and exactly one place to fix when IBKR changes them.

Clock injection: every time-dependent call takes an optional ``now`` and the class accepts a
``clock``. Tests must not sleep, and the determinism requirement means nothing in the data path
may read the wall clock implicitly.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


class PacingViolation(RuntimeError):
    """Raised when a request would breach a hard IBKR limit that waiting cannot fix."""


@dataclass(slots=True)
class PacingLimits:
    """Conservative defaults. Deliberately below the published ceilings.

    Running at the limit means any clock skew or retry burst crosses it. The cost of being 20%
    slow is minutes; the cost of a pacing ban is a lost session.
    """

    requests_per_second: float = 40.0  # published ~50
    max_concurrent_historical: int = 40  # published 50
    identical_request_cooldown_sec: float = 16.0  # published 15, +1 margin
    historical_per_window: int = 55  # published ~60
    historical_window_sec: float = 600.0


@dataclass(slots=True)
class Throttle:
    """Token-bucket plus sliding-window limiter for IBKR API requests.

    Thread-safe. ``acquire`` blocks until the request is permitted; ``try_acquire`` returns the
    wait required instead of sleeping, which is what the async ingest path uses.
    """

    limits: PacingLimits = field(default_factory=PacingLimits)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _tokens: float = field(default=0.0, init=False)
    _last_refill: float = field(default=0.0, init=False)
    _historical_times: deque[float] = field(default_factory=deque, init=False)
    _identical_last_seen: dict[str, float] = field(default_factory=dict, init=False)
    _open_historical: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self._tokens = self.limits.requests_per_second
        self._last_refill = self.clock()

    # -- token bucket ----------------------------------------------------

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        self._tokens = min(
            self.limits.requests_per_second,
            self._tokens + elapsed * self.limits.requests_per_second,
        )
        self._last_refill = now

    # -- public API ------------------------------------------------------

    def wait_time(self, *, historical: bool = False, request_key: str | None = None) -> float:
        """Seconds to wait before this request is permitted. 0.0 means go now.

        Does not mutate state, so it is safe to call speculatively.
        """
        with self._lock:
            return self._wait_time_locked(historical=historical, request_key=request_key)

    def _wait_time_locked(self, *, historical: bool, request_key: str | None) -> float:
        now = self.clock()
        self._refill(now)
        waits = [0.0]

        if self._tokens < 1.0:
            deficit = 1.0 - self._tokens
            waits.append(deficit / self.limits.requests_per_second)

        if historical:
            self._evict_old(now)
            if len(self._historical_times) >= self.limits.historical_per_window:
                oldest = self._historical_times[0]
                waits.append(max(0.0, oldest + self.limits.historical_window_sec - now))

            if self._open_historical >= self.limits.max_concurrent_historical:
                # Concurrency is released by the caller, not by waiting. Surfacing this as a
                # violation rather than an unbounded sleep makes the bug (a leaked request)
                # visible instead of turning it into a mysterious hang.
                raise PacingViolation(
                    f"{self._open_historical} historical requests already open "
                    f"(limit {self.limits.max_concurrent_historical}). "
                    f"A leaked request is the usual cause: every acquire_historical() must be "
                    f"paired with release_historical()."
                )

            if request_key is not None:
                last = self._identical_last_seen.get(request_key)
                if last is not None:
                    cooldown = self.limits.identical_request_cooldown_sec
                    waits.append(max(0.0, last + cooldown - now))

        return max(waits)

    def acquire(self, *, historical: bool = False, request_key: str | None = None) -> float:
        """Block until permitted, then record the request. Returns seconds actually waited."""
        total = 0.0
        while True:
            with self._lock:
                wait = self._wait_time_locked(historical=historical, request_key=request_key)
                if wait <= 0.0:
                    self._record_locked(historical=historical, request_key=request_key)
                    return total
            self.sleep(wait)
            total += wait

    def _record_locked(self, *, historical: bool, request_key: str | None) -> None:
        now = self.clock()
        self._refill(now)
        self._tokens -= 1.0
        if historical:
            self._historical_times.append(now)
            self._open_historical += 1
            if request_key is not None:
                self._identical_last_seen[request_key] = now

    def release_historical(self) -> None:
        """Mark one historical request complete. Must be called for every acquired one."""
        with self._lock:
            self._open_historical = max(0, self._open_historical - 1)

    def _evict_old(self, now: float) -> None:
        cutoff = now - self.limits.historical_window_sec
        while self._historical_times and self._historical_times[0] < cutoff:
            self._historical_times.popleft()

    # -- introspection, for the dashboard and for tests ------------------

    @property
    def open_historical(self) -> int:
        with self._lock:
            return self._open_historical

    def historical_in_window(self) -> int:
        with self._lock:
            self._evict_old(self.clock())
            return len(self._historical_times)

    def stats(self) -> dict[str, float | int]:
        with self._lock:
            now = self.clock()
            self._refill(now)
            self._evict_old(now)
            return {
                "tokens": round(self._tokens, 3),
                "open_historical": self._open_historical,
                "historical_in_window": len(self._historical_times),
                "distinct_keys_tracked": len(self._identical_last_seen),
            }


class HistoricalRequest:
    """Context manager pairing acquire/release so a leak is structurally impossible."""

    __slots__ = ("_key", "_throttle", "waited")

    def __init__(self, throttle: Throttle, request_key: str) -> None:
        self._throttle = throttle
        self._key = request_key
        self.waited = 0.0

    def __enter__(self) -> HistoricalRequest:
        self.waited = self._throttle.acquire(historical=True, request_key=self._key)
        return self

    def __exit__(self, *exc: object) -> None:
        self._throttle.release_historical()


def request_key(symbol: str, bar_size: str, duration: str, end: str, what: str = "TRADES") -> str:
    """Canonical key for the identical-request cooldown.

    Must match IBKR's own notion of "identical", which is the full request tuple — not just the
    symbol. Keying too coarsely throttles unnecessarily; too finely earns the violation.
    """
    return f"{symbol}|{bar_size}|{duration}|{end}|{what}"
