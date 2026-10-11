"""The read-once holdout. Pitfall P-014.

The holdout's entire value is in never having been seen. Looking at it "just to check" converts
it into training data, and the conversion is irreversible and invisible — the data looks the same
afterwards.

So the discipline is mechanical rather than remembered:

* The holdout lives in ``data/holdout/``, a separate tree, so a careless glob over ``data/bars/``
  cannot reach it.
* Every read is appended to ``data/holdout/HOLDOUT_READS.md`` with the playbook, timestamp, code
  version and stated reason.
* A **second** read for the same playbook is refused. Overriding requires an explicit
  ``acknowledge_void=True``, which records the playbook as voided and returns it to ``research``.

The log is a markdown file rather than a CSV because it is meant to be read by a human during the
weekly review, and because its whole purpose is to make a second look embarrassing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from tm.config import ledger_root, project_root
from tm.data.store import Timeframe, read_bars
from tm.ledger import store

LOG_NAME = "HOLDOUT_READS.md"

_HEADER = """# Holdout Read Log

**Append-only.** Every read of `data/holdout/` is recorded here.

The holdout is the most recent 18 months, physically separated and read **once per playbook**, at
promotion. A second read voids it: the playbook returns to `research` and its promotion evidence
is discarded.

If this file is empty, that is the healthy state.

| # | timestamp (UTC) | playbook | symbol | timeframe | reason | code version | status |
|---|---|---|---|---|---|---|---|
"""


def log_path() -> Path:
    return ledger_root() / "data" / "holdout" / LOG_NAME


class HoldoutVoided(RuntimeError):
    """A second read was attempted on a holdout already consumed for this playbook."""


@dataclass(frozen=True, slots=True)
class HoldoutRead:
    playbook: str
    symbol: str
    timeframe: str
    ts_utc: str
    reason: str
    code_version: str
    status: str  # first_read | VOID


def _ensure_log() -> Path:
    p = log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(_HEADER, encoding="utf-8")
    return p


def reads() -> list[HoldoutRead]:
    """Parse the read log."""
    p = log_path()
    if not p.exists():
        return []
    out: list[HoldoutRead] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| ") or line.startswith("|---") or "timestamp (UTC)" in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 8 or not re.fullmatch(r"\d+", cells[0]):
            continue
        out.append(
            HoldoutRead(
                ts_utc=cells[1],
                playbook=cells[2],
                symbol=cells[3],
                timeframe=cells[4],
                reason=cells[5],
                code_version=cells[6],
                status=cells[7],
            )
        )
    return out


def times_read(playbook: str) -> int:
    return sum(1 for r in reads() if r.playbook == playbook)


def is_voided(playbook: str) -> bool:
    return any(r.playbook == playbook and r.status == "VOID" for r in reads())


def _append(entry: HoldoutRead) -> None:
    p = _ensure_log()
    n = len(reads()) + 1
    row = (
        f"| {n} | {entry.ts_utc} | {entry.playbook} | {entry.symbol} | {entry.timeframe} "
        f"| {entry.reason} | {entry.code_version} | {entry.status} |\n"
    )
    with p.open("a", encoding="utf-8") as fh:
        fh.write(row)


def read_holdout(
    playbook: str,
    symbol: str,
    timeframe: Timeframe | str,
    *,
    reason: str,
    acknowledge_void: bool = False,
    now: datetime | None = None,
) -> pd.DataFrame:
    """Read holdout bars, enforcing read-once per playbook.

    ``reason`` is required and recorded. A read with a vague reason is still a read; the field
    exists so that the weekly review can see whether the holdout was spent on a promotion
    decision or on curiosity.
    """
    if not reason or len(reason.strip()) < 10:
        raise ValueError(
            "a holdout read requires a specific stated reason (>= 10 characters). "
            "This read is permanent and costs the playbook its holdout."
        )

    prior = times_read(playbook)
    ts = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    if prior > 0 and not acknowledge_void:
        raise HoldoutVoided(
            f"playbook {playbook!r} has already read the holdout {prior} time(s) "
            f"(see {log_path()}). The holdout's value was in never having been seen, and it "
            f"has been seen. Re-reading requires acknowledge_void=True, which records the "
            f"playbook as VOID and returns it to `research` — it does not restore the evidence."
        )

    status = "VOID" if prior > 0 else "first_read"
    _append(
        HoldoutRead(
            playbook=playbook,
            symbol=symbol,
            timeframe=str(Timeframe(timeframe).value),
            ts_utc=ts,
            reason=reason.strip().replace("|", "/"),
            code_version=store.code_version(),
            status=status,
        )
    )
    return read_bars(symbol, timeframe, holdout=True)


def split_holdout(
    bars: pd.DataFrame, *, holdout_months: int = 18
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split a bar series into (development, holdout) at the cut date.

    Called **once**, at ingest, before any research happens. The holdout half is written to
    ``data/holdout/`` and the development half to ``data/bars/``, so the separation is physical
    rather than a flag someone can forget to set.
    """
    if bars.empty:
        raise ValueError("cannot split an empty bar series")
    last = pd.Timestamp(bars["ts"].iloc[-1])
    cut = last - pd.DateOffset(months=holdout_months)
    dev = bars[bars["ts"] < cut].reset_index(drop=True)
    hold = bars[bars["ts"] >= cut].reset_index(drop=True)
    if dev.empty:
        raise ValueError(
            f"splitting at {cut} leaves no development data; the series spans only "
            f"{bars['ts'].iloc[0]} to {last}"
        )
    return dev, hold


def status_report() -> str:
    """Human-readable holdout status, for the weekly review."""
    rs = reads()
    if not rs:
        return "Holdout: untouched. 0 reads logged. This is the healthy state."
    by_playbook: dict[str, list[HoldoutRead]] = {}
    for r in rs:
        by_playbook.setdefault(r.playbook, []).append(r)
    lines = [f"Holdout: {len(rs)} read(s) logged across {len(by_playbook)} playbook(s)."]
    for pb, items in sorted(by_playbook.items()):
        voided = any(i.status == "VOID" for i in items)
        flag = "  *** VOIDED - returned to research ***" if voided else ""
        lines.append(f"  {pb}: {len(items)} read(s), first {items[0].ts_utc}{flag}")
    return "\n".join(lines)
