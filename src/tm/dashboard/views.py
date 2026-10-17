"""Payloads for the Trade Desk, Test Lab and Admin views.

Kept separate from ``app.py`` so the routing layer stays thin and these can be exercised from
tests and the CLI without starting a server.
"""

from __future__ import annotations

import inspect
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from tm import instruments as I
from tm.config import ledger_root, project_root, risk_config

# ---------------------------------------------------------------------------
# Live run status
# ---------------------------------------------------------------------------


def run_payload() -> dict[str, Any]:
    """The engine's live state, written to state/run.json each bar.

    Returns ``{"present": False}`` when no run has ever been started in this ledger, which the
    dashboard renders as an invitation rather than an error.
    """
    import json

    p = ledger_root() / "state" / "run.json"
    if not p.exists():
        return {
            "present": False,
            "hint": (
                "No run has been started in this ledger. "
                "python tools/simulate.py --ledger <dir> --bars 1500"
            ),
        }
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"present": False, "hint": f"run.json is unreadable: {e}"}
    d["present"] = True
    d["path"] = str(p)
    return d


# ---------------------------------------------------------------------------
# Playbooks
# ---------------------------------------------------------------------------


def playbooks_payload() -> dict[str, Any]:
    from tm.alpha import sleeves
    from tm.design import store as DS

    out = []
    for name, sl in sleeves.all_sleeves().items():
        spec = project_root() / sl.spec_path()
        out.append(
            {
                "name": name,
                "sleeve": sl.sleeve,
                "draft": False,
                "spec_path": sl.spec_path(),
                "spec_exists": spec.exists(),
                "spec_markdown": spec.read_text(encoding="utf-8") if spec.exists() else "",
                "context_tf": sl.context_tf,
                "setup_tf": sl.setup_tf,
                "trigger_tf": sl.trigger_tf,
                "universe": list(sl.universe),
                "max_hold_minutes": sl.max_hold_minutes,
                "atr_stop_multiple": sl.atr_stop_multiple,
                "autonomy": "research",
            }
        )
    # Design Center drafts are inspectable on the Trading Desk too: same pipeline, same
    # checkers, flagged as drafts so nothing mistakes one for a registered playbook.
    for doc in DS.list_drafts():
        out.append(
            {
                "name": doc["id"],
                "sleeve": f"{DS.ENGINES[doc['engine']].sleeve} (draft)",
                "draft": True,
                "spec_path": f"candidates/{doc['id']}/spec.md",
                "spec_exists": True,
                "spec_markdown": DS.spec_markdown(doc["id"]),
                "context_tf": doc["context_tf"],
                "setup_tf": doc["setup_tf"],
                "trigger_tf": doc["trigger_tf"],
                "universe": list(doc["universe"]),
                "max_hold_minutes": doc["max_hold_minutes"],
                "atr_stop_multiple": doc["atr_stop_multiple"],
                "autonomy": "draft",
            }
        )
    return {"playbooks": out, "spec_missing": sleeves.spec_missing()}


# ---------------------------------------------------------------------------
# Trade Desk: the pipeline inspector. "How are we going to trade?"
# ---------------------------------------------------------------------------


#: Warmup the feature set needs before anything is computable, plus headroom.
#: `vol_pct_rank` alone needs a 252-bar trailing window, so the CONTEXT timeframe is what
#: really sets the data requirement: a daily context frame built by resampling hourly bars
#: needs ~24x as many source bars as an hourly setup frame does.
CONTEXT_WARMUP_BARS = 700


