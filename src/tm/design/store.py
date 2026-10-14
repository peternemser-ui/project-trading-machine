"""Draft strategy documents: create, load, save, archive, and build into runnable sleeves.

A draft is one canonical JSON document plus a mechanism spec in markdown, under
``candidates/<id>/``. The editable surface is deliberately the engine's *named thresholds* and
structure (universe, timeframes, stop, hold) — the condition logic itself stays in the typed,
tested engine classes, so a draft is always executable and always explainable by the pipeline
inspector. Arbitrary new condition logic is a Phase 3 code path, not a form field.

Doctrine hooks:
- H12: a save that changes parameters records a trial for the draft, so searching the parameter
  space from the Design Center raises the Deflated Sharpe bar exactly like any other search.
- Drafts live outside the playbook registry; nothing here can mark a strategy executable for
  live use. Promotion runs through Module 10, not this file.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tm.alpha.sleeves import Sleeve, all_sleeves
from tm.alpha.sleeves.range_fade import RangeFade
from tm.alpha.sleeves.rsi_reversion import RsiReversion
from tm.alpha.sleeves.trend_follow import TrendFollow
from tm.config import project_root
from tm import instruments as I

ALLOWED_TFS = ("5m", "15m", "30m", "1h", "4h", "1d")

#: Structural attributes handled as first-class fields rather than engine params.
_STRUCTURAL = {"name", "sleeve", "context_tf", "setup_tf", "trigger_tf", "universe",
               "max_hold_minutes", "atr_stop_multiple"}

ENGINES: dict[str, type[Sleeve]] = {
    "range_fade": RangeFade,
    "trend_follow": TrendFollow,
    "rsi_reversion": RsiReversion,
}

ENGINE_LABELS = {
    "range_fade": "Mean reversion — fade a stretched move back to its anchor",
    "trend_follow": "Trend following — ride a persistent directional move",
    "rsi_reversion": "Wilder RSI reversion — multi-timeframe RSI extremes, fade back to the anchor",
}

#: One-line meaning per tunable threshold, shown next to the input in Configure.
PARAM_NOTES: dict[str, str] = {
    "ctx_spread_max": "Context: max |EMA spread| in ATRs for the frame to count as a range",
    "ctx_efficiency_max": "Context: max efficiency ratio — an efficient path is a trend",
    "dev_atr_trigger": "Setup: deviation from anchor (in ATRs) that creates a candidate",
    "zscore_trigger": "Setup: z-score confirming the same stretch independently",
    "donchian_edge": "Setup: how close to the channel edge price must be (0–0.5)",
    "rsi_floor": "Setup: RSI below this is exhaustion — more likely information",
    "rsi_ceiling": "Setup: RSI above this is exhaustion on the short side",
    "vol_rank_max": "MECHANISM: vol percentile above this means the move is informational",
    "volume_rel_max": "MECHANISM: relative volume above this means real demand, not a sweep",
    "gap_atr_max": "Trigger: max |gap| in ATRs — a gap changes what is being traded",
    "spread_ticks_max": "Trigger: max acceptable spread in ticks",
    "ctx_spread_min": "Context: min |EMA spread| in ATRs for a trend to exist",
    "ctx_efficiency_min": "Context: min efficiency ratio — the path must be going somewhere",
    "tsmom_trigger": "Setup: time-series momentum strength required",
    "donchian_exhausted": "Setup: channel position beyond this is chasing an exhausted move",
    "dev_atr_max": "Setup: max deviation from anchor — too stretched means late",
    "trail_atr_multiple": "Exit: trailing stop distance in ATRs",
    "ctx_rsi_low": "Context: higher-frame Wilder RSI must be ABOVE this (no downtrend overhead)",
    "ctx_rsi_high": "Context: higher-frame Wilder RSI must be BELOW this (no uptrend overhead)",
    "rsi_oversold": "Setup: Wilder RSI at or below this creates a long candidate (classic 30)",
    "rsi_overbought": "Setup: Wilder RSI at or above this creates a short candidate (classic 70)",
    "rsi_extreme_floor": "Setup: RSI below this is exhaustion — more likely information, no trade",
    "rsi_extreme_ceiling": "Setup: RSI above this is exhaustion on the short side",
    "dev_atr_min": "Setup: price must actually be displaced this many ATRs — RSI alone is not a stretch",
}


def engine_params(engine: str) -> dict[str, float]:
    """The tunable numeric thresholds an engine exposes, with its defaults."""
    cls = ENGINES[engine]
    out: dict[str, float] = {}
    for k in vars(cls):
        if k.startswith("_") or k in _STRUCTURAL:
            continue
        v = getattr(cls, k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = float(v)
    return out


def engine_catalog() -> list[dict[str, Any]]:
    out = []
    for key, cls in ENGINES.items():
        out.append(
            {
                "key": key,
                "label": ENGINE_LABELS[key],
                "sleeve": cls.sleeve,
                "defaults": {
                    "universe": list(cls.universe),
                    "context_tf": cls.context_tf,
                    "setup_tf": cls.setup_tf,
                    "trigger_tf": cls.trigger_tf,
                    "max_hold_minutes": cls.max_hold_minutes,
                    "atr_stop_multiple": cls.atr_stop_multiple,
                },
                "params": [
                    {"key": k, "default": v, "note": PARAM_NOTES.get(k, "")}
                    for k, v in sorted(engine_params(key).items())
                ],
            }
        )
    return out


# ---------------------------------------------------------------------------
# Document CRUD
# ---------------------------------------------------------------------------


def drafts_root() -> Path:
    return project_root() / "candidates"


def _dir(draft_id: str) -> Path:
    return drafts_root() / draft_id


def _doc_path(draft_id: str) -> Path:
    return _dir(draft_id) / "strategy.json"


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return s[:40] or "strategy"


_SPEC_TEMPLATE = """# {title}

