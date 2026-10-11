"""Configuration loading.

One source of truth per number. The capital envelope lives in ``config/risk.yml`` and nowhere
else; the gate panels reference it rather than restating it. Loading is cached so that a single
process cannot pick up two different versions of the mandate mid-run.

Every config load records a content hash. That hash goes into every decision row, so a decision
can always be traced to the exact mandate that governed it (doctrine section 6, rule H12).
"""

from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

#: Env var that redirects where ledger CSVs and runtime state are written.
#:
#: Tests MUST set this. Without it, a test run appends rows to the real decisions.csv and
#: trials.csv, which corrupts the track record and silently inflates every future DSR (the
#: trial count would include test rows). Config and bar data still resolve against the real
#: project root; only mutable output moves.
LEDGER_ROOT_ENV = "TM_LEDGER_ROOT"


def project_root() -> Path:
    """Repository root, found by walking up for the doctrine log.

    Anchored on CLAUDE.md rather than on ``__file__`` depth so that moving modules between
    subpackages cannot silently break config resolution.
    """
    here = Path(__file__).resolve()
    for parent in [here, *here.parents]:
        if (parent / "CLAUDE.md").exists() and (parent / "config").is_dir():
            return parent
    raise RuntimeError(
        "Could not locate project root (looked for a directory containing both "
        "CLAUDE.md and config/). Run from inside the repository."
    )


_LEDGER_ROOT_CACHE: dict[str, Path] = {}


def ledger_root() -> Path:
    """Where mutable output goes: ledger CSVs, state, reports.

    Defaults to the project root. Overridden by ``TM_LEDGER_ROOT`` so that tests cannot write
    into the production track record.

    The directory is created once per distinct value rather than on every call. The first
    version ran ``mkdir`` on each access, which a simulation loop calls thousands of times.
    """
    override = os.environ.get(LEDGER_ROOT_ENV)
    if not override:
        return project_root()
    cached = _LEDGER_ROOT_CACHE.get(override)
    if cached is not None:
        return cached
    p = Path(override)
    p.mkdir(parents=True, exist_ok=True)
    _LEDGER_ROOT_CACHE[override] = p
    return p


@contextmanager
def ledger_root_override(path: Path | str):
    """Temporarily redirect ledger output. Used by the pytest fixture."""
    prev = os.environ.get(LEDGER_ROOT_ENV)
    os.environ[LEDGER_ROOT_ENV] = str(path)
    try:
        yield Path(path)
    finally:
        if prev is None:
            os.environ.pop(LEDGER_ROOT_ENV, None)
        else:
            os.environ[LEDGER_ROOT_ENV] = prev


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class LoadedConfig:
    """A parsed config plus the hash of the bytes it came from."""

    data: dict[str, Any]
    source: Path
    content_hash: str

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


@lru_cache(maxsize=None)
def load_yaml(relative_path: str) -> LoadedConfig:
    """Load and cache a YAML config relative to the project root."""
    path = project_root() / relative_path
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Config {path} did not parse to a mapping")
    return LoadedConfig(data=data, source=path, content_hash=_sha256(path))


def risk_config() -> LoadedConfig:
    """The capital envelope. The mandate, precedence level 2."""
    return load_yaml("config/risk.yml")


def gate_config(asset_class: str) -> LoadedConfig:
    """Gate panel for one asset class: ``futures``, ``fx`` or ``crypto``."""
    allowed = {"futures", "fx", "crypto"}
    if asset_class not in allowed:
        raise ValueError(f"Unknown asset class {asset_class!r}; expected one of {sorted(allowed)}")
    return load_yaml(f"config/gates/{asset_class}.yml")


# ---------------------------------------------------------------------------
# Typed accessors for the numbers that get read most often.
#
# These exist so that a typo in a config key fails loudly at one well-named place rather than
# silently returning None deep inside the sizing pipeline, where a None would become a zero
# and a zero would become "no trade" and nobody would ever notice the gate was not applied.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CapitalEnvelope:
    reserve_pct: float
    deployment_cap_pct: float
    risk_base_pct: float
    risk_max_pct: float
    risk_min_pct: float
    kelly_cap_fraction: float
    open_heat_max_pct: float
    cluster_heat_max_pct: float
    max_positions: int
    max_positions_per_cluster: int
    target_annual_vol: float
    atr_stop_multiple_default: float
    atr_lookback: int
    vol_lookback_days: int
    ewma_halflife_days: int
    config_hash: str

    def __post_init__(self) -> None:
        # Invariants that must hold for the envelope to mean anything. Checked at load time
        # because a mandate that contradicts itself is worse than no mandate.
        if not 0.0 <= self.reserve_pct < 1.0:
            raise ValueError(f"reserve_pct out of range: {self.reserve_pct}")
        if not 0.0 < self.deployment_cap_pct <= 1.0:
            raise ValueError(f"deployment_cap_pct out of range: {self.deployment_cap_pct}")
        if abs((self.reserve_pct + self.deployment_cap_pct) - 1.0) > 1e-9:
            raise ValueError(
                f"reserve_pct ({self.reserve_pct}) + deployment_cap_pct "
                f"({self.deployment_cap_pct}) must sum to 1.0"
            )
        if not self.risk_min_pct <= self.risk_base_pct <= self.risk_max_pct:
            raise ValueError(
                f"risk ordering violated: min={self.risk_min_pct} "
                f"base={self.risk_base_pct} max={self.risk_max_pct}"
            )
        if self.risk_max_pct > self.open_heat_max_pct:
            raise ValueError(
                f"risk_max_pct ({self.risk_max_pct}) exceeds open_heat_max_pct "
                f"({self.open_heat_max_pct}): a single trade could consume the whole heat budget"
            )
        if self.cluster_heat_max_pct > self.open_heat_max_pct:
            raise ValueError("cluster_heat_max_pct cannot exceed open_heat_max_pct")
        if not 0.0 < self.kelly_cap_fraction <= 1.0:
            raise ValueError(f"kelly_cap_fraction out of range: {self.kelly_cap_fraction}")


@lru_cache(maxsize=1)
def capital_envelope() -> CapitalEnvelope:
    cfg = risk_config()
    cap, rpt = cfg["capital"], cfg["risk_per_trade"]
    pf, sz = cfg["portfolio"], cfg["sizing"]
    return CapitalEnvelope(
        reserve_pct=float(cap["reserve_pct"]),
        deployment_cap_pct=float(cap["deployment_cap_pct"]),
        risk_base_pct=float(rpt["base_pct"]),
        risk_max_pct=float(rpt["max_pct"]),
        risk_min_pct=float(rpt["min_pct"]),
        kelly_cap_fraction=float(rpt["kelly_cap_fraction"]),
        open_heat_max_pct=float(pf["open_heat_max_pct"]),
        cluster_heat_max_pct=float(pf["cluster_heat_max_pct"]),
        max_positions=int(pf["max_positions"]),
        max_positions_per_cluster=int(pf["max_positions_per_cluster"]),
        target_annual_vol=float(pf["target_annual_vol"]),
        atr_stop_multiple_default=float(sz["atr_stop_multiple_default"]),
        atr_lookback=int(sz["atr_lookback"]),
        vol_lookback_days=int(sz["vol_lookback_days"]),
        ewma_halflife_days=int(sz["ewma_halflife_days"]),
        config_hash=cfg.content_hash,
    )
