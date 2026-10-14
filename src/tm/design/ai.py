"""The Design Center's Claude collaborator.

Scope, per AUTO_TRADE_SPEC sections 9.2 and 17.2: an AI suggestion is a **reviewable draft
diff**, nothing more. This module builds a bounded prompt from the strategy document, asks the
model for a structured proposal, validates it against the same rules as a human edit, and hands
it back for the operator to apply or discard. It never writes a file, never touches the mandate,
and has no tool access.

Privacy, per section 19: the prompt contains the draft document the user authored, the engine's
parameter catalog, and the registry's instrument symbols. No ledger rows, no account data, no
secrets. Credentials come from the operator's own environment (ANTHROPIC_API_KEY or an `ant`
login profile), held server-side and never echoed.
"""

from __future__ import annotations

import json
import re
from typing import Any

from tm.design import store

MODEL = "claude-opus-5"

_SYSTEM = """You are the strategy-design collaborator inside AUTO TRADE, a local systematic
trading workstation. You help the operator refine ONE draft strategy document.

Hard boundaries, not suggestions:
- You propose changes to THIS draft only: its title, prose mechanism spec, universe,
  timeframes, stop/hold structure, and the engine's named numeric thresholds.
- You cannot change risk limits, the capital mandate, approval state, or anything outside the
  draft. Do not propose it; if asked, say it is out of scope in the explanation.
- Every parameter change the operator applies is logged as a new trial (doctrine rule H12) and
  raises the statistical bar the strategy must later clear. Prefer few, reasoned changes over
  broad sweeps, and say WHY each change should work before any statistics exist.
- Honesty about mechanism beats optimism. If the request is a bad idea (curve-fitting, stop
  inside noise, probability theater), say so plainly in the explanation and propose the
  defensible alternative or nothing.

Respond with a single JSON object, no markdown fences, with exactly these keys:
{
  "explanation": "<plain-English reasoning the operator reads, including any pushback>",
  "patch": {
    // zero or more of the following; omit anything you are not changing
    "title": "...",
    "universe": ["SYM", ...],
    "context_tf": "...", "setup_tf": "...", "trigger_tf": "...",
    "atr_stop_multiple": <number>, "max_hold_minutes": <integer>,
    "params": { "<threshold>": <number>, ... },
    "spec_markdown": "<full replacement mechanism spec in markdown>"
  }
}
An empty patch object is a valid answer when the right move is no change."""


_NO_KEY_HELP = (
    "No Anthropic API key is configured. One-time setup on Windows: run "
    "`setx ANTHROPIC_API_KEY \"sk-ant-...\"` in a terminal (key from "
    "console.anthropic.com), then fully restart AUTO TRADE so the new environment is "
    "inherited. The key stays in your OS user environment — never in this repository."
)


def _has_credentials() -> bool:
    import os

    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def status() -> dict[str, Any]:
    """Whether the collaborator can run, without spending a request to find out."""
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return {
            "available": False,
            "reason": "The anthropic Python SDK is not installed (pip install anthropic).",
        }
    if not _has_credentials():
        return {"available": False, "reason": _NO_KEY_HELP}
    return {
        "available": True,
        "model": MODEL,
        "credentials_hint": "API key found in the environment.",
    }


def propose(draft_id: str, request: str) -> dict[str, Any]:
    """One request -> one validated proposal. Applying it is a separate, human action."""
    request = (request or "").strip()
    if not request:
        return {"ok": False, "error": "Say what you want changed or reviewed."}
    if len(request) > 4000:
        return {"ok": False, "error": "Keep the request under 4000 characters."}

    doc = store.load(draft_id)
    spec_md = store.spec_markdown(draft_id)
    catalog = next(e for e in store.engine_catalog() if e["key"] == doc["engine"])
    from tm import instruments as I

    payload = {
        "strategy_document": doc,
        "mechanism_spec_markdown": spec_md,
        "engine_parameters": catalog["params"],
        "allowed_timeframes": list(store.ALLOWED_TFS),
        "available_instruments": sorted(I.registry()),
        "operator_request": request,
    }

    try:
        import anthropic
    except ImportError:
        return {"ok": False, "error": "The anthropic SDK is not installed (pip install anthropic)."}

    if not _has_credentials():
        return {"ok": False, "error": _NO_KEY_HELP}

    try:
        client = anthropic.Anthropic()
        resp = client.with_options(timeout=120.0).messages.create(
            model=MODEL,
            max_tokens=8000,
            system=_SYSTEM,
            messages=[{"role": "user", "content": json.dumps(payload, indent=1)}],
        )
    except anthropic.AuthenticationError:
        return {"ok": False, "error": "The configured API key was rejected. " + _NO_KEY_HELP}
    except anthropic.APIConnectionError:
        return {"ok": False, "error": "Could not reach the Anthropic API (network)."}
    except anthropic.APIStatusError as e:
        return {"ok": False, "error": f"API error {e.status_code}: {e.message}"}
    except Exception as e:  # a surprise must degrade to an honest message, never a 500
        return {"ok": False, "error": f"Collaborator failed: {type(e).__name__}: {e}"}

    if resp.stop_reason == "refusal":
        return {"ok": False, "error": "The model declined this request."}

    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        out = json.loads(text)
        explanation = str(out.get("explanation", "")).strip()
        patch = out.get("patch") or {}
        if not isinstance(patch, dict):
            raise ValueError("patch is not an object")
    except (json.JSONDecodeError, ValueError) as e:
        return {
            "ok": False,
            "error": f"The model's reply was not valid JSON ({e}).",
            "raw": text[:2000],
        }

    # The proposal obeys the same rules as a human edit, before the operator ever sees Apply.
    errors = store.validate_patch(doc, patch)
    diff = _diff(doc, spec_md, patch)
    return {
        "ok": True,
        "explanation": explanation,
        "patch": patch,
        "diff": diff,
        "validation_errors": errors,
        "applicable": not errors and bool(diff),
        "model": resp.model,
        "usage": {
            "input_tokens": resp.usage.input_tokens,
            "output_tokens": resp.usage.output_tokens,
        },
    }


def _diff(doc: dict[str, Any], spec_md: str, patch: dict[str, Any]) -> list[dict[str, Any]]:
    """Old -> new per field, so the UI renders a reviewable diff rather than a blob."""
    rows: list[dict[str, Any]] = []
    for k in ("title", "universe", "context_tf", "setup_tf", "trigger_tf",
              "atr_stop_multiple", "max_hold_minutes"):
        if k in patch and patch[k] != doc.get(k):
            rows.append({"field": k, "old": doc.get(k), "new": patch[k]})
    for k, v in (patch.get("params") or {}).items():
        old = doc["params"].get(k)
        try:
            new = float(v)
        except (TypeError, ValueError):
            new = v
        if old != new:
            rows.append({"field": f"params.{k}", "old": old, "new": new})
    if "spec_markdown" in patch and str(patch["spec_markdown"]) != spec_md:
        rows.append({
            "field": "spec_markdown",
            "old": f"{len(spec_md)} chars",
            "new": f"{len(str(patch['spec_markdown']))} chars (full text shown on apply)",
        })
    return rows
