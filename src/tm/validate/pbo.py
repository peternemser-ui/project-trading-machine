"""Probability of Backtest Overfitting, via Combinatorially Symmetric Cross-Validation.

The question PBO answers: *if I select the best-performing variant in-sample, how often does it
underperform the median out-of-sample?* If the answer is "about half the time", the selection
procedure has no skill and the winner is an artefact of the search.

Method (Bailey, Borwein, Lopez de Prado & Zhu, 2014, "The Probability of Backtest Overfitting"):

1. Take an (T x N) matrix of returns: T observations, N candidate variants.
2. Split the T rows into S contiguous blocks of equal size (S even, typically 16).
3. For each of the C(S, S/2) ways to choose S/2 blocks as in-sample, the complement is
   out-of-sample. CSCV is *symmetric*: it uses every such split, so there is no temporal arrow
   and no privileged ordering.
4. In each split, pick the variant n* with the best in-sample performance. Find its
   out-of-sample rank among all N variants, as a relative rank w in (0, 1).
5. logit(w) is the per-split overfit statistic. **PBO is the fraction of splits where
   logit(w) < 0**, i.e. where the in-sample winner landed below the out-of-sample median.

Interpretation, and why the symmetry matters: because CSCV has no temporal direction, it must
be run with **no embargo and no purging** — those are devices for *walk-forward* validation,
where the arrow of time is the point. Mixing the two produces a number that means neither thing.
Walk-forward and purged CV live in their own modules for exactly that reason.

A PBO near 0.5 means the selection process is noise. Near 0 means it genuinely generalises.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np


@dataclass(frozen=True, slots=True)
class PBOResult:
    """CSCV output, with the diagnostics that make the headline number interpretable."""

    pbo: float  # P(logit(rank) < 0): the probability of backtest overfitting
    n_splits: int
    n_variants: int
    n_blocks: int
    n_obs: int
    median_logit: float
    mean_is_rank: float  # average OOS rank of the IS winner, in (0,1)
    #: Performance degradation: IS performance of the winner vs its OOS performance.
    mean_is_perf: float
    mean_oos_perf: float
    #: How often the IS winner was also the OOS winner. Pure luck would be 1/N.
    winner_repeat_rate: float
    logits: np.ndarray

    @property
    def degradation(self) -> float:
        """How much of the in-sample performance survived out of sample."""
        if self.mean_is_perf == 0.0:
            return float("nan")
        return self.mean_oos_perf / self.mean_is_perf

    def passes(self, threshold: float) -> bool:
        return self.pbo <= threshold

    def explain(self) -> str:
        return (
            f"PBO={self.pbo:.4f} across {self.n_splits} CSCV splits of {self.n_blocks} blocks "
            f"({self.n_variants} variants, n={self.n_obs}). The in-sample winner landed at OOS "
            f"rank {self.mean_is_rank:.3f} on average (0.5 = no skill), repeated as OOS winner "
            f"{self.winner_repeat_rate:.1%} of the time (chance = {1/self.n_variants:.1%}). "
            f"Performance retained out of sample: {self.degradation:.1%} "
            f"(IS {self.mean_is_perf:.4f} -> OOS {self.mean_oos_perf:.4f})."
        )


def _sharpe_cols(block: np.ndarray) -> np.ndarray:
    """Per-column Sharpe of a (rows x variants) block.

    Zero-variance columns yield -inf rather than NaN, so a variant that never traded sorts to
    the bottom instead of silently winning an argmax comparison against NaN.
    """
    mean = block.mean(axis=0)
    sd = block.std(axis=0, ddof=1)
    out = np.full(mean.shape, -np.inf, dtype="float64")
    ok = sd > 0
    out[ok] = mean[ok] / sd[ok]
    return out


def combinatorially_symmetric_cv(
    returns_matrix: np.ndarray,
    *,
    n_blocks: int = 16,
    max_splits: int | None = None,
    performance=_sharpe_cols,
) -> PBOResult:
    """Run CSCV and return the probability of backtest overfitting.

    ``returns_matrix`` is (T observations x N variants). Every variant must be evaluated on the
    same observations, which is what makes the ranks comparable.

    ``n_blocks`` must be even. C(16, 8) = 12,870 splits, which is the standard choice and runs
    in well under a second for realistic N. ``max_splits`` subsamples deterministically for
    larger block counts.
    """
    r = np.asarray(returns_matrix, dtype="float64")
    if r.ndim != 2:
        raise ValueError(f"returns_matrix must be 2-D (T x N), got shape {r.shape}")
    n_obs, n_var = r.shape
    if n_var < 2:
        raise ValueError(
            f"PBO needs at least 2 variants to rank; got {n_var}. With a single variant there "
            f"was no selection, so there is no selection bias to measure — report the DSR "
            f"with n_trials=1 instead."
        )
    if n_blocks % 2 != 0:
        raise ValueError(f"n_blocks must be even for a symmetric split, got {n_blocks}")
    if n_blocks < 4:
        raise ValueError(f"n_blocks must be >= 4, got {n_blocks}")
    if n_obs < n_blocks * 4:
        raise ValueError(
            f"need at least {n_blocks * 4} observations for {n_blocks} blocks, got {n_obs}. "
            f"Blocks shorter than a few observations make the per-block Sharpe meaningless."
        )
    if not np.isfinite(r).all():
        raise ValueError(
            "returns_matrix contains non-finite values. A NaN in one variant's column would "
            "silently distort every rank it participates in."
        )

    # Contiguous, equal-length blocks. The tail remainder is dropped rather than unevenly
    # distributed, so every block carries the same weight in the ranking.
    block_len = n_obs // n_blocks
    usable = block_len * n_blocks
    blocks = [r[i * block_len : (i + 1) * block_len, :] for i in range(n_blocks)]

    all_splits = list(combinations(range(n_blocks), n_blocks // 2))
    if max_splits is not None and len(all_splits) > max_splits:
        # Deterministic stride-based subsample: no RNG, so the result is reproducible.
        step = len(all_splits) / max_splits
        idx = sorted({int(i * step) for i in range(max_splits)})
        all_splits = [all_splits[i] for i in idx]

    logits: list[float] = []
    is_ranks: list[float] = []
    is_perfs: list[float] = []
    oos_perfs: list[float] = []
    repeats = 0

    for is_idx in all_splits:
        is_set = set(is_idx)
        oos_idx = [i for i in range(n_blocks) if i not in is_set]

        is_data = np.concatenate([blocks[i] for i in is_idx], axis=0)
        oos_data = np.concatenate([blocks[i] for i in oos_idx], axis=0)

        is_perf = performance(is_data)
        oos_perf = performance(oos_data)

        if not np.isfinite(is_perf).any():
            continue

        best = int(np.nanargmax(np.where(np.isfinite(is_perf), is_perf, -np.inf)))

        # Relative rank of the IS winner within the OOS performance distribution.
        finite_oos = np.where(np.isfinite(oos_perf), oos_perf, -np.inf)
        order = finite_oos.argsort()  # ascending
        rank_pos = int(np.where(order == best)[0][0])  # 0 = worst
        w = (rank_pos + 1) / (n_var + 1)  # in (0,1), never exactly 0 or 1

        logits.append(math.log(w / (1.0 - w)))
        is_ranks.append(w)
        is_perfs.append(float(is_perf[best]))
        oos_perfs.append(float(finite_oos[best]))
        if rank_pos == n_var - 1:
            repeats += 1

    if not logits:
        raise ValueError("no usable CSCV splits; every split had degenerate performance")

    lg = np.asarray(logits, dtype="float64")
    return PBOResult(
        pbo=float((lg < 0.0).mean()),
        n_splits=len(logits),
        n_variants=n_var,
        n_blocks=n_blocks,
        n_obs=usable,
        median_logit=float(np.median(lg)),
        mean_is_rank=float(np.mean(is_ranks)),
        mean_is_perf=float(np.mean(is_perfs)),
        mean_oos_perf=float(np.mean(oos_perfs)),
        winner_repeat_rate=repeats / len(logits),
        logits=lg,
    )


def probability_of_backtest_overfitting(
    returns_matrix: np.ndarray, *, n_blocks: int = 16, max_splits: int | None = None
) -> PBOResult:
    """Convenience alias for :func:`combinatorially_symmetric_cv`."""
    return combinatorially_symmetric_cv(
        returns_matrix, n_blocks=n_blocks, max_splits=max_splits
    )