Status: `draft` · Engine: {engine} · Created: {date}

## 1. Mechanism — why this should work, written before any statistics

*The claim.* Describe, in plain English, the inefficiency this strategy harvests.

*Who is on the other side, and why they lose.* Name the counterparty population.

*Why the edge should persist.* What stops it from being arbitraged away?

*When it should stop working.* The regime or structural change that invalidates it.

A fit with no mechanism is not promotable at any Sharpe. Fill this section in before
tuning a single parameter.
"""


def create(title: str, engine: str) -> dict[str, Any]:
    if engine not in ENGINES:
        raise ValueError(f"unknown engine {engine!r}; known: {sorted(ENGINES)}")
    title = title.strip()
    if not title:
        raise ValueError("a strategy needs a name")

    base = slugify(title)
    draft_id = base
    n = 2
    while _dir(draft_id).exists() or draft_id in all_sleeves():
        draft_id = f"{base}_{n}"
        n += 1

    cls = ENGINES[engine]
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {
        "id": draft_id,
        "title": title,
        "engine": engine,
        "status": "draft",
        "rev": 1,
        "created_utc": now,
        "updated_utc": now,
        "universe": list(cls.universe),
        "context_tf": cls.context_tf,
        "setup_tf": cls.setup_tf,
        "trigger_tf": cls.trigger_tf,
        "max_hold_minutes": cls.max_hold_minutes,
        "atr_stop_multiple": cls.atr_stop_multiple,
        "params": engine_params(engine),
    }
    d = _dir(draft_id)
    d.mkdir(parents=True, exist_ok=False)
    _doc_path(draft_id).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    (d / "spec.md").write_text(
        _SPEC_TEMPLATE.format(title=title, engine=engine, date=now[:10]), encoding="utf-8"
    )
    _log_history(draft_id, {"rev": 1, "event": "created", "engine": engine})
    return doc


def list_drafts() -> list[dict[str, Any]]:
    root = drafts_root()
    if not root.exists():
        return []
    out = []
    for p in sorted(root.iterdir()):
        if p.is_dir() and (p / "strategy.json").exists() and not p.name.startswith("_"):
            try:
                out.append(load(p.name))
            except (OSError, json.JSONDecodeError, ValueError):
                continue  # a corrupt draft never takes the whole listing down
    return out


def load(draft_id: str) -> dict[str, Any]:
    p = _doc_path(_safe_id(draft_id))
    if not p.exists():
        raise KeyError(f"no draft named {draft_id!r}")
    return json.loads(p.read_text(encoding="utf-8"))


def spec_markdown(draft_id: str) -> str:
    p = _dir(_safe_id(draft_id)) / "spec.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _safe_id(draft_id: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]{1,60}", draft_id or ""):
        raise ValueError(f"invalid draft id {draft_id!r}")
    return draft_id


def validate_patch(doc: dict[str, Any], patch: dict[str, Any]) -> list[str]:
    """Human-readable validation errors; empty means the patch is applicable."""
    errors: list[str] = []
    reg = I.registry()
    known_params = set(engine_params(doc["engine"]))

    if "universe" in patch:
        uni = patch["universe"]
        if not isinstance(uni, list) or not uni:
            errors.append("universe must be a non-empty list of symbols")
        else:
            bad = [s for s in uni if s not in reg]
            if bad:
                errors.append(f"unknown instrument(s): {', '.join(map(str, bad))}")
    for tf_key in ("context_tf", "setup_tf", "trigger_tf"):
        if tf_key in patch and patch[tf_key] not in ALLOWED_TFS:
            errors.append(f"{tf_key} must be one of {', '.join(ALLOWED_TFS)}")
    if "atr_stop_multiple" in patch:
        try:
            v = float(patch["atr_stop_multiple"])
            if not (0.5 <= v <= 10.0):
                errors.append("atr_stop_multiple must be between 0.5 and 10")
        except (TypeError, ValueError):
            errors.append("atr_stop_multiple must be a number")
    if "max_hold_minutes" in patch:
        try:
            v = int(patch["max_hold_minutes"])
            if not (5 <= v <= 60 * 24 * 60):
                errors.append("max_hold_minutes must be between 5 and 86400")
        except (TypeError, ValueError):
            errors.append("max_hold_minutes must be an integer")
    for k, v in (patch.get("params") or {}).items():
        if k not in known_params:
            errors.append(f"{k} is not a parameter of the {doc['engine']} engine")
            continue
        try:
            f = float(v)
            if f != f or f in (float("inf"), float("-inf")):
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"{k} must be a finite number")
    if "title" in patch and not str(patch["title"]).strip():
        errors.append("title cannot be empty")
    return errors


def save(draft_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    """Apply a patch to a draft, bump the revision, and honour H12.

    Only known fields are applied; anything else in the patch is ignored rather than stored,
    so a malformed client cannot smuggle new keys into the canonical document.
    """
    doc = load(draft_id)
    errors = validate_patch(doc, patch)
    if errors:
        raise ValueError("; ".join(errors))

    changed: dict[str, Any] = {}
    for key in ("title", "universe", "context_tf", "setup_tf", "trigger_tf"):
        if key in patch and patch[key] != doc.get(key):
            changed[key] = patch[key]
            doc[key] = patch[key]
    if "atr_stop_multiple" in patch and float(patch["atr_stop_multiple"]) != doc["atr_stop_multiple"]:
        changed["atr_stop_multiple"] = doc["atr_stop_multiple"] = float(patch["atr_stop_multiple"])
    if "max_hold_minutes" in patch and int(patch["max_hold_minutes"]) != doc["max_hold_minutes"]:
        changed["max_hold_minutes"] = doc["max_hold_minutes"] = int(patch["max_hold_minutes"])
    params_changed = False
    for k, v in (patch.get("params") or {}).items():
        f = float(v)
        if doc["params"].get(k) != f:
            doc["params"][k] = f
            changed.setdefault("params", {})[k] = f
            params_changed = True

    if "spec_markdown" in patch:
        new_md = str(patch["spec_markdown"])
        p = _dir(_safe_id(draft_id)) / "spec.md"
        if not p.exists() or p.read_text(encoding="utf-8") != new_md:
            p.write_text(new_md, encoding="utf-8")
            changed["spec_markdown"] = f"{len(new_md)} chars"

    if not changed:
        return doc

    doc["rev"] += 1
    doc["updated_utc"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _doc_path(draft_id).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    _log_history(draft_id, {"rev": doc["rev"], "event": "saved", "changed": changed})

    # H12: a parameter or structural rule change is a new trial and raises the DSR bar.
    if params_changed or any(k in changed for k in
                             ("universe", "context_tf", "setup_tf", "trigger_tf",
                              "atr_stop_multiple", "max_hold_minutes")):
        from tm.validate import trials

        trials.record(
            doc["id"],
            {**doc["params"], "universe": doc["universe"], "atr_stop": doc["atr_stop_multiple"],
             "tfs": [doc["context_tf"], doc["setup_tf"], doc["trigger_tf"]],
             "max_hold": doc["max_hold_minutes"]},
            notes=f"design-center save rev {doc['rev']} (H12: parameter change is a trial)",
        )
    return doc


def archive(draft_id: str) -> str:
    """Move a draft out of the active list. Nothing is deleted; history survives."""
    src = _dir(_safe_id(draft_id))
    if not src.exists():
        raise KeyError(f"no draft named {draft_id!r}")
    dest_root = drafts_root() / "_archive"
    dest_root.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    dest = dest_root / f"{draft_id}-{stamp}"
    shutil.move(str(src), str(dest))
    return str(dest)


def _log_history(draft_id: str, entry: dict[str, Any]) -> None:
    entry = {"ts_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **entry}
    with (_dir(draft_id) / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")


def history(draft_id: str) -> list[dict[str, Any]]:
    p = _dir(_safe_id(draft_id)) / "history.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


# ---------------------------------------------------------------------------
# Runnable sleeves from documents
# ---------------------------------------------------------------------------


def build_sleeve(doc: dict[str, Any]) -> Sleeve:
    """A draft document becomes a runnable sleeve: the engine class with the document's
    thresholds and structure. Same evaluate(), same conditions, same checkers."""
    base = ENGINES[doc["engine"]]
    spec_rel = f"candidates/{doc['id']}/spec.md"
    attrs: dict[str, Any] = {
        "name": doc["id"],
        "sleeve": base.sleeve,
        "context_tf": doc["context_tf"],
        "setup_tf": doc["setup_tf"],
        "trigger_tf": doc["trigger_tf"],
        "universe": tuple(doc["universe"]),
        "max_hold_minutes": int(doc["max_hold_minutes"]),
        "atr_stop_multiple": float(doc["atr_stop_multiple"]),
        "spec_path": lambda self: spec_rel,
    }
    for k, v in doc["params"].items():
        if k in engine_params(doc["engine"]):
            attrs[k] = float(v)
    cls = type(f"Draft_{doc['id']}", (base,), attrs)
    return cls()


def resolve_sleeve(name: str) -> Sleeve:
    """Registry playbooks first, then drafts. One resolver for the Desk, the simulator and
    the Design Center, so a draft is inspectable everywhere a playbook is."""
    reg = all_sleeves()
    if name in reg:
        return reg[name]
    return build_sleeve(load(name))
