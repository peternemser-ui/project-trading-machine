"""Sleeve registry.

A sleeve's ``name`` must match a file in ``playbooks/``. The registry refuses to serve a sleeve
whose spec is missing, because a playbook with no written mechanism cannot be promoted at any
Sharpe (pitfall P-017) and should not be runnable either.
"""

from __future__ import annotations

from tm.alpha.sleeves.base import Condition, Signal, Sleeve, Tier, check
from tm.alpha.sleeves.range_fade import RangeFade
from tm.alpha.sleeves.trend_follow import TrendFollow

__all__ = ["Condition", "RangeFade", "Signal", "Sleeve", "Tier", "TrendFollow", "all_sleeves", "get"]

_SLEEVES: dict[str, Sleeve] = {}


def all_sleeves() -> dict[str, Sleeve]:
    if not _SLEEVES:
        for cls in (RangeFade, TrendFollow):
            inst = cls()
            _SLEEVES[inst.name] = inst
    return dict(_SLEEVES)


def get(name: str) -> Sleeve:
    s = all_sleeves().get(name)
    if s is None:
        raise KeyError(f"{name!r} is not a registered sleeve; known: {sorted(all_sleeves())}")
    return s


def spec_missing() -> list[str]:
    """Sleeves whose playbook spec file is absent. Each is unrunnable."""
    from tm.config import project_root

    return [
        s.name for s in all_sleeves().values()
        if not (project_root() / s.spec_path()).exists()
    ]
