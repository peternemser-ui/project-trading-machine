"""The multiplicity counter. Hard rule H12.

Your write-up names this as the one risk the source QA system does not share: *"The multiplicity
problem is yours alone."* A QA pipeline cannot data-mine its way to a false positive. A strategy
search can, trivially, and in good faith.

``trials.csv`` logs **every** parameter set ever evaluated for a playbook — including the ones
abandoned, including the ones "just looked at", including the ones that errored. That count feeds
the Deflated Sharpe Ratio threshold, so looking harder provably raises the bar a strategy must
clear.

This must be built before any searching starts, because **it cannot be reconstructed afterwards.**
Nobody remembers the forty variants they discarded in week two, and the DSR computed without them
is not conservative, it is wrong.

The deliberate friction: ``record`` is the only way to run an evaluation through the harness, so
forgetting to log a trial means forgetting to evaluate it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

from tm.ledger import store
from tm.ledger.schemas import TRIALS_COLUMNS


class TrialOutcome:
    EVALUATED = "evaluated"
    ABANDONED = "abandoned"
    PROMOTED = "promoted"
    REJECTED = "rejected"
    ERRORED = "errored"


def params_hash(params: Mapping[str, Any]) -> str:
    """Stable hash of a parameter set.

    Canonical JSON with sorted keys, so ``{"a":1,"b":2}`` and ``{"b":2,"a":1}`` are recognised as
    the same trial rather than counted twice.
    """
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class Trial:
    trial_id: str
    playbook: str
    params: dict[str, Any]
    params_hash: str
    in_sample_sharpe: float
    oos_sharpe: float
    n_trades: int
    cost_multiplier: float
    outcome: str
    notes: str


def record(
    playbook: str,
    params: Mapping[str, Any],
    *,
    in_sample_sharpe: float = float("nan"),
    oos_sharpe: float = float("nan"),
    n_trades: int = 0,
    cost_multiplier: float = 1.0,
    outcome: str = TrialOutcome.EVALUATED,
    notes: str = "",
    data_span_start: str = "",
    data_span_end: str = "",
    n_observations: int = 0,
    now: datetime | None = None,
) -> Trial:
    """Log one trial. Call this for every evaluation, successful or not."""
    ts = (now or datetime.now(UTC)).astimezone(UTC)
    ph = params_hash(params)
    tid = f"{playbook}-{ts:%Y%m%dT%H%M%S}-{ph[:8]}"

    row = {
        "trial_id": tid,
        "ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "playbook": playbook,
        "params_json": json.dumps(params, sort_keys=True, separators=(",", ":"), default=str),
        "params_hash": ph,
        "data_span_start": data_span_start,
        "data_span_end": data_span_end,
        "n_observations": n_observations,
        "in_sample_sharpe": in_sample_sharpe,
        "oos_sharpe": oos_sharpe,
        "n_trades": n_trades,
        "cost_multiplier": cost_multiplier,
        "outcome": outcome,
        "notes": notes,
        "code_version": store.code_version(),
    }
    store.append_row("trials.csv", row)
    return Trial(
        trial_id=tid,
        playbook=playbook,
        params=dict(params),
        params_hash=ph,
        in_sample_sharpe=in_sample_sharpe,
        oos_sharpe=oos_sharpe,
        n_trades=n_trades,
        cost_multiplier=cost_multiplier,
        outcome=outcome,
        notes=notes,
    )


@dataclass(frozen=True, slots=True)
class TrialHistory:
    """Everything the DSR needs to know about how hard a playbook was searched."""

    playbook: str
    n_trials: int
    n_distinct_params: int
    sharpes: np.ndarray
    sr_variance: float
    outcomes: dict[str, int]

    def explain(self) -> str:
        return (
            f"{self.playbook}: {self.n_trials} trials logged "
            f"({self.n_distinct_params} distinct parameter sets), "
            f"in-sample Sharpe variance {self.sr_variance:.6f}, "
            f"outcomes {self.outcomes}"
        )


def history(playbook: str | None = None) -> TrialHistory:
    """Read the trial history, for feeding the DSR.

    ``n_trials`` counts **rows**, not distinct parameter sets. Re-evaluating the same parameters
    on new data is a genuine additional look at the data and counts again; that is the
    conservative reading and the one the DSR wants.
    """
    rows = store.read_rows("trials.csv")
    if playbook is not None:
        rows = [r for r in rows if r.get("playbook") == playbook]

    sharpes: list[float] = []
    hashes: set[str] = set()
    outcomes: dict[str, int] = {}
    for r in rows:
        hashes.add(r.get("params_hash", ""))
        oc = r.get("outcome", "") or "unknown"
        outcomes[oc] = outcomes.get(oc, 0) + 1
        raw = (r.get("in_sample_sharpe") or "").strip()
        if raw:
            try:
                v = float(raw)
            except ValueError:
                continue
            if np.isfinite(v):
                sharpes.append(v)

    arr = np.asarray(sharpes, dtype="float64")
    var = float(arr.var(ddof=1)) if arr.size >= 2 else 0.0

    return TrialHistory(
        playbook=playbook or "<all>",
        n_trials=len(rows),
        n_distinct_params=len(hashes),
        sharpes=arr,
        sr_variance=var,
        outcomes=outcomes,
    )


def count(playbook: str | None = None) -> int:
    """Total trials logged. This is the ``n_trials`` the DSR must be given."""
    return history(playbook).n_trials


def assert_logged(playbook: str, params: Mapping[str, Any]) -> None:
    """Fail if a parameter set has never been logged.

    Guards the path where someone computes a backtest directly and then asks for a DSR: if the
    trial was never recorded, the DSR denominator is a lie.
    """
    ph = params_hash(params)
    rows = store.read_rows("trials.csv")
    if not any(r.get("playbook") == playbook and r.get("params_hash") == ph for r in rows):
        raise ValueError(
            f"parameter set {ph} for playbook {playbook!r} was never logged to trials.csv. "
            f"Every evaluation must be recorded before its results are used — an unlogged "
            f"trial silently inflates every DSR computed afterwards (rule H12)."
        )


def _schema_check() -> None:
    expected = set(TRIALS_COLUMNS)
    written = {
        "trial_id", "ts_utc", "playbook", "params_json", "params_hash",
        "data_span_start", "data_span_end", "n_observations", "in_sample_sharpe",
        "oos_sharpe", "n_trades", "cost_multiplier", "outcome", "notes", "code_version",
    }
    missing = expected - written
    if missing:
        raise AssertionError(f"trials.record does not populate {sorted(missing)}")


_schema_check()