def _bars_needed(setup_tf, ctx_tf) -> int:
    """How many setup-timeframe bars to generate so the CONTEXT frame also warms up.

    Without this an S1 inspection got 250 daily context bars from 6,000 hourly ones -- exactly
    the bare minimum -- so `trend_state` came back `unknown` on almost every bar and the context
    tier refused everything. That reads as the playbook being strict when it is actually the
    data being too short.
    """
    ratio = max(1, ctx_tf.minutes // setup_tf.minutes)
    return max(6000, CONTEXT_WARMUP_BARS * ratio)


def _bars_source_note(symbol: str, tf) -> str:
    """The provenance sidecar written by tools/fetch_free_data.py, if one exists."""
    import json as _json

    from tm.data.store import bar_path

    p = bar_path(symbol, tf).with_suffix(".meta.json")
    if p.exists():
        try:
            m = _json.loads(p.read_text(encoding="utf-8"))
            return f" · {m.get('source', 'unknown source')} — {m.get('proxy_note', '')}"
        except (OSError, _json.JSONDecodeError):
            return ""
    return ""


def _load_or_generate(symbol: str, inst, setup_tf, ctx_tf, regime: str):
    """Stored REAL bars when the store has them, labelled synthetic bars otherwise.

    Returns ``(bars, source, synthetic)``. One function so the Desk, the scan and the chart
    preview can never disagree about which data a strategy was evaluated on.
    """
    from tm.data.store import available, read_bars
    from tm.data.synthetic import Regime, SyntheticSpec, generate

    if setup_tf.value in available().get(symbol, []):
        bars = read_bars(symbol, setup_tf)
        source = (f"REAL data/bars/{symbol}/{setup_tf.value}.parquet"
                  f"{_bars_source_note(symbol, setup_tf)}")
        return bars, source, False

    n_bars = _bars_needed(setup_tf, ctx_tf)
    bars = generate(
        SyntheticSpec(
            symbol=symbol, timeframe=setup_tf, regime=Regime(regime), seed=7, n_bars=n_bars,
            start=pd.Timestamp("2024-01-02 00:00Z"), start_price=inst.indicative_price_usd,
            annual_vol=0.16,
        ),
        inst,
    )
    source = (f"SYNTHETIC ({regime}, seed 7, {n_bars:,} {setup_tf.value} bars) - no stored "
              f"bars for {symbol} {setup_tf.value}")
    return bars, source, True


def tradedesk_payload(
    playbook: str = "s2_range_fade",
    symbol: str = "MES",
    bar: int = -1,
    simulate: bool = True,
    regime: str = "mean_reverting",
) -> dict[str, Any]:
    """Run one candidate through the whole pipeline and return the trace.

    Falls back to synthetic bars when the store has none, and says so in ``data_source`` rather
    than quietly presenting generated data as market data.
    """
    from tm.alpha import sleeves
    from tm.alpha.sizing import PortfolioState
    from tm.data.store import Timeframe, resample
    from tm.features.features import at_bar, compute_frame
    from tm.governance import pipeline
    from tm.design import store as DS

    sl = DS.resolve_sleeve(playbook)
    inst = I.get(symbol)
    equity = float(risk_config()["capital"]["reference_equity_usd"])

    setup_tf = Timeframe(sl.setup_tf)
    ctx_tf = Timeframe(sl.context_tf)

    bars, source, synthetic = _load_or_generate(symbol, inst, setup_tf, ctx_tf, regime)

    setup_frame = compute_frame(bars, inst, setup_tf)
    ctx_frame = compute_frame(resample(bars, ctx_tf), inst, ctx_tf)

    n = len(setup_frame)
    idx = (n - 1) if bar < 0 else max(0, min(n - 1, bar))
    s_fs = at_bar(setup_frame, inst, setup_tf, idx)
    # Latest context bar CLOSED by this setup bar's close — selecting by open time hands the
    # decision the still-forming context bar, which is lookahead (see store.closed_context_index).
    from tm.data.store import closed_context_index

    ci = closed_context_index(ctx_frame["ts"], ctx_tf, s_fs.bar_ts, setup_tf)
    if ci < 0:
        raise ValueError(f"no closed {ctx_tf.value} context bar at or before {s_fs.bar_ts}")
    c_fs = at_bar(ctx_frame, inst, ctx_tf, ci)

    trace = pipeline.run(
        sleeve=sl, instrument=inst, context=c_fs, setup=s_fs, trigger=s_fs,
        portfolio=PortfolioState(equity=equity, free_margin=equity * 0.25),
        simulate=simulate,
    )
    tk = trace.ticket

    return {
        "playbook": playbook,
        "symbol": symbol,
        "bar_index": idx,
        "n_bars": n,
        "bar_ts": s_fs.bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "context_bar_ts": c_fs.bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_source": source,
        "is_synthetic": synthetic,
        "simulate": simulate,
        "timeframes": {
            "context": ctx_tf.value, "setup": setup_tf.value, "trigger": setup_tf.value,
        },
        "action": trace.action.value,
        "s2": trace.s2.value,
        "probability": trace.probability,
        "explain": trace.explain(),
        "stopped_at": trace.stopped_at.order if trace.stopped_at else None,
        "side": trace.signal.side if trace.signal else None,
        "stages": [
            {
                "order": s.order, "key": s.key, "title": s.title, "status": s.status.value,
                "headline": s.headline, "detail": list(s.detail), "gates": list(s.gate_names),
            }
            for s in trace.stages
        ],
        "conditions": [
            {
                "name": c.name, "tier": c.tier.value, "feature": c.feature_id, "op": c.op,
                "threshold": c.threshold_text, "observed": c.observed_text, "passed": c.passed,
                "provenance": c.provenance, "rationale": c.rationale,
            }
            for c in (trace.signal.conditions if trace.signal else [])
        ],
        "assumptions": [
            {"text": a.text, "tag": str(a.tag), "provenance": a.provenance,
             "load_bearing": a.load_bearing, "blocks": a.blocks}
            for a in trace.assumptions
        ],
        "ticket": (
            {
                "side": tk.side, "entry_type": tk.entry_type, "entry_price": tk.entry_price,
                "size": tk.size, "size_raw": tk.size_computed_raw,
                "stop_price": tk.stop_price, "target_price": tk.target_price,
                "trail_rule": tk.trail_rule,
                "time_stop_utc": tk.time_stop_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                if tk.time_stop_utc else None,
                "max_hold_minutes": tk.max_hold_minutes,
                "falsifier_observable": tk.falsifier_observable,
                "falsifier_level": tk.falsifier_level,
                "risk_currency": tk.risk_currency, "risk_pct": tk.risk_pct_portfolio,
                "tif": tk.tif, "contract_month": tk.contract_month,
                "modelled_cost": tk.modelled_cost_currency,
                "edge_to_cost": tk.edge_to_cost_ratio,
            }
            if tk else None
        ),
        "sizing": (
            {
                "size": trace.sizing.size, "raw_size": trace.sizing.raw_size,
                "risk_currency": trace.sizing.risk_currency,
                "risk_pct": trace.sizing.risk_pct_portfolio,
                "risk_per_contract": trace.sizing.risk_per_contract,
                "stop_distance": trace.sizing.stop_distance,
                "vol_scalar": trace.sizing.vol_scalar,
                "kelly_scalar": trace.sizing.kelly_scalar,
                "notional": trace.sizing.notional,
                "rejections": [r.value for r in trace.sizing.rejections],
                "explain": trace.sizing.explain(),
            }
            if trace.sizing else None
        ),
        "checks": (
            {
                "verdict": trace.check_suite.verdict.value,
                "transmits": trace.check_suite.transmits,
                "checks_run": trace.check_suite.checks_run,
                "summary": trace.check_suite.summary(),
                "findings": [
                    {
                        "rule": f.rule, "checker": f.checker, "severity": f.severity.value,
                        "field": f.field, "message": f.message,
                        "observed": str(f.observed) if f.observed is not None else None,
                        "required": str(f.required) if f.required is not None else None,
                    }
                    for f in trace.check_suite.all_findings()
                ],
            }
            if trace.check_suite else None
        ),
        "features": {
            "context": {
                k: (v if isinstance(v, str) else round(float(v), 6))
                for k, v in sorted(c_fs.values.items())
            },
            "setup": {
                k: (v if isinstance(v, str) else round(float(v), 6))
                for k, v in sorted(s_fs.values.items())
            },
        },
    }


def scan_payload(playbook: str, symbol: str, simulate: bool, regime: str, limit: int = 400) -> dict[str, Any]:
    """Where does the pipeline stop, across many bars?

    The single most useful diagnostic there is: a histogram of stop-stages tells you whether a
    playbook is being refused by its own conditions, by the gate panel, or by sizing - and those
    three mean completely different things.
    """
    from tm.alpha import sleeves
    from tm.alpha.sizing import PortfolioState
    from tm.data.store import Timeframe, resample
    from tm.features.features import at_bar, compute_frame
    from tm.governance import pipeline
    from tm.design import store as DS

    sl = DS.resolve_sleeve(playbook)
    inst = I.get(symbol)
    equity = float(risk_config()["capital"]["reference_equity_usd"])
    setup_tf, ctx_tf = Timeframe(sl.setup_tf), Timeframe(sl.context_tf)

    bars, source, synthetic = _load_or_generate(symbol, inst, setup_tf, ctx_tf, regime)
    sf = compute_frame(bars, inst, setup_tf)
    cf = compute_frame(resample(bars, ctx_tf), inst, ctx_tf)
    pf = PortfolioState(equity=equity, free_margin=equity * 0.25)

    from tm.governance.pipeline import STAGE_PLAN

    counts = {t: 0 for _, t in STAGE_PLAN}
    counts["reached the end"] = 0
    gate_counts: dict[str, int] = {}
    traded = 0
    evaluated = 0
    # Start past the context frame's warmup, not merely past the setup frame's.
    warmup = max(320, int(ctx_tf.minutes / setup_tf.minutes) * 300)
    step = max(1, (len(sf) - warmup) // limit)

    from tm.data.store import closed_context_indices

    # Latest CLOSED context bar per setup bar, vectorised once (lookahead fix: see
    # store.closed_context_indices).
    cis = closed_context_indices(cf["ts"], ctx_tf, sf["ts"], setup_tf)

    for i in range(warmup, len(sf), step):
        s_fs = at_bar(sf, inst, setup_tf, i)
        ci = int(cis[i])
        if ci < 0:
            continue
        tr = pipeline.run(
            sleeve=sl, instrument=inst, context=at_bar(cf, inst, ctx_tf, ci),
            setup=s_fs, trigger=s_fs, portfolio=pf, simulate=simulate,
        )
        evaluated += 1
        st = tr.stopped_at
        counts[st.title if st else "reached the end"] += 1
        if tr.traded:
            traded += 1
        for g in tr.gate_names().split(";"):
            if g:
                gate_counts[g] = gate_counts.get(g, 0) + 1

    return {
        "playbook": playbook, "symbol": symbol, "regime": regime, "simulate": simulate,
        "data_source": source, "synthetic": synthetic,
        "evaluated": evaluated, "traded": traded,
        "stop_stages": [{"stage": k, "count": v} for k, v in counts.items() if v],
        "gates": [
            {"gate": k, "count": v}
            for k, v in sorted(gate_counts.items(), key=lambda kv: -kv[1])
        ],
        "hit_rate": (traded / evaluated) if evaluated else 0.0,
    }


# ---------------------------------------------------------------------------
# Test Lab
# ---------------------------------------------------------------------------

#: Test groups, each runnable on its own so a failure is attributable.
TEST_GROUPS: tuple[tuple[str, str, str], ...] = (
    ("unit", "tests/unit", "Config, registry, calendars, store, ledger, throttle, scoring"),
    ("negative", "tests/negative", "Tests asserting that sizing and the checkers REFUSE"),
    ("golden", "tests/golden", "Byte-identical determinism, incl. cross-process and no-lookahead"),
)


def test_lab_payload() -> dict[str, Any]:
    """What can be run, and what each thing proves. Does not run anything."""
    root = project_root()
    groups = []
    for key, path, desc in TEST_GROUPS:
        d = root / path
        files = sorted(p.name for p in d.glob("test_*.py")) if d.is_dir() else []
        groups.append({"key": key, "path": path, "description": desc, "files": files})

    return {
        "groups": groups,
        "actions": [
            {
                "key": "pytest",
                "label": "Software regression suite",
                "detail": (
                    "Every unit, negative and golden test. Proves the code does what it says, "
                    "including that the checkers refuse what they must and that features are "
                    "byte-identical across processes."
                ),
                "duration_hint": "about 30 seconds",
            },
            {
                "key": "validator",
                "label": "Validate the validator",
                "detail": (
                    "Runs the validation harness against a panel of pure noise and a panel with "
                    "one planted edge. The noise must be REJECTED and the edge ACCEPTED at the "
                    "pre-registered thresholds. A harness that cannot detect a known-fake edge "
                    "cannot be trusted on a real one."
                ),
                "duration_hint": "about 20 seconds",
            },
            {
                "key": "universe",
                "label": "Universe reachability audit",
                "detail": (
                    "Which instruments can hold one position at the current risk budget, per "
                    "sleeve. Trend stops on daily ATR and needs about 5x the equity that mean "
                    "reversion needs on the same instrument."
                ),
                "duration_hint": "instant",
            },
            {
                "key": "replay",
                "label": "Pipeline stop-stage scan",
                "detail": (
                    "Runs many bars through the pipeline and reports WHERE it stopped. A "
                    "playbook refused by its own conditions, by the gate panel, or by sizing "
                    "are three completely different problems."
                ),
                "duration_hint": "about 15 seconds",
            },
        ],
        "not_runnable": [
            {
                "key": "backtest",
                "label": "Backtest a playbook",
                "reason": (
                    "The backtest engine is not built. Until it is, no playbook can be "
                    "validated and no autonomy can be granted to anything."
                ),
            },
            {
                "key": "paper",
                "label": "Paper round trip",
                "reason": (
                    "No broker connection. ib_async is not installed and no contract spec has "
                    "been verified."
                ),
            },
        ],
    }


def run_test_action(key: str) -> dict[str, Any]:
    """Run one Test Lab action as a subprocess and capture its output.

    A subprocess rather than an in-process call, deliberately: a test run that imports the same
    modules the server is holding could pass because of warm state, and the point of a test is
    that it reproduces from cold.
    """
    root = project_root()
    env_note = ""
    if key == "pytest":
        cmd = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"]
    elif key == "validator":
        cmd = [sys.executable, "tools/validate.py", "--self-test", "--panels", "3"]
    elif key == "universe":
        cmd = [sys.executable, "tools/universe_audit.py", "--by-sleeve"]
    elif key == "replay":
        cmd = [sys.executable, "-c", _REPLAY_SNIPPET]
        env_note = "pipeline stop-stage scan over synthetic bars"
    else:
        raise KeyError(f"unknown test action {key!r}")

    try:
        proc = subprocess.run(
            cmd, cwd=root, capture_output=True, text=True, timeout=600, check=False
        )
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr.strip() else "")
        return {
            "key": key,
            "command": " ".join(Path(c).name if c == sys.executable else c for c in cmd[:4]),
            "exit_code": proc.returncode,
            "passed": proc.returncode == 0,
            "output": out[-20000:],
            "note": env_note,
        }
    except subprocess.TimeoutExpired:
        return {
            "key": key, "command": " ".join(cmd[:3]), "exit_code": -1, "passed": False,
            "output": "timed out after 600s", "note": env_note,
        }


_REPLAY_SNIPPET = (
    "import sys; sys.path.insert(0, 'src')\n"
    "from tm.dashboard.views import scan_payload\n"
    "for pb, sym, reg in (('s2_range_fade','MES','mean_reverting'),"
    "('s1_trend_follow','BTI','trending')):\n"
    "    r = scan_payload(pb, sym, True, reg, limit=200)\n"
    "    print(f\"{pb} on {sym} ({reg}): {r['evaluated']} bars evaluated, \"\n"
    "          f\"{r['traded']} would trade ({r['hit_rate']:.1%})\")\n"
    "    for s in r['stop_stages']:\n"
    "        print(f\"    stopped at {s['stage']:30s} {s['count']:5d}\")\n"
    "    for g in r['gates'][:5]:\n"
    "        print(f\"      gate {g['gate']:34s} {g['count']:5d}\")\n"
    "    print()\n"
)


# ---------------------------------------------------------------------------
# Application shell: environment, entry permission, service states, deadlines.
# AUTO_TRADE_SPEC sections 4.1, 4.2 and 13. Everything here is computed
# server-side; the environment badge is never a UI toggle.
# ---------------------------------------------------------------------------


def _friday_boundary() -> dict[str, Any]:
    """The proposed Friday exit-only boundary: 00:00 Friday, America/Denver.

    PROPOSED and UNCONFIRMED, per spec section 3. The civil-time boundary is a live
    configuration gate; until the operator confirms it, this is display material only and the
    exit-only window it implies is advisory. The weekend interval (Friday 00:00 through Sunday)
    is treated as inside the proposed window because the spec forbids automatic Sunday resume
    until the week boundary is confirmed.
    """
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("America/Denver")
    now = datetime.now(tz)
    in_window = now.weekday() >= 4  # Fri, Sat, Sun under the proposed policy
    days_ahead = (4 - now.weekday()) % 7
    boundary = (now + timedelta(days=days_ahead)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if boundary <= now:
        boundary += timedelta(days=7)
    return {
        "label": "Friday exit-only boundary",
        "policy": "00:00 Friday, America/Denver",
        "confirmed": False,
        "in_window": in_window,
        "next_boundary_local": boundary.strftime("%Y-%m-%d %H:%M %Z"),
        "next_boundary_utc": boundary.astimezone(ZoneInfo("UTC")).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "note": (
            "Proposed, unconfirmed (readiness item). Entry permission is already BLOCKED for "
            "harder reasons; this banner is scheduling context, not the active gate."
        ),
    }


#: The socket probe can take its full 1.5s timeout when nothing listens. Cached briefly so the
#: operations strip does not add that to every state fetch; staleness is bounded and visible
#: (snapshot age is in the footer).
_PROBE_CACHE: dict[str, Any] = {"t": 0.0, "broker": None, "ok": False, "conn": None}
_PROBE_TTL_SEC = 10.0


def _broker_probe_cached(CX) -> tuple[dict[str, Any], bool, dict[str, Any] | None]:
    import time

    now = time.monotonic()
    if _PROBE_CACHE["broker"] is not None and now - _PROBE_CACHE["t"] < _PROBE_TTL_SEC:
        return _PROBE_CACHE["broker"], _PROBE_CACHE["ok"], _PROBE_CACHE["conn"]
    try:
        st = CX.status()
        broker = {"state": "ok" if st.socket_open else "down", "detail": st.probe_detail}
        # Compact connection summary for the Command Center card; the full table stays in
        # System Operations. Same probe, no extra cost.
        conn = {
            "headline": st.headline(),
            "socket_open": st.socket_open,
            "host": st.config.host,
            "port": st.config.port,
            "mode_configured": st.config.mode.value,
            "mode_inferred_from_port": st.config.inferred_mode().value,
            "mode_mismatch": st.config.mode.value != st.config.inferred_mode().value,
            "readonly": st.config.readonly,
            "gateway": st.config.gateway.value,
            "ib_async_installed": st.ib_async_installed,
            "warnings": list(st.warnings),
        }
        ok = st.socket_open
    except Exception as e:  # defensive: the strip must still render
        broker, conn, ok = {"state": "unknown", "detail": f"probe failed: {e}"}, None, False
    _PROBE_CACHE.update(t=now, broker=broker, ok=ok, conn=conn)
    return broker, ok, conn


def shell_payload() -> dict[str, Any]:
    """Header, operations strip and footer state.

    The environment is DEMO because no order-transmission code path exists anywhere in the
    repository — the strongest form of the spec's requirement that DEMO be technically
    incapable of transmitting a broker order. It becomes PAPER/LIVE only when an execution
    adapter exists and is explicitly configured, never from a viewing toggle.
    """
    from tm.exec import connection as CX

    reg = I.registry()
    n_verified = sum(1 for i in reg.values() if i.spec_verified)
    broker, broker_ok, conn = _broker_probe_cached(CX)

    entry_reasons: list[str] = []
    if n_verified < len(reg):
        entry_reasons.append(
            f"contract specs unverified ({len(reg) - n_verified} of {len(reg)})"
        )
    if not broker_ok:
        entry_reasons.append("no broker session")
    entry_reasons.append("no strategy holds an approved deployment")

    run = run_payload()
    engine_running = bool(run.get("present")) and not run.get("finished") and not run.get("halted")

    # The strip's Claude lamp reflects what actually exists: the design collaborator (Step 7)
    # when a key is configured. The runtime trading agent remains unintegrated either way and
    # the detail keeps saying so — a green lamp here never implies AI can trade.
    from tm.design import ai as design_ai

    ai_st = design_ai.status()
    claude_service = (
        {
            "state": "ok",
            "detail": (
                f"Design collaborator ready ({ai_st.get('model', 'claude')}). Runtime trading "
                f"agent not integrated — AI proposes draft edits and interprets sweeps only."
            ),
        }
        if ai_st.get("available")
        else {
            "state": "unconfigured",
            "detail": "No API key for the design collaborator; runtime agent not integrated.",
        }
    )

    return {
        "product": "FREEDONIA",
        "environment": "DEMO",
        "environment_reason": (
            "No order-transmission code path exists. PAPER/LIVE require an execution adapter "
            "and explicit configuration; the badge is computed server-side, never a UI toggle."
        ),
        "account_alias": ledger_root().name or "local ledger",
        "connection": conn,
        "approvals_pending": 0,
        "approvals_note": "Approval registry not built (Phase 3). None pending.",
        "services": {
            "broker": broker,
            "market_data": {
                "state": "unconfigured",
                "detail": "No live data entitlement. Stored/synthetic bars only, labelled as such.",
            },
            "execution": {
                "state": "absent",
                "detail": "No execution coordinator exists. DEMO cannot transmit an order.",
            },
            "risk": {
                "state": "ok",
                "detail": "Deterministic checkers and sizing gates active in-process.",
            },
            "claude": claude_service,
            "engine": {
                "state": "running" if engine_running else "idle",
                "detail": "Simulated engine loop." if engine_running else "No simulation running.",
            },
        },
        "entry_mode": {
            "state": "BLOCKED",
            "reasons": entry_reasons,
        },
        "friday": _friday_boundary(),
        "version": "phase1-auto-trade",
    }


# ---------------------------------------------------------------------------
# Production Readiness. AUTO_TRADE_SPEC section 3: the decisions that must not
# be silently invented. States are distinct on purpose: unknown, unconfigured,
# unverified, failed and conflict are different things, and none means approved.
# ---------------------------------------------------------------------------


def readiness_payload() -> dict[str, Any]:
    from tm.exec import connection as CX

    reg = I.registry()
    n_verified = sum(1 for i in reg.values() if i.spec_verified)

    items: list[dict[str, Any]] = [
        {
            "key": "friday_boundary",
            "label": "Friday exit-only boundary",
            "state": "proposed",
            "value": "00:00 Friday, America/Denver",
            "detail": (
                "Displayed per spec; requires explicit confirmation of the civil-time boundary. "
                "The exchange trade date is not an accepted substitute."
            ),
            "blocks": "Automated schedule enforcement",
        },
        {
            "key": "weekly_flatten",
            "label": "Weekly flatten deadline",
            "state": "proposed",
            "value": "60 min before each instrument's final weekly session close",
            "detail": (
                "Buffer unconfirmed. Holidays, early closes, expiries and broker restrictions "
                "must be evaluated per contract calendar, not assumed from an ordinary Friday."
            ),
            "blocks": "Weekend shutdown automation",
        },
        {
            "key": "weekly_restart",
            "label": "Weekly restart",
            "state": "unconfigured",
            "value": "No new exposure Saturday or Sunday (prototype policy)",
            "detail": (
                "Whether Sunday evening counts as the following trading week is unresolved. "
                "No automatic Sunday resume until it is."
            ),
            "blocks": "Automatic week-start entries",
        },
        {
            "key": "capital_accounting",
            "label": "Capital accounting",
            "state": "conflict",
            "value": "Spec R13: 5% pool / 95% reserve vs mandate: 25% deployment / 75% reserve",
            "detail": (
                "Recorded as doctrine conflict C4. The mandate stands unchanged until the "
                "operator defines which capital measure each percentage constrains and records "
                "a dated doctrine entry (H12). No daily reset or growth rule may restore losses "
                "from reserve."
            ),
            "blocks": "Live capital configuration",
        },
        {
            "key": "universe_emphasis",
            "label": "Instrument universe emphasis",
            "state": "conflict",
            "value": "Spec R09 commodities/indexes vs existing crypto/FX trend scope",
            "detail": (
                "Recorded as doctrine conflict C5. Eligibility stays per-contract and "
                "data-driven; no instrument is eligible by asset class."
            ),
            "blocks": "Sleeve scoping decisions",
        },
        {
            "key": "risk_objective",
            "label": "Risk objective and operating envelope",
            "state": "unconfigured",
            "value": "Not proposed yet",
            "detail": (
                "AI proposes a documented objective with validation evidence (Phase 3+); the "
                "operator accepts it with deployment. Unset thresholds block live risk-taking."
            ),
            "blocks": "Live risk-taking",
        },
        {
            "key": "contract_specs",
            "label": "Contract specifications",
            "state": "unverified" if n_verified < len(reg) else "ok",
            "value": f"{n_verified} of {len(reg)} verified against IBKR",
            "detail": (
                "Every spec in config/instruments.csv is a baseline typed from documentation, "
                "not an authority. Reconcile against reqContractDetails."
            ),
            "blocks": "All trading (hard gate)",
        },
        {
            "key": "historical_data",
            "label": "Five-year historical coverage",
            "state": "unconfigured",
            "value": "No external historical provider",
            "detail": (
                "IBKR's API does not supply expired futures data older than ~2 years from "
                "expiration, so it cannot be the five-year archive. Provider, entitlement and "
                "spending ceiling are unapproved; nothing is purchased during implementation."
            ),
            "blocks": "Five-year validation evidence (spec section 10)",
        },
        {
            "key": "email_alerts",
            "label": "Critical email alerts",
            "state": "unconfigured",
            "value": "No recipient, provider or credentials",
            "detail": (
                "Adapter is a build task; delivery configuration is a setup task. Email is "
                "never the risk-control mechanism. Nothing sends during implementation."
            ),
            "blocks": "External alerting",
        },
        {
            "key": "account_scope",
            "label": "Account scope",
            "state": "unconfigured",
            "value": "No IBKR account selected",
            "detail": (
                "The exact account, and authority over external/manual holdings relevant to "
                "the no-weekend rule, must be confirmed. Unrelated holdings are never adopted "
                "silently."
            ),
            "blocks": "Any broker session",
        },
        {
            "key": "protection_manager",
            "label": "Independent protection manager",
            "state": "absent",
            "value": "Not built (watchdog module pending)",
            "detail": (
                "Open positions require independently maintained protective exits if the AI "
                "layer dies. Until built, no position may exist, which the entry gates already "
                "enforce."
            ),
            "blocks": "Any open position",
        },
        {
            "key": "packaging",
            "label": "Application packaging",
            "state": "ok",
            "value": "Local browser terminal, loopback-only, token-authenticated",
            "detail": (
                "Per ADR-1 the working stack is preserved. A native wrapper is an architecture "
                "decision after audit, not a rewrite trigger."
            ),
            "blocks": "Nothing",
        },
    ]

    try:
        st = CX.status()
        preconditions = [
            {"key": p.key, "label": p.label, "satisfied": p.satisfied, "detail": p.detail}
            for p in st.preconditions
        ]
    except Exception:  # pragma: no cover
        preconditions = []

    n_open = sum(1 for i in items if i["state"] != "ok")
    return {
        "items": items,
        "n_open": n_open,
        "n_total": len(items),
        "preconditions": preconditions,
        "summary": (
            f"{n_open} of {len(items)} readiness items unresolved. Research, test fixtures, "
            "read-only integration and interface work proceed regardless; the affected live "
            "functionality stays blocked."
        ),
    }


# ---------------------------------------------------------------------------
# Admin and connections
# ---------------------------------------------------------------------------


def admin_payload() -> dict[str, Any]:
    from tm.exec import connection as CX

    st = CX.status()
    cfg = risk_config()
    reg = I.registry()

    return {
        "connection": {
            "headline": st.headline(),
            "config_exists": st.config_exists,
            "config_path": str(CX.config_path()),
            "host": st.config.host,
            "port": st.config.port,
            "client_id": st.config.client_id,
            "mode_configured": st.config.mode.value,
            "mode_inferred_from_port": st.config.inferred_mode().value,
            "gateway": st.config.gateway.value,
            "readonly": st.config.readonly,
            "use_ibc": st.config.use_ibc,
            "socket_open": st.socket_open,
            "probe_detail": st.probe_detail,
            "ib_async_installed": st.ib_async_installed,
            "in_nightly_reset": st.in_nightly_reset,
            "nightly_reset_window_et": (
                f"{st.config.nightly_reset_start_et}-{st.config.nightly_reset_end_et}"
            ),
            "warnings": list(st.warnings),
            "standard_ports": {
                f"{g.value}/{m.value}": p for (g, m), p in CX.STANDARD_PORTS.items()
            },
        },
        "preconditions": [
            {"key": p.key, "label": p.label, "satisfied": p.satisfied, "detail": p.detail}
            for p in st.preconditions
        ],
        "can_transmit": st.can_transmit,
        "mandate": {
            "path": "config/risk.yml",
            "hash": cfg.content_hash,
            "yaml": (project_root() / "config/risk.yml").read_text(encoding="utf-8"),
            "change_requires": (
                "A dated entry in CLAUDE.md section 6 naming what it supersedes, plus a trial "
                "counter increment for every affected playbook (hard rule H12). This view is "
                "deliberately read-only: a mandate that can be edited from a dashboard is not "
                "a mandate."
            ),
        },
        "instruments": [
            {
                "symbol": s, "cluster": i.cluster, "sec_type": i.sec_type,
                "exchange": i.exchange, "status": i.status.value,
                "spec_verified": i.spec_verified, "tick_size": i.tick_size,
                "tick_value": i.tick_value, "multiplier": i.multiplier,
                "typical_spread_ticks": i.typical_spread_ticks,
                "commission_per_side": i.commission_per_side_usd,
                "session": i.session.value, "native_stops": i.has_native_stops,
                "implausible": i.spec_implausible(),
            }
            for s, i in reg.items()
        ],
        "hard_rules": hard_rules_status(),
        "ledger_root": str(ledger_root()),
        "project_root": str(project_root()),
    }


#: Hard rules and their one-line descriptions. The *enforcement* column is derived from the
#: checker source rather than stated here, so the doctrine's claim cannot drift from reality.
HARD_RULES: dict[str, str] = {
    "H1": "Load-bearing CONVENTION or MODEL-DEFAULT means no trade, no weighing",
    "H2": "No order transmits without all four exit parts",
    "H3": "A no-trade ruling may never carry an order",
    "H4": "Size equals the computed value; never rounded up",
    "H5": "Zero computed size is a logged no-trade, never a floor of one",
    "H6": "A fired gate produces no order and a logged row naming it",
    "H7": "Two vendors disagreeing on a series means no trade",
    "H8": "Seats never estimate a number from a chart",
    "H9": "A contaminated verifier brief is refused, not warned",
    "H10": "A blind no-trade is never reversed by learning the others agree",
    "H11": "A falsifier names an observable and a time",
    "H12": "Every parameter change is a new trial and raises the DSR bar",
    "H13": "Any risk-budget breach means no trade",
    "H14": "No crypto spot position without a watchdog stop record",
    "H15": "Edge must be at least 2x modelled round-trip cost",
}


def hard_rules_status() -> list[dict[str, Any]]:
    """Which hard rules have an enforcing checker, read from the checker source itself.

    Derived rather than hand-listed so the doctrine's claim about what is enforced cannot drift
    from what the code actually does.

    Uses ``importlib.import_module`` rather than ``import tm.checkers.check_decision as m``.
    That matters: ``tm/checkers/__init__.py`` re-exports ``check_decision`` the *function*, which
    shadows the submodule attribute of the same name, so the plain import binds the function and
    ``inspect.getsource`` returns its two-line wrapper. The first version of this panel did
    exactly that and reported every rule as unenforced - a panel that lies about the safety
    layer being off is worse than no panel.
    """
    import importlib

    sources = {
        name: inspect.getsource(importlib.import_module(mod))
        for name, mod in (
            ("check_gates", "tm.checkers.check_gates"),
            ("check_brief", "tm.checkers.check_brief"),
            ("check_thesis", "tm.checkers.check_thesis"),
            ("check_ticket", "tm.checkers.check_ticket"),
            ("check_decision", "tm.checkers.check_decision"),
            ("trials.py", "tm.validate.trials"),
        )
    }
    # Guard the failure mode above: a "source" short enough to be a wrapper is not a module.
    for name, src in sources.items():
        if len(src) < 2000:
            raise RuntimeError(
                f"hard_rules_status read only {len(src)} characters for {name}; that is a "
                f"function wrapper, not a module. The enforcement table would be wrong."
            )

    out = []
    for rule, desc in HARD_RULES.items():
        enforcing = [n for n, src in sources.items() if f'rule="{rule}"' in src]
        if rule == "H12" and not enforcing:
            # trials.py enforces by construction (every record() call is the increment) rather
            # than by emitting a finding, so it has no rule= marker to find.
            enforcing = ["trials.py"]
        out.append(
            {
                "rule": rule, "description": desc,
                "enforced_by": enforcing, "enforced": bool(enforcing),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Design Center: create, edit, test and AI-assist draft strategies.
# ---------------------------------------------------------------------------


def design_payload() -> dict[str, Any]:
    from tm.design import ai as design_ai
    from tm.design import store as DS

    reg = I.registry()
    drafts = []
    for doc in DS.list_drafts():
        drafts.append({**doc, "spec_markdown": DS.spec_markdown(doc["id"])})
    return {
        "engines": DS.engine_catalog(),
        "templates": DS.template_catalog(),
        "drafts": drafts,
        "allowed_tfs": list(DS.ALLOWED_TFS),
        "instruments": [
            {"symbol": s, "cluster": i.cluster, "spec_verified": i.spec_verified}
            for s, i in reg.items()
        ],
        "ai": design_ai.status(),
    }


def design_create(title: str = "", engine: str = "", template: str = "") -> dict[str, Any]:
    from tm.design import store as DS

    doc = DS.create_from_template(template) if template else DS.create(title, engine)
    return {**doc, "spec_markdown": DS.spec_markdown(doc["id"])}


#: Engines whose natural synthetic diagnostic regime is trending rather than mean-reverting.
_TREND_ENGINES = ("trend_follow", "donchian_breakout", "macd_trend")


def design_save(draft_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    from tm.design import store as DS

    doc = DS.save(draft_id, patch)
    return {**doc, "spec_markdown": DS.spec_markdown(doc["id"])}


def design_archive(draft_id: str) -> dict[str, Any]:
    from tm.design import store as DS

    return {"archived_to": DS.archive(draft_id)}


def design_delete(draft_id: str) -> dict[str, Any]:
    from tm.design import store as DS

    return {"deleted": DS.delete(draft_id)}


def design_export(draft_id: str) -> tuple[str, str]:
    """(filename, text) for the portable strategy file."""
    from tm.design import store as DS

    return f"{DS._safe_id(draft_id)}.strategy.json", DS.export_text(draft_id)


def design_import(text: str) -> dict[str, Any]:
    from tm.design import store as DS

    doc = DS.import_text(text)
    return {**doc, "spec_markdown": DS.spec_markdown(doc["id"])}


def design_test(draft_id: str, symbol: str = "", regime: str = "") -> dict[str, Any]:
    """Stop-stage scan for a draft: where does the pipeline refuse it, and how often would it
    fire? A diagnostic on synthetic bars — labelled that way, never promotion evidence."""
    from tm.design import store as DS

    doc = DS.load(draft_id)
    regime = regime or ("trending" if doc["engine"] in _TREND_ENGINES else "mean_reverting")
    symbol = symbol or doc["universe"][0]
    if symbol not in doc["universe"]:
        raise ValueError(f"{symbol} is not in this strategy's universe")
    out = scan_payload(draft_id, symbol, True, regime, limit=250)
    kind = "Diagnostic on REAL stored bars" if not out["synthetic"] else "Synthetic-bar diagnostic"
    out["note"] = (
        f"{kind} ({out['data_source']}). It shows which stage refuses the strategy and how "
        "often it would fire — not whether it makes money. Promotion evidence comes from "
        "Module 10."
    )
    return out


def design_simulate(draft_id: str, bars: int = 1200, regime: str = "") -> dict[str, Any]:
    """Run the real engine loop on the draft in an isolated scratch ledger and summarise.

    A subprocess, like the Test Lab actions, so nothing passes on warm state. The scratch
    ledger lives inside the draft's own folder: its decisions and trials never touch the real
    ledger, and re-running replaces it.
    """
    import json

    from tm.design import store as DS

    doc = DS.load(draft_id)
    regime = regime or ("trending" if doc["engine"] in _TREND_ENGINES else "regime_switching")
    bars = max(200, min(int(bars), 6000))
    root = project_root()
    sim_dir = root / "candidates" / doc["id"] / "sim"

    cmd = [
        sys.executable, "tools/simulate.py",
        "--ledger", str(sim_dir), "--playbook", doc["id"],
        "--bars", str(bars), "--regime", regime, "--reset",
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=root, capture_output=True, text=True, timeout=600, check=False
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "simulation timed out after 600s"}

    run_file = sim_dir / "state" / "run.json"
    if proc.returncode != 0 or not run_file.exists():
        tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-3000:]
        return {"ok": False, "error": f"simulation failed (exit {proc.returncode})", "output": tail}

    run = json.loads(run_file.read_text(encoding="utf-8"))
    return {
        "ok": True,
        "note": (
            "Synthetic-bar simulation through the real engine, broker model and checkers, in an "
            "isolated scratch ledger. A result here is machinery evidence, not alpha evidence."
        ),
        "regime": regime,
        "bars": run.get("bars_processed"),
        "decisions": run.get("decisions"),
        "trades": run.get("trades"),
        "halted": run.get("halted"),
        "halt_reason": run.get("halt_reason"),
        "broker": run.get("broker") or {},
        "ledger": str(sim_dir),
    }


def design_preview(name: str, symbol: str = "", regime: str = "") -> dict[str, Any]:
    """Chart data for a strategy: synthetic bars, the indicator series its engine actually
    reads, and markers where its signal would fire (pre-gate).

    This is the studio package's chart-first slice at the P1 (synthetic) level: candles, the
    engine's own overlays (e.g. the prior-window Donchian levels a breakout is tested against),
    an indicator pane, and signal markers — all from the same deterministic feature frames the
    pipeline reads, never a renderer's private recalculation. Everything is labelled synthetic;
    nothing here is promotion evidence.
    """
    from tm.alpha.sleeves.donchian_breakout import DonchianBreakout
    from tm.alpha.sleeves.macd_trend import MacdTrend
    from tm.alpha.sleeves.range_fade import RangeFade
    from tm.alpha.sleeves.rsi_reversion import RsiReversion
    from tm.alpha.sleeves.trend_follow import TrendFollow
    from tm.data.store import Timeframe, closed_context_indices, resample
    from tm.features.features import at_bar, compute_frame
    from tm.design import store as DS

    sl = DS.resolve_sleeve(name)
    symbol = symbol or (sl.universe[0] if sl.universe else "MES")
    if sl.universe and symbol not in sl.universe:
        raise ValueError(f"{symbol} is not in this strategy's universe")
    inst = I.get(symbol)
    is_trend = isinstance(sl, (TrendFollow, DonchianBreakout, MacdTrend))
    regime = regime or ("trending" if is_trend else "mean_reverting")

    setup_tf, ctx_tf = Timeframe(sl.setup_tf), Timeframe(sl.context_tf)
    bars, source, synthetic = _load_or_generate(symbol, inst, setup_tf, ctx_tf, regime)
    sf = compute_frame(bars, inst, setup_tf)
    cf = compute_frame(resample(bars, ctx_tf), inst, ctx_tf)
    cis = closed_context_indices(cf["ts"], ctx_tf, sf["ts"], setup_tf)

    # The displayed window: the most recent slice past both frames' warmup.
    warmup = max(320, int(ctx_tf.minutes / setup_tf.minutes) * 300)
    show = 320
    start = max(warmup, len(sf) - show)

    # Which series this engine actually reads, so the chart shows the strategy's own anatomy
    # rather than a generic indicator soup.
    if isinstance(sl, DonchianBreakout):
        overlay_ids = ["ema_trend", "donchian_upper_prev", "donchian_lower_prev"]
        pane_ids, pane_label = ["atr_14"], "ATR(14) — stop/trail basis"
    elif isinstance(sl, MacdTrend):
        overlay_ids = ["ema_trend"]
        pane_ids, pane_label = ["macd", "macd_signal", "macd_hist"], "MACD 12/26/9 (15m)"
    elif isinstance(sl, RsiReversion):
        overlay_ids = ["anchor_ewma"]
        pane_ids, pane_label = ["rsi_14"], "Wilder RSI(14)"
    elif isinstance(sl, TrendFollow):
        overlay_ids = ["ema_fast", "ema_slow"]
        pane_ids, pane_label = ["tsmom_vol_scaled"], "Vol-scaled momentum"
    elif isinstance(sl, RangeFade):
        overlay_ids = ["anchor_ewma"]
        pane_ids, pane_label = ["dev_atr"], "Deviation from anchor (ATR)"
    else:
        overlay_ids, pane_ids, pane_label = ["ema_slow"], ["atr_14"], "ATR(14)"

    def _f(v: Any) -> float | None:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return None if f != f or f in (float("inf"), float("-inf")) else round(f, 6)

    window = bars.iloc[start:].reset_index(drop=True)
    sfw = sf.iloc[start:].reset_index(drop=True)
    out_bars = [
        {
            "ts": pd.Timestamp(r["ts"]).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "o": _f(r["open"]), "h": _f(r["high"]), "l": _f(r["low"]), "c": _f(r["close"]),
        }
        for _, r in window.iterrows()
    ]
    overlays = [
        {"id": fid, "values": [_f(v) for v in sfw[fid]]}
        for fid in overlay_ids if fid in sfw.columns
    ]
    pane = {
        "label": pane_label,
        "series": [
            {"id": fid, "values": [_f(v) for v in sfw[fid]]}
            for fid in pane_ids if fid in sfw.columns
        ],
    }

    # Signal markers: the sleeve's own verdict per completed bar, pre-gate. Honest labelling:
    # a marker is "the conditions passed here", not "a trade happened here" — sizing and the
    # gate panel can still refuse (and the scan shows where).
    markers = []
    for i in range(start, len(sf)):
        ci = int(cis[i])
        if ci < 0:
            continue
        s_fs = at_bar(sf, inst, setup_tf, i)
        sig = sl.evaluate(inst, at_bar(cf, inst, ctx_tf, ci), s_fs, s_fs)
        if sig.fired:
            markers.append(
                {
                    "i": i - start,
                    "ts": s_fs.bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "side": sig.side,
                    "entry": _f(sig.entry),
                    "stop": _f(sig.stop),
                }
            )

    return {
        "playbook": name,
        "symbol": symbol,
        "regime": regime if synthetic else "real",
        "synthetic": synthetic,
        "seed": 7 if synthetic else None,
        "source": source,
        "timeframes": {"context": ctx_tf.value, "setup": setup_tf.value},
        "bars": out_bars,
        "overlays": overlays,
        "pane": pane,
        "markers": markers,
        "note": (
            f"{source}. Context {ctx_tf.value} from completed bars only. Markers are pre-gate "
            f"signal verdicts, not trades."
        ),
    }


def _sweep_dir(draft_id: str) -> Any:
    from tm.design import store as DS

    return project_root() / "candidates" / DS._safe_id(draft_id) / "sweeps" / "latest"


def design_sweep_suggest(draft_id: str, params: list[str]) -> dict[str, Any]:
    from tm.design import store as DS
    from tm.design import sweep

    doc = DS.load(draft_id)
    grid = sweep.suggest_grid(doc["engine"], [str(p) for p in params])
    n = 1
    for v in grid.values():
        n *= len(v)
    return {"grid": grid, "variants": n, "max_variants": sweep.MAX_VARIANTS}


def design_sweep_start(draft_id: str, symbol: str, grid: dict[str, Any]) -> dict[str, Any]:
    """Launch the optimizer as a subprocess and return immediately; progress is polled.

    The validation that matters (params belong to the engine, variant cap, enough data)
    happens inside the sweep itself, which writes error.json rather than half a result.
    """
    import json as _json
    import shutil as _shutil

    from tm.design import store as DS
    from tm.design import sweep

    doc = DS.load(draft_id)  # KeyError -> 400 if the draft is gone
    symbol = symbol or doc["universe"][0]
    clean_grid: dict[str, list[float]] = {}
    for k, vals in (grid or {}).items():
        clean_grid[str(k)] = [float(v) for v in vals]
    if not clean_grid:
        raise ValueError("pick at least one threshold to sweep")
    n = 1
    for v in clean_grid.values():
        n *= max(1, len(v))
    if n > sweep.MAX_VARIANTS:
        raise ValueError(f"{n} variants exceeds the cap of {sweep.MAX_VARIANTS}; shrink the grid")

    d = _sweep_dir(draft_id)
    if d.exists():
        _shutil.rmtree(d)  # one live sweep per draft; past results live in trials.csv anyway
    d.mkdir(parents=True)
    grid_path = d / "grid.json"
    grid_path.write_text(_json.dumps(clean_grid), encoding="utf-8")

    root = project_root()
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    subprocess.Popen(
        [sys.executable, "-m", "tm.design.sweep",
         "--draft", doc["id"], "--symbol", symbol,
         "--grid-json", str(grid_path), "--out", str(d)],
        cwd=root, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return {"ok": True, "variants": n, "symbol": symbol,
            "note": f"Sweep started: {n} variants. Every variant is logged as a trial (H12)."}


def design_sweep_status(draft_id: str) -> dict[str, Any]:
    import json as _json

    d = _sweep_dir(draft_id)
    out: dict[str, Any] = {"exists": d.exists(), "running": False}
    if not d.exists():
        return out
    for name in ("progress", "results", "error"):
        p = d / f"{name}.json"
        if p.exists():
            try:
                out[name] = _json.loads(p.read_text(encoding="utf-8"))
            except (OSError, _json.JSONDecodeError):
                continue
    prog = out.get("progress") or {}
    out["running"] = ("results" not in out and "error" not in out
                      and prog.get("done", 0) <= prog.get("total", 0))
    return out


def design_ai_propose(draft_id: str, request: str) -> dict[str, Any]:
    from tm.design import ai as design_ai

    return design_ai.propose(draft_id, request)
