"""Ledger persistence: create, append, read.

Append-only by construction. There is no update path for a decision row's machine-owned fields,
and the two label-filling operations that must mutate rows (falsifier adjudication, comment
round-trip) go through named functions that rewrite the whole file atomically and refuse to touch
any other column.

The alternative — letting arbitrary code open decisions.csv and write to it — is how a track
record quietly becomes fiction.
"""

from __future__ import annotations

import csv
import os
import subprocess
import tempfile
import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from tm.config import ledger_root
from tm.ledger.schemas import (
    LEDGER_FILES,
    OPERATOR_OWNED_COLUMNS,
    SCHEMA_VERSION,
)


@lru_cache(maxsize=1)
def code_version() -> str:
    """Git describe, for the audit trail. Falls back gracefully outside a repo."""
    try:
        out = subprocess.run(
            ["git", "describe", "--always", "--dirty", "--tags"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        v = out.stdout.strip()
        return v if v else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def new_decision_id() -> str:
    """Sortable, unique, and readable in a spreadsheet."""
    return f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"


def ledger_path(filename: str) -> Path:
    if filename not in LEDGER_FILES:
        raise KeyError(f"{filename!r} is not a known ledger file; expected {sorted(LEDGER_FILES)}")
    return ledger_root() / filename


def ensure_exists(filename: str) -> Path:
    """Create the file with its frozen header if absent. Idempotent."""
    path = ledger_path(filename)
    columns = LEDGER_FILES[filename]
    if not path.exists():
        with path.open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh, lineterminator="\n").writerow(columns)
    return path


def ensure_all() -> list[Path]:
    return [ensure_exists(name) for name in LEDGER_FILES]


#: Files whose header has already been verified in this process, keyed by resolved path.
#:
#: The header is checked on first touch and on every read, not on every append. Re-reading the
#: header before each row cost 1.37s of a 2.1s simulation run -- 65% of the time -- because it
#: reopens the file thousands of times. The schema cannot change mid-process unless something
#: external rewrites the file, and that is a larger problem than this guard addresses.
_VERIFIED: set[str] = set()


def verify_header(filename: str, *, force: bool = False) -> None:
    """Fail loudly if an existing file's header has drifted from the frozen schema.

    A silently-reordered column is worse than a missing file: every historical row becomes
    subtly wrong and nothing errors.
    """
    path = ledger_path(filename)
    key = str(path)
    if not force and key in _VERIFIED:
        return
    if not path.exists():
        return
    expected = list(LEDGER_FILES[filename])
    with path.open(newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh), [])
    if header == expected:
        _VERIFIED.add(key)
        return
    if header == expected[: len(header)]:
        raise ValueError(
            f"{filename}: header is a prefix of the frozen schema (missing "
            f"{expected[len(header):]}). Appending columns is allowed but requires migrating "
            f"the file and a dated doctrine entry."
        )
    raise ValueError(
        f"{filename}: header does not match the frozen schema (version {SCHEMA_VERSION}).\n"
        f"  expected: {expected}\n  found:    {header}\n"
        f"Renaming, reordering or removing a ledger column is forbidden by the schema freeze."
    )


