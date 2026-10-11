"""Sessions, rolls and blackout windows.

The honest answer to the 24/7 requirement lives here. Four session models, and only one of them
is actually 24/7:

* ``TRUE_24_7``   crypto spot; Coinbase nano futures minus a one-hour Friday maintenance window
* ``NEAR_24_5``   CME Globex: Sun 18:00 ET to Fri 17:00 ET with a 60-minute daily halt
* ``FX_24_5``     Sun 17:00 ET to Fri 16:00 ET
* ``RTH_ONLY``    regular trading hours

Everything is computed in UTC and converted to US/Eastern only for the session boundary test,
because the exchange defines its day in Eastern and DST shifts those boundaries by an hour twice
a year. Hard-coding UTC offsets is a bug that surfaces on exactly two days a year, which is the
worst possible failure cadence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from tm.instruments import Instrument, Session

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")


# ---------------------------------------------------------------------------
# Holiday calendar.
#
# Deliberately explicit and dated rather than computed. A wrong holiday is a silent
# "traded a closed market" bug in a backtest; an explicit list that runs out is a loud
# KeyError at the edge of its range, which is the failure mode to prefer.
# ---------------------------------------------------------------------------

#: Full-closure US holidays. Globex is shut or effectively shut.
US_FULL_CLOSURES: frozenset[date] = frozenset(
    {
        date(2024, 1, 1), date(2024, 3, 29), date(2024, 12, 25),
        date(2025, 1, 1), date(2025, 4, 18), date(2025, 12, 25),
        date(2026, 1, 1), date(2026, 4, 3), date(2026, 12, 25),
        date(2027, 1, 1), date(2027, 3, 26), date(2027, 12, 25),
    }
)

#: Early-close / thin sessions. Tradeable but the thin-session gate fires.
US_THIN_SESSIONS: frozenset[date] = frozenset(
    {
        date(2024, 1, 15), date(2024, 2, 19), date(2024, 5, 27), date(2024, 6, 19),
        date(2024, 7, 4), date(2024, 7, 5), date(2024, 9, 2), date(2024, 11, 28),
        date(2024, 11, 29), date(2024, 12, 24), date(2024, 12, 26), date(2024, 12, 31),
        date(2025, 1, 20), date(2025, 2, 17), date(2025, 5, 26), date(2025, 6, 19),
        date(2025, 7, 3), date(2025, 7, 4), date(2025, 9, 1), date(2025, 11, 27),
        date(2025, 11, 28), date(2025, 12, 24), date(2025, 12, 26), date(2025, 12, 31),
        date(2026, 1, 19), date(2026, 2, 16), date(2026, 5, 25), date(2026, 6, 19),
        date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 11, 27),
        date(2026, 12, 24), date(2026, 12, 31),
        date(2027, 1, 18), date(2027, 2, 15), date(2027, 5, 31), date(2027, 6, 18),
        date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 11, 26),
        date(2027, 12, 24), date(2027, 12, 31),
    }
)

CALENDAR_VALID_FROM = date(2024, 1, 1)
CALENDAR_VALID_TO = date(2027, 12, 31)


class CalendarRangeError(ValueError):
    """A date outside the explicitly maintained calendar range.

    Raised rather than guessed. Extending the calendar is a two-minute edit; a silently wrong
    holiday assumption can corrupt a year of backtest results.
    """


def _check_range(d: date) -> None:
    if not CALENDAR_VALID_FROM <= d <= CALENDAR_VALID_TO:
        raise CalendarRangeError(
            f"{d} is outside the maintained holiday calendar "
            f"({CALENDAR_VALID_FROM}..{CALENDAR_VALID_TO}). Extend "
            f"tm/data/calendars.py rather than assuming the market was open."
        )


@dataclass(frozen=True, slots=True)
class SessionState:
    """Whether an instrument is tradeable at an instant, and why not if not."""

    is_open: bool
    is_liquid: bool
    is_thin: bool
    reason: str
    minutes_to_close: float | None
    label: str  # open_liquid | open_thin | closed_weekend | closed_holiday | closed_halt | maintenance

    def __bool__(self) -> bool:
        return self.is_open


def _et(ts: pd.Timestamp | datetime) -> datetime:
    """Convert to Eastern. Rejects naive timestamps rather than assuming a zone."""
    if isinstance(ts, pd.Timestamp):
        ts = ts.to_pydatetime()
    if ts.tzinfo is None:
        raise ValueError(
            "Naive timestamp passed to a session calculation. Every instant in this system is "
            "tz-aware UTC; assuming a zone here is how a backtest trades a closed market."
        )
    return ts.astimezone(ET)


def session_state(instrument: Instrument, ts: pd.Timestamp | datetime) -> SessionState:
    """Session state for one instrument at one instant."""
    et = _et(ts)
    d = et.date()
    _check_range(d)

    if instrument.session is Session.TRUE_24_7:
        return _state_24_7(instrument, et)
    if instrument.session is Session.NEAR_24_5:
        return _state_globex(et, d)
    if instrument.session is Session.FX_24_5:
        return _state_fx(et, d)
    return _state_rth(et, d)


def _state_24_7(instrument: Instrument, et: datetime) -> SessionState:
    """24/7, with the one real exception: Coinbase nano maintenance Fri 17:00-18:00 ET."""
    is_nano = instrument.exchange == "CFE"
    if is_nano and et.weekday() == 4 and time(17, 0) <= et.time() < time(18, 0):
        return SessionState(
            is_open=False, is_liquid=False, is_thin=False,
            reason="Coinbase Derivatives nano scheduled maintenance (Fri 17:00-18:00 ET)",
            minutes_to_close=None, label="maintenance",
        )
    # Weekend crypto is genuinely thinner. Reduce size, do not forbid (crypto.yml).
    thin = et.weekday() >= 5
    return SessionState(
        is_open=True, is_liquid=not thin, is_thin=thin,
        reason="weekend thin liquidity" if thin else "",
        minutes_to_close=None,
        label="open_thin" if thin else "open_liquid",
    )


def _state_globex(et: datetime, d: date) -> SessionState:
    """CME Globex: Sun 18:00 ET -> Fri 17:00 ET, with a daily 17:00-18:00 ET halt."""
    wd, t = et.weekday(), et.time()  # Mon=0 .. Sun=6

    if d in US_FULL_CLOSURES:
        return SessionState(False, False, False, f"exchange holiday {d}", None, "closed_holiday")

    if wd == 5:  # Saturday
        return SessionState(False, False, False, "weekend (Saturday)", None, "closed_weekend")
    if wd == 6 and t < time(18, 0):  # Sunday before the reopen
        return SessionState(False, False, False, "weekend (pre Sun 18:00 ET open)", None, "closed_weekend")
    if wd == 4 and t >= time(17, 0):  # Friday after the close
        return SessionState(False, False, False, "weekend (post Fri 17:00 ET close)", None, "closed_weekend")
    if time(17, 0) <= t < time(18, 0):  # daily maintenance halt
        return SessionState(False, False, False, "daily 17:00-18:00 ET halt", None, "closed_halt")

    thin = d in US_THIN_SESSIONS
    # Liquid hours proxy: the US cash-equity overlap, where spreads and depth are best.
    liquid = (not thin) and time(9, 30) <= t < time(16, 0) and wd <= 4
    close_et = et.replace(hour=17, minute=0, second=0, microsecond=0)
    if t >= time(17, 0):
        close_et += timedelta(days=1)
    mins = (close_et - et).total_seconds() / 60.0

    if thin:
        label = "open_thin"
    elif liquid:
        label = "open_liquid"
    else:
        # Open, but outside the US cash overlap: wider spreads, thinner depth. Distinct from
        # both "liquid" and "thin holiday" because the sleeves treat it differently — market
        # orders are gated here while limit orders are not.
        label = "open_overnight"

    return SessionState(
        is_open=True, is_liquid=liquid, is_thin=thin,
        reason="holiday thin session" if thin else ("overnight session" if not liquid else ""),
        minutes_to_close=mins,
        label=label,
    )


def _state_fx(et: datetime, d: date) -> SessionState:
    """FX futures: Sun 17:00 ET -> Fri 16:00 ET."""
    wd, t = et.weekday(), et.time()

    if d in US_FULL_CLOSURES:
        return SessionState(False, False, False, f"holiday {d}", None, "closed_holiday")
    if wd == 5:
        return SessionState(False, False, False, "weekend (Saturday)", None, "closed_weekend")
    if wd == 6 and t < time(17, 0):
        return SessionState(False, False, False, "weekend (pre Sun 17:00 ET open)", None, "closed_weekend")
    if wd == 4 and t >= time(16, 0):
        return SessionState(False, False, False, "weekend (post Fri 16:00 ET close)", None, "closed_weekend")

    # The FX rollover window: spreads widen sharply and stops get run. Gated in fx.yml.
    in_rollover = time(16, 45) <= t < time(18, 15)
    thin = d in US_THIN_SESSIONS or in_rollover
    liquid = not thin
    close_et = et.replace(hour=16, minute=0, second=0, microsecond=0)
    if t >= time(16, 0):
        close_et += timedelta(days=1)
    mins = (close_et - et).total_seconds() / 60.0

    return SessionState(
        is_open=True, is_liquid=liquid, is_thin=thin,
        reason="FX rollover thin liquidity" if in_rollover else ("holiday thin session" if thin else ""),
        minutes_to_close=mins,
        label="open_thin" if thin else "open_liquid",
    )


def _state_rth(et: datetime, d: date) -> SessionState:
    wd, t = et.weekday(), et.time()
    if d in US_FULL_CLOSURES:
        return SessionState(False, False, False, f"holiday {d}", None, "closed_holiday")
    if wd >= 5:
        return SessionState(False, False, False, "weekend", None, "closed_weekend")
    if not (time(9, 30) <= t < time(16, 0)):
        return SessionState(False, False, False, "outside regular trading hours", None, "closed_halt")
    thin = d in US_THIN_SESSIONS
    close_et = et.replace(hour=16, minute=0, second=0, microsecond=0)
    return SessionState(
        is_open=True, is_liquid=not thin, is_thin=thin,
        reason="holiday thin session" if thin else "",
        minutes_to_close=(close_et - et).total_seconds() / 60.0,
        label="open_thin" if thin else "open_liquid",
    )


# ---------------------------------------------------------------------------
# Contract rolls.
# ---------------------------------------------------------------------------

#: Futures month codes.
MONTH_CODES: dict[str, int] = {
    "F": 1, "G": 2, "H": 3, "J": 4, "K": 5, "M": 6,
    "N": 7, "Q": 8, "U": 9, "V": 10, "X": 11, "Z": 12,
}

#: Roll rules keyed by the registry's ``contract_month_rule``.
ROLL_MONTHS: dict[str, tuple[int, ...]] = {
    "quarterly_HMUZ": (3, 6, 9, 12),
    "monthly_GJMQVZ": (2, 4, 6, 8, 10, 12),
    "monthly_HKNUZ": (3, 5, 7, 9, 12),
    "monthly": tuple(range(1, 13)),
    "none": (),
}


def roll_months(instrument: Instrument) -> tuple[int, ...]:
    rule = instrument.contract_month_rule
    if rule not in ROLL_MONTHS:
        raise KeyError(
            f"{instrument.symbol}: unknown contract_month_rule {rule!r}; "
            f"known rules are {sorted(ROLL_MONTHS)}"
        )
    return ROLL_MONTHS[rule]


def in_roll_window(instrument: Instrument, ts: pd.Timestamp | datetime, *, days: int = 3) -> bool:
    """Whether an instant falls inside the pre-expiry roll window.

    Approximation, and flagged as one: expiry is modelled as the third Friday of a contract
    month, which is right for the equity-index and FX micros and wrong for several commodity
    contracts. Phase 4 replaces this with IBKR ``reqContractDetails`` expiry dates, which is why
    ``spec_verified`` gates trading in the first place.
    """
    months = roll_months(instrument)
    if not months:
        return False
    et = _et(ts)
    for offset in (0, 1):
        y, m = et.year, et.month + offset
        if m > 12:
            y, m = y + 1, m - 12
        if m not in months:
            continue
        expiry = _third_friday(y, m)
        window_start = expiry - timedelta(days=days)
        if window_start <= et.date() <= expiry:
            return True
    return False


def _third_friday(year: int, month: int) -> date:
    d = date(year, month, 1)
    fridays = 0
    while True:
        if d.weekday() == 4:
            fridays += 1
            if fridays == 3:
                return d
        d += timedelta(days=1)


def is_thin_session(ts: pd.Timestamp | datetime) -> bool:
    d = _et(ts).date()
    _check_range(d)
    return d in US_THIN_SESSIONS


def is_closure(ts: pd.Timestamp | datetime) -> bool:
    d = _et(ts).date()
    _check_range(d)
    return d in US_FULL_CLOSURES


def expected_bars_per_day(instrument: Instrument, minutes: int) -> float:
    """Rough bar count per calendar day, for gap-detection thresholds."""
    if instrument.session is Session.TRUE_24_7:
        open_minutes = 24 * 60
    elif instrument.session is Session.NEAR_24_5:
        open_minutes = 23 * 60
    elif instrument.session is Session.FX_24_5:
        open_minutes = 23 * 60
    else:
        open_minutes = 6.5 * 60
    return open_minutes / minutes
