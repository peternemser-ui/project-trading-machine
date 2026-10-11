"""Purged k-fold cross-validation with embargo, and walk-forward splitting.

Pitfall P-013: standard k-fold on financial data leaks. A label computed as a forward return over
*h* bars overlaps the next *h* samples, so a training sample adjacent to the test set shares
information with it. The model then "predicts" something it was effectively shown, and every
resulting number is leakage dressed as skill.

Two devices fix it (Lopez de Prado, *Advances in Financial Machine Learning*, ch. 7):

* **Purging** — drop training samples whose label window overlaps the test window at all.
* **Embargo** — additionally drop training samples for a short span *after* the test window,
  because serial correlation in features means the bars immediately following a test block still
  carry information about it.

Contrast with CSCV in ``pbo.py``: that method is deliberately symmetric and runs with no purging
and no embargo, because it is measuring selection consistency rather than forecast skill. These
are different questions and mixing their machinery produces a number that answers neither.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True, slots=True)
class Split:
    """One train/test split, as positional index arrays."""

    train: np.ndarray
    test: np.ndarray
    fold: int
    n_purged: int
    n_embargoed: int

    def __post_init__(self) -> None:
        if np.intersect1d(self.train, self.test).size:
            raise AssertionError(
                f"fold {self.fold}: train and test overlap. This is leakage by construction "
                f"and must never be returned."
            )

    def summary(self) -> str:
        return (
            f"fold {self.fold}: train={self.train.size} test={self.test.size} "
            f"purged={self.n_purged} embargoed={self.n_embargoed}"
        )


def _label_end_times(
    event_times: pd.Series, horizon_bars: int
) -> np.ndarray:
    """Index position at which each sample's label is fully determined.

    A sample at position *i* with an *h*-bar forward-return label is not resolved until *i+h*.
    That end position, not the start, is what determines overlap.
    """
    n = len(event_times)
    return np.minimum(np.arange(n) + horizon_bars, n - 1)


def purged_kfold(
    n_samples: int,
    *,
    n_folds: int = 5,
    horizon_bars: int = 1,
    embargo_pct: float = 0.01,
) -> Iterator[Split]:
    """Purged k-fold splits with an embargo, over contiguous test blocks.

    ``horizon_bars`` is the label horizon: how many bars forward the label looks. Getting this
    wrong is the whole ballgame — too small and overlap survives, which is leakage.

    ``embargo_pct`` is a fraction of the total sample length, applied after each test block.
    """
    if n_folds < 2:
        raise ValueError(f"n_folds must be >= 2, got {n_folds}")
    if horizon_bars < 1:
        raise ValueError(f"horizon_bars must be >= 1, got {horizon_bars}")
    if not 0.0 <= embargo_pct < 0.5:
        raise ValueError(f"embargo_pct must be in [0, 0.5), got {embargo_pct}")
    if n_samples < n_folds * (horizon_bars + 2):
        raise ValueError(
            f"{n_samples} samples is too few for {n_folds} folds at horizon {horizon_bars}. "
            f"Short folds make the purge consume the entire training set."
        )

    indices = np.arange(n_samples)
    label_end = _label_end_times(pd.Series(indices), horizon_bars)
    embargo = int(round(n_samples * embargo_pct))

    bounds = np.linspace(0, n_samples, n_folds + 1).astype(int)

    for fold in range(n_folds):
        t0, t1 = int(bounds[fold]), int(bounds[fold + 1])
        test = indices[t0:t1]
        if test.size == 0:
            continue

        # Purge: a training sample is dropped if its LABEL WINDOW [i, label_end[i]] touches the
        # test window at all. Checking only the sample's own position would leave the overlap in.
        overlaps = (label_end >= t0) & (indices <= t1 - 1)

        # Embargo: drop a span immediately after the test block.
        embargoed = np.zeros(n_samples, dtype=bool)
        if embargo > 0:
            e0, e1 = t1, min(n_samples, t1 + embargo)
            embargoed[e0:e1] = True

        in_test = np.zeros(n_samples, dtype=bool)
        in_test[t0:t1] = True

        drop = overlaps | embargoed | in_test
        train = indices[~drop]

        if train.size == 0:
            raise ValueError(
                f"fold {fold}: purging and embargo removed the entire training set. "
                f"Reduce horizon_bars ({horizon_bars}), reduce embargo_pct ({embargo_pct}) "
                f"or lengthen the sample ({n_samples})."
            )

        yield Split(
            train=train,
            test=test,
            fold=fold,
            n_purged=int((overlaps & ~in_test & ~embargoed).sum()),
            n_embargoed=int((embargoed & ~in_test).sum()),
        )


# ---------------------------------------------------------------------------
# Walk-forward. Here the arrow of time is the entire point.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WalkForwardWindow:
    """One walk-forward step. Train always strictly precedes test."""

    train_start: int
    train_end: int  # exclusive
    test_start: int
    test_end: int  # exclusive
    step: int
    anchored: bool

    @property
    def train(self) -> np.ndarray:
        return np.arange(self.train_start, self.train_end)

    @property
    def test(self) -> np.ndarray:
        return np.arange(self.test_start, self.test_end)

    def summary(self) -> str:
        kind = "anchored" if self.anchored else "rolling"
        return (
            f"step {self.step} ({kind}): train [{self.train_start}:{self.train_end}) "
            f"n={self.train_end - self.train_start}, "
            f"test [{self.test_start}:{self.test_end}) n={self.test_end - self.test_start}"
        )


def walk_forward(
    n_samples: int,
    *,
    train_size: int,
    test_size: int,
    horizon_bars: int = 1,
    anchored: bool = False,
    step_size: int | None = None,
) -> Iterator[WalkForwardWindow]:
    """Walk-forward windows, anchored or rolling.

    Anchored: every window starts at sample 0, so the training set grows. Rolling: the training
    window is a fixed length that slides. Run both — anchored measures whether more history
    helps, rolling measures whether the edge is stable, and those are different claims.

    ``horizon_bars`` creates a gap between train and test so that the last training sample's
    label cannot extend into the test window. This is the walk-forward analogue of purging, and
    omitting it is the most common silent leak in a walk-forward backtest.
    """
    if train_size < 1 or test_size < 1:
        raise ValueError(f"train_size and test_size must be >= 1, got {train_size}, {test_size}")
    if horizon_bars < 1:
        raise ValueError(f"horizon_bars must be >= 1, got {horizon_bars}")
    step = step_size if step_size is not None else test_size
    if step < 1:
        raise ValueError(f"step_size must be >= 1, got {step}")

    # The label of the final training sample resolves horizon_bars later, so the test window
    # must begin after that.
    gap = horizon_bars
    min_needed = train_size + gap + test_size
    if n_samples < min_needed:
        raise ValueError(
            f"need at least {min_needed} samples for train={train_size}, gap={gap}, "
            f"test={test_size}; got {n_samples}"
        )

    i = 0
    s = 0
    while True:
        train_end = train_size + i
        test_start = train_end + gap
        test_end = test_start + test_size
        if test_end > n_samples:
            break
        yield WalkForwardWindow(
            train_start=0 if anchored else i,
            train_end=train_end,
            test_start=test_start,
            test_end=test_end,
            step=s,
            anchored=anchored,
        )
        i += step
        s += 1


def assert_no_leakage(split: Split | WalkForwardWindow, horizon_bars: int) -> None:
    """Assert a split cannot leak. Called in tests and in the validation harness.

    Cheap, and the one assertion worth making redundantly: a leaky split produces a believable
    number, which is far more dangerous than a crash.
    """
    if isinstance(split, WalkForwardWindow):
        if split.test_start < split.train_end + horizon_bars:
            raise AssertionError(
                f"walk-forward step {split.step}: test starts at {split.test_start} but the "
                f"last training label resolves at {split.train_end + horizon_bars - 1}. "
                f"Leakage of {split.train_end + horizon_bars - split.test_start} bars."
            )
        return

    if np.intersect1d(split.train, split.test).size:
        raise AssertionError(f"fold {split.fold}: train/test overlap")
    t0, t1 = int(split.test.min()), int(split.test.max())
    too_close = split.train[(split.train < t0) & (split.train + horizon_bars >= t0)]
    if too_close.size:
        raise AssertionError(
            f"fold {split.fold}: {too_close.size} training samples have label windows reaching "
            f"into the test block starting at {t0}; purging failed."
        )
    _ = t1