def append_row(filename: str, row: Mapping[str, Any]) -> None:
    """Append one row, filling absent columns with empty strings.

    Unknown keys are an error rather than a silent drop: a typo in a column name would
    otherwise lose the field permanently and never surface.
    """
    columns = LEDGER_FILES[filename]
    unknown = set(row) - set(columns)
    if unknown:
        raise KeyError(f"{filename}: unknown columns {sorted(unknown)}")
    ensure_exists(filename)
    verify_header(filename)
    with ledger_path(filename).open("a", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerow(
            [_fmt(row.get(c, "")) for c in columns]
        )


def append_rows(filename: str, rows: Iterable[Mapping[str, Any]]) -> int:
    n = 0
    for r in rows:
        append_row(filename, r)
        n += 1
    return n


def _fmt(v: Any) -> str:
    """Deterministic scalar formatting.

    Floats are not repr'd: a value that round-trips differently between runs would break the
    byte-identical golden replay test, which is the backbone of trusting the backtest at all.
    """
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        return f"{v:.10g}"
    if isinstance(v, datetime):
        return v.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(v)


def read_rows(filename: str) -> list[dict[str, str]]:
    path = ledger_path(filename)
    if not path.exists():
        return []
    # Forced: reads are rare, and a caller about to interpret historical rows deserves the
    # guarantee more than the append path needs the speed.
    verify_header(filename, force=True)
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def count_rows(filename: str) -> int:
    path = ledger_path(filename)
    if not path.exists():
        return 0
    with path.open(newline="", encoding="utf-8") as fh:
        return max(0, sum(1 for _ in fh) - 1)


# ---------------------------------------------------------------------------
# The only two sanctioned mutation paths.
# ---------------------------------------------------------------------------

#: The only columns the adjudication step may write. Writes to any other column are rejected.
_ADJUDICABLE_COLUMNS = frozenset(
    {
        "falsifier_outcome",
        "falsifier_resolved_utc",
        "process_label",
        "outcome_r",
        "outcome_mae_r",
        "outcome_mfe_r",
        "slippage_vs_model_ticks",
        "counterfactual_r",
        "counterfactual_resolved_utc",
    }
)


def fill_labels(decision_id: str, updates: Mapping[str, Any], *, allow_overwrite: bool = False) -> None:
    """Fill outcome/process labels on one existing decision row.

    Refuses to touch anything outside the adjudicable set, and by default refuses to overwrite a
    label that is already populated. Re-adjudicating a resolved decision is exactly how a track
    record gets quietly improved after the fact.
    """
    illegal = set(updates) - _ADJUDICABLE_COLUMNS
    if illegal:
        raise KeyError(
            f"fill_labels may only write adjudicable label columns; refused {sorted(illegal)}"
        )
    _rewrite("decisions.csv", decision_id, updates, allow_overwrite=allow_overwrite)


def fill_comments(decision_id: str, updates: Mapping[str, Any]) -> None:
    """Write operator comments back from journal.xlsx.

    Overwrite is permitted here and nowhere else: these columns belong to the human.
    """
    illegal = set(updates) - OPERATOR_OWNED_COLUMNS
    if illegal:
        raise KeyError(f"fill_comments may only write operator-owned columns; refused {sorted(illegal)}")
    _rewrite("decisions.csv", decision_id, updates, allow_overwrite=True)


def fill_labels_bulk(
    updates_by_id: Mapping[str, Mapping[str, Any]],
    *,
    allow_overwrite: bool = False,
) -> int:
    """Fill labels for many decisions in ONE file rewrite.

    ``fill_labels`` rewrites the whole CSV per call, which is correct and atomic for a single
    adjudication but O(N^2) when a simulation shadow-tracks thousands of no-trades at once: at
    6,000 decisions that is roughly 18 million row writes and it dominated the entire run.

    Same restrictions as ``fill_labels``: only adjudicable label columns, and by default no
    silent overwrite of a label that is already populated. Returns the number of rows changed.
    """
    for did, upd in updates_by_id.items():
        illegal = set(upd) - _ADJUDICABLE_COLUMNS
        if illegal:
            raise KeyError(
                f"fill_labels_bulk may only write adjudicable label columns; "
                f"refused {sorted(illegal)} for {did}"
            )

    filename = "decisions.csv"
    rows = read_rows(filename)
    if not rows:
        return 0

    index: dict[str, dict[str, str]] = {}
    for r in rows:
        did = r.get("decision_id") or ""
        if did:
            index[did] = r

    changed = 0
    for did, upd in updates_by_id.items():
        target = index.get(did)
        if target is None:
            continue
        touched = False
        for col, val in upd.items():
            existing = (target.get(col) or "").strip()
            if existing and not allow_overwrite:
                continue
            target[col] = _fmt(val)
            touched = True
        if touched:
            changed += 1

    if not changed:
        return 0

    columns = LEDGER_FILES[filename]
    path = ledger_path(filename)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(columns)
            for r in rows:
                w.writerow([r.get(c, "") for c in columns])
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return changed


def _rewrite(filename: str, decision_id: str, updates: Mapping[str, Any], *, allow_overwrite: bool) -> None:
    """Atomic whole-file rewrite touching exactly one row and only the named columns."""
    rows = read_rows(filename)
    if not rows:
        raise ValueError(f"{filename} has no rows; cannot update {decision_id}")
    matches = [r for r in rows if r.get("decision_id") == decision_id]
    if not matches:
        raise KeyError(f"{filename}: no row with decision_id {decision_id!r}")
    if len(matches) > 1:
        raise ValueError(f"{filename}: {len(matches)} rows share decision_id {decision_id!r}")

    target = matches[0]
    for col, val in updates.items():
        existing = (target.get(col) or "").strip()
        if existing and not allow_overwrite:
            raise ValueError(
                f"{filename}:{decision_id}.{col} is already {existing!r}. Re-adjudicating a "
                f"resolved label requires allow_overwrite=True and a logged reason."
            )
        target[col] = _fmt(val)

    columns = LEDGER_FILES[filename]
    path = ledger_path(filename)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(columns)
            for r in rows:
                w.writerow([r.get(c, "") for c in columns])
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
