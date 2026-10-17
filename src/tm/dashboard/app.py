"""Operator dashboard. Module 11.

**Access model.** Binds to ``127.0.0.1`` only and requires a token generated fresh at startup.
Three independent checks, because this page shows position state, P&L and the full decision
ledger:

1. the socket is bound to loopback, so nothing on the LAN can reach it;
2. every request's client address must be a loopback address;
3. every request must carry the session token, as a cookie or a ``?t=`` parameter.

Check 3 is currently OFF by operator decision (2026-10-17, "remove the security login for
now"): see ``_open_access``. Checks 1 and 2 are not optional and never were.

No data leaves the machine. There is no outbound request anywhere in this module, and the page
loads no external scripts, styles or fonts.

**What it shows, and why in that order.** The usual trading dashboard leads with P&L. This one
does not, because the doctrine says PnL is "a delayed, noisy and actively misleading
per-decision label" and the primary scoring channel is the process label. So the hero is
calibration — *does your 0.70 mean 70%?* — followed by the miss-direction split and the gate
wall. Realised R appears lower down, aggregated only, as Module 8 requires.
"""

from __future__ import annotations

import ipaddress
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from tm import instruments as I
from tm.config import capital_envelope, ledger_root, project_root, risk_config
from tm.data import calendars as C
from tm.ledger import score, store
from tm.validate import holdout, trials

STATIC = Path(__file__).resolve().parent / "static"
TOKEN_COOKIE = "tm_session"

#: Generated per process. Restarting the dashboard invalidates any old link. A supervising
#: native shell (src-tauri) injects its own token via TM_SESSION_TOKEN so it can authenticate
#: the webview it opens; the env var is process-local, so the access model is unchanged:
#: loopback-only plus a secret the launching process holds.
SESSION_TOKEN = os.environ.get("TM_SESSION_TOKEN") or secrets.token_urlsafe(32)

#: Env var naming an OPTIONAL operator passphrase the sign-in screen also accepts, alongside
#: the per-process session key. Read at call time so a supervising launcher can set it.
PASSWORD_ENV = "FREEDONIA_PASSWORD"

#: Operator decision 2026-10-17: the sign-in gate is OFF for now. Loopback-only remains in
#: force on every request — nothing off this machine can connect either way — but the token
#: check is skipped unless the operator sets FREEDONIA_REQUIRE_LOGIN=1, which restores the
#: gate exactly as it was. Read at call time so a restart is not needed to test both modes.
REQUIRE_LOGIN_ENV = "FREEDONIA_REQUIRE_LOGIN"


def _open_access() -> bool:
    return os.environ.get(REQUIRE_LOGIN_ENV, "") != "1"

app = FastAPI(title="Freedonia", docs_url=None, redoc_url=None, openapi_url=None)


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _valid_key(supplied: str) -> bool:
    """The session key, or the optional operator passphrase when one is configured.

    Both comparisons run constant-time, and both run every call so timing does not reveal
    which one matched.
    """
    operator = os.environ.get(PASSWORD_ENV) or ""
    ok_token = secrets.compare_digest(supplied, SESSION_TOKEN)
    ok_pass = bool(operator) and secrets.compare_digest(supplied, operator)
    return ok_token or ok_pass


def _loopback_only(request: Request) -> None:
    if not _is_loopback(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail="This dashboard serves localhost only.")


def _authorise(request: Request) -> None:
    """Loopback origin always; plus a valid token when the sign-in gate is enabled."""
    _loopback_only(request)
    if _open_access():
        return
    supplied = request.query_params.get("t") or request.cookies.get(TOKEN_COOKIE) or ""
    if not _valid_key(supplied):
        raise HTTPException(
            status_code=401,
            detail="Missing or stale session token. Use the URL printed by tools/dashboard.py, "
                   "or sign in at / with the key it prints.",
        )


@app.middleware("http")
async def _privacy_headers(request: Request, call_next):
    """Defence in depth: no caching, no referrer, no framing, no external loads."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
        "object-src 'none'; base-uri 'none'; form-action 'none'"
    )
    return response


@app.get("/")
async def index(request: Request) -> Response:
    """The workstation when a session exists; the Freedonia sign-in gate when it does not.

    The gate replaces the bare 401 a browser used to get without the tokened URL. It is still
    loopback-only, and it holds nothing sensitive: name, logo, and a key field. Every data
    route keeps its own ``_authorise`` check regardless of what this route serves.
    """
    _loopback_only(request)
    supplied = request.query_params.get("t") or request.cookies.get(TOKEN_COOKIE) or ""
    if not _open_access() and not _valid_key(supplied):
        resp = FileResponse(STATIC / "login.html", media_type="text/html")
        resp.headers["Cache-Control"] = "no-store, max-age=0"
        return resp
    resp = FileResponse(STATIC / "index.html", media_type="text/html")
    resp.set_cookie(
        TOKEN_COOKIE, SESSION_TOKEN, httponly=True, samesite="strict", secure=False, path="/"
    )
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.post("/api/login")
async def login(request: Request) -> Response:
    """Exchange the access key for the session cookie. Loopback-only, like everything else."""
    _loopback_only(request)
    try:
        body = await request.json()
    except Exception:  # malformed JSON
        body = {}
    supplied = str((body or {}).get("key", ""))
    if not _valid_key(supplied):
        raise HTTPException(status_code=401, detail="That key was not accepted. The current "
                            "key is printed by tools/dashboard.py; a restart issues a new one.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        TOKEN_COOKIE, SESSION_TOKEN, httponly=True, samesite="strict", secure=False, path="/"
    )
    return resp


@app.post("/api/logout")
async def logout(request: Request) -> Response:
    _authorise(request)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(TOKEN_COOKIE, path="/")
    return resp


# Gate assets: served before a session exists, so they carry no data and skip only the token
# check, never the loopback check.


@app.get("/api/access")
async def access_mode(request: Request) -> JSONResponse:
    """Whether the sign-in gate is active, so the UI can hide the Sign out control when it
    would do nothing. Carries no data beyond that one bit."""
    _loopback_only(request)
    return JSONResponse({"open_access": _open_access()})


@app.get("/login.css")
async def logincss(request: Request) -> Response:
    _loopback_only(request)
    return FileResponse(STATIC / "login.css", media_type="text/css")


@app.get("/login.js")
async def loginjs(request: Request) -> Response:
    _loopback_only(request)
    return FileResponse(STATIC / "login.js", media_type="application/javascript")


@app.get("/horus.svg")
async def horussvg(request: Request) -> Response:
    _loopback_only(request)
    return FileResponse(STATIC / "horus.svg", media_type="image/svg+xml")


@app.get("/app.js")
async def appjs(request: Request) -> Response:
    _authorise(request)
    return FileResponse(STATIC / "app.js", media_type="application/javascript")


@app.get("/style.css")
async def stylecss(request: Request) -> Response:
    _authorise(request)
    return FileResponse(STATIC / "style.css", media_type="text/css")


@app.get("/design-tokens.css")
async def tokenscss(request: Request) -> Response:
    _authorise(request)
    return FileResponse(STATIC / "design-tokens.css", media_type="text/css")


@app.get("/views.js")
async def viewsjs(request: Request) -> Response:
    _authorise(request)
    return FileResponse(STATIC / "views.js", media_type="application/javascript")


@app.get("/views.css")
async def viewscss(request: Request) -> Response:
    _authorise(request)
    return FileResponse(STATIC / "views.css", media_type="text/css")


@app.get("/api/state")
async def state(request: Request) -> JSONResponse:
    _authorise(request)
    return JSONResponse(build_state())


@app.get("/api/decision/{decision_id}")
async def decision(request: Request, decision_id: str) -> JSONResponse:
    _authorise(request)
    for r in store.read_rows("decisions.csv"):
        if r.get("decision_id") == decision_id:
            return JSONResponse(r)
    raise HTTPException(status_code=404, detail="No such decision.")


# ---------------------------------------------------------------------------
# State assembly.
# ---------------------------------------------------------------------------


def build_state() -> dict[str, Any]:
    rows = store.read_rows("decisions.csv")
    env = capital_envelope()
    cfg = risk_config()
    equity = float(cfg["capital"]["reference_equity_usd"])

    cal = score.calibration(rows)
    miss = score.miss_direction(rows)
    out = score.outcomes(rows)
    gates = score.gate_wall(rows)
    chase_items = score.chase(rows)

    demo = any((r.get("code_version") or "") == "SYNTHETIC-DEMO" for r in rows)

    from tm.dashboard import views

    return {
        "shell": views.shell_payload(),
        "generated_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ledger_root": str(ledger_root()),
        "project_root": str(project_root()),
        "is_demo": demo,
        "n_demo_rows": sum(1 for r in rows if (r.get("code_version") or "") == "SYNTHETIC-DEMO"),
        "annunciators": _annunciators(rows, env, equity),
        "capital": _capital(env, equity, rows),
        "calibration": _calibration_payload(cal),
        "miss_direction": {
            "took_bad_trade": miss.took_bad_trade,
            "skipped_good_trade": miss.skipped_good_trade,
            "correct_trade": miss.correct_trade,
            "correct_abstention": miss.correct_abstention,
            "unresolved": miss.unresolved,
            "entry_error_rate": miss.entry_error_rate,
            "abstention_error_rate": miss.abstention_error_rate,
            "reading": miss.reading(),
        },
        "outcomes": _outcomes_payload(out),
        "gate_wall": [{"gate": g.gate, "count": g.count, "hard_stop": g.is_hard_stop} for g in gates],
        "rulings": score.ruling_mix(rows),
        "actions": score.action_mix(rows),
        "abstention_rate": score.abstention_rate(rows),
        "h1_blocks": score.load_bearing_assumption_blocks(rows),
        "chase": [
            {
                "decision_id": c.decision_id, "symbol": c.symbol, "playbook": c.playbook,
                "action": c.action, "kind": c.kind,
                "observable": c.falsifier_observable,
                "horizon": c.falsifier_horizon_utc,
                "overdue_hours": c.overdue_hours,
            }
            for c in chase_items[:40]
        ],
        "n_chase": len(chase_items),
        "decisions": _decision_table(rows),
        "validation": _validation_payload(),
        "universe": _universe(),
        "thresholds": {
            "dsr_promote": float(cfg["validation"]["dsr_threshold_promote"]),
            "pbo_promote": float(cfg["validation"]["pbo_threshold_promote"]),
            "brier_promote": float(cfg["validation"]["brier_threshold_promote"]),
            "slope_promote": list(cfg["validation"]["calibration_slope_promote"]),
            "min_resolved": int(cfg["validation"]["min_resolved_for_calibration"]),
        },
    }


def _annunciators(rows: list[dict[str, str]], env, equity: float) -> list[dict[str, Any]]:
    """Binary system-health states. Each is either OK or it is not.

    Ordered by consequence, not alphabetically: the things that stop you trading come first.
    """
    reg = I.registry()
    n_verified = sum(1 for i in reg.values() if i.spec_verified)
    hold = holdout.reads()
    voided = sorted({r.playbook for r in hold if r.status == "VOID"})

    # Risk still at risk: trades with no process label yet, i.e. positions not resolved.
    open_risk = sum(
        float(r.get("risk_currency") or 0.0)
        for r in rows
        if (r.get("action") or "") == "trade" and not (r.get("process_label") or "").strip()
    )
    cb = risk_config()["circuit_breakers"]

    items: list[dict[str, Any]] = [
        {
            "key": "spec_verified",
            "label": "Contract specs",
            "value": f"{n_verified} of {len(reg)} verified",
            "status": "good" if n_verified == len(reg) else "critical",
            "detail": (
                "Every instrument spec is unverified, so nothing is tradeable. "
                "Reconcile against IBKR reqContractDetails to clear this."
                if n_verified == 0
                else f"{len(reg) - n_verified} instrument(s) still unverified and hard-gated."
            ),
        },
        {
            "key": "watchdog",
            "label": "Stop watchdog",
            "value": "not running",
            "status": "warning",
            "detail": (
                "Not yet built. Required before any crypto spot position: IBKR crypto cannot "
                "hold a broker-side stop, so the watchdog is the only protection."
            ),
        },
        {
            "key": "breakers",
            "label": "Circuit breakers",
            "value": f"daily {float(cb['daily_loss_pct']):.1%} armed",
            "status": "good",
            "detail": "Daily, weekly and monthly loss limits plus slippage and staleness guards.",
        },
        {
            "key": "holdout",
            "label": "Holdout",
            "value": "untouched" if not hold else f"{len(hold)} read(s)",
            "status": "good" if not hold else ("critical" if voided else "warning"),
            "detail": (
                "No reads logged. This is the healthy state."
                if not hold
                else f"Voided for: {', '.join(voided)}" if voided
                else "Read once per playbook is correct; a second read voids it."
            ),
        },
        {
            "key": "open_heat",
            "label": "Open heat",
            "value": f"{open_risk / equity:.2%} of {env.open_heat_max_pct:.1%}",
            "status": "good" if open_risk / equity <= env.open_heat_max_pct else "critical",
            "detail": "Total risk across open positions, against the portfolio heat cap.",
        },
        {
            "key": "deployment",
            "label": "Deployment",
            "value": f"0% of {env.deployment_cap_pct:.0%}",
            "status": "good",
            "detail": (
                f"{env.reserve_pct:.0%} of the portfolio is reserve the engine may never touch."
            ),
        },
        {
            "key": "live_orders",
            "label": "Live orders",
            "value": "none",
            "status": "good",
            "detail": "No broker connection exists. Phase 1 target is zero live orders.",
        },
    ]
    return items


def _capital(env, equity: float, rows: list[dict[str, str]]) -> dict[str, Any]:
    cb = risk_config()["circuit_breakers"]
    return {
        "equity": equity,
        "reserve_pct": env.reserve_pct,
        "reserve": equity * env.reserve_pct,
        "deployment_cap_pct": env.deployment_cap_pct,
        "deployment_cap": equity * env.deployment_cap_pct,
        "deployed": 0.0,
        "risk_base_pct": env.risk_base_pct,
        "risk_per_trade": equity * env.risk_base_pct,
        "risk_max_pct": env.risk_max_pct,
        "open_heat_cap": equity * env.open_heat_max_pct,
        "cluster_heat_cap": equity * env.cluster_heat_max_pct,
        "max_positions": env.max_positions,
        "daily_loss_limit": equity * float(cb["daily_loss_pct"]),
        "weekly_loss_limit": equity * float(cb["weekly_loss_pct"]),
        "monthly_loss_limit": equity * float(cb["monthly_loss_pct"]),
        "target_annual_vol": env.target_annual_vol,
        "config_hash": env.config_hash,
    }


def _calibration_payload(cal: score.CalibrationReport) -> dict[str, Any]:
    return {
        "n_total": cal.n_total,
        "n_resolved": cal.n_resolved,
        "n_unresolved": cal.n_unresolved,
        "sufficient": cal.sufficient,
        "min_required": cal.min_required,
        "brier": cal.brier,
        "brier_reference": cal.brier_reference,
        "skill_score": cal.skill_score,
        "log_loss": cal.log_loss,
        "base_rate": cal.base_rate,
        "mean_probability": cal.mean_probability,
        "slope": cal.calibration_slope,
        "intercept": cal.calibration_intercept,
        "verdict": cal.verdict,
        "bins": [
            {
                "lo": b.lo, "hi": b.hi, "label": b.label, "n": b.n,
                "predicted": b.mean_predicted, "observed": b.observed_rate, "gap": b.gap,
            }
            for b in cal.bins
        ],
    }


def _outcomes_payload(o: score.OutcomeAggregate) -> dict[str, Any]:
    return {
        "n": o.n,
        "total_r": o.total_r,
        "expectancy_r": o.expectancy_r,
        "median_r": o.median_r,
        "win_rate": o.win_rate,
        "avg_win_r": o.avg_win_r,
        "avg_loss_r": o.avg_loss_r,
        "profit_factor": o.profit_factor,
        "max_drawdown_r": o.max_drawdown_r,
        "best_r": o.best_r,
        "worst_r": o.worst_r,
        "equity_r": list(o.equity_r),
        "slippage_mean_ticks": o.slippage_mean_ticks,
        "reading": o.reading,
    }


def _decision_table(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Most recent first, trimmed to what the table shows."""
    keep = (
        "decision_id", "ts_utc", "playbook", "sleeve", "tier", "symbol", "cluster",
        "action", "s2_tradeability", "probability", "size", "entry_price", "stop_price",
        "target_price", "risk_currency", "gates_fired", "process_label", "outcome_r",
        "counterfactual_r", "undiscriminable", "load_bearing_convention",
        "load_bearing_model_default", "operator_comment", "falsifier_observable",
        "falsifier_horizon_utc", "mtf_aligned", "regime",
    )
    out = [{k: r.get(k, "") for k in keep} for r in rows]
    out.sort(key=lambda r: r.get("ts_utc") or "", reverse=True)
    return out[:400]


def _validation_payload() -> dict[str, Any]:
    pb_dir = project_root() / "playbooks"
    specs = sorted(p.stem for p in pb_dir.glob("*.md")) if pb_dir.exists() else []
    all_hist = trials.history()
    per: list[dict[str, Any]] = []
    seen = {r.get("playbook") for r in store.read_rows("trials.csv")}
    for pb in sorted(x for x in seen if x):
        h = trials.history(pb)
        per.append(
            {
                "playbook": pb,
                "n_trials": h.n_trials,
                "n_distinct": h.n_distinct_params,
                "sr_variance": h.sr_variance,
                "outcomes": h.outcomes,
                "has_spec": pb in specs,
                "autonomy": "research",
            }
        )
    return {
        "playbook_specs": specs,
        "n_trials_total": all_hist.n_trials,
        "per_playbook": per,
        "holdout_status": holdout.status_report(),
        "holdout_reads": [
            {"playbook": r.playbook, "ts": r.ts_utc, "reason": r.reason, "status": r.status}
            for r in holdout.reads()
        ],
    }


def _universe() -> list[dict[str, Any]]:
    now = pd.Timestamp.now(tz="UTC")
    env = capital_envelope()
    equity = float(risk_config()["capital"]["reference_equity_usd"])
    budget = equity * env.risk_base_pct

    out: list[dict[str, Any]] = []
    for sym, inst in I.registry().items():
        try:
            st = C.session_state(inst, now)
            session_label, session_open = st.label, st.is_open
        except C.CalendarRangeError:
            session_label, session_open = "calendar_range_exceeded", False

        # Indicative reachability at an hourly-ATR stop, matching the S2 sleeve.
        atr = inst.indicative_price_usd * 0.0022
        if inst.is_crypto_spot:
            rpu = float("nan")
            affordable = 0
        else:
            rpu = inst.risk_per_contract(
                inst.indicative_price_usd, inst.indicative_price_usd - 2.0 * atr
            )
            affordable = int(budget // rpu) if rpu > 0 else 0

        out.append(
            {
                "symbol": sym,
                "cluster": inst.cluster,
                "session": inst.session.value,
                "session_label": session_label,
                "session_open": session_open,
                "always_open": inst.session.value == "true_24_7",
                "native_stops": inst.has_native_stops,
                "spec_verified": inst.spec_verified,
                "status": inst.status.value,
                "risk_per_unit": None if rpu != rpu else round(rpu, 2),
                "affordable": affordable,
                "cost_pct_notional": (
                    None if inst.is_crypto_spot else round(inst.cost_pct_of_notional(), 6)
                ),
            }
        )
    return sorted(out, key=lambda r: (not r["session_open"], r["cluster"], r["symbol"]))


def write_state_snapshot(path: Path) -> Path:
    """Dump the state payload to JSON. Used by the offline snapshot mode."""
    path.write_text(json.dumps(build_state(), indent=2, default=str), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Trade Desk, Test Lab and Admin routes. Payloads live in views.py.
# ---------------------------------------------------------------------------


@app.get("/api/run")
async def run_status(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.run_payload())


@app.get("/api/playbooks")
async def playbooks(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.playbooks_payload())


@app.get("/api/tradedesk")
async def tradedesk(
    request: Request,
    playbook: str = "s2_range_fade",
    symbol: str = "MES",
    bar: int = -1,
    simulate: bool = True,
    regime: str = "mean_reverting",
) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    try:
        return JSONResponse(views.tradedesk_payload(playbook, symbol, bar, simulate, regime))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/scan")
async def scan(
    request: Request,
    playbook: str = "s2_range_fade",
    symbol: str = "MES",
    simulate: bool = True,
    regime: str = "mean_reverting",
) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    try:
        return JSONResponse(views.scan_payload(playbook, symbol, simulate, regime))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/testlab")
async def testlab(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.test_lab_payload())


@app.post("/api/testlab/run")
async def testlab_run(request: Request, action: str) -> JSONResponse:
    """Run one Test Lab action. POST because it is not idempotent and takes real time."""
    _authorise(request)
    from tm.dashboard import views

    try:
        return JSONResponse(views.run_test_action(action))
    except KeyError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/admin")
async def admin(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.admin_payload())


@app.get("/api/readiness")
async def readiness(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.readiness_payload())


# ---------------------------------------------------------------------------
# Design Center. POSTs change draft documents only — never the mandate, never
# the registry, never anything executable in production.
# ---------------------------------------------------------------------------


@app.get("/api/design")
async def design(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    return JSONResponse(views.design_payload())


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception as e:  # malformed JSON
        raise HTTPException(status_code=400, detail=f"invalid JSON body: {e}") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    return body


@app.post("/api/design/create")
async def design_create(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_create(
                title=str(body.get("title", "")),
                engine=str(body.get("engine", "")),
                template=str(body.get("template", "")),
            )
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/save")
async def design_save(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(views.design_save(str(body.get("id", "")), body.get("patch") or {}))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/archive")
async def design_archive(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(views.design_archive(str(body.get("id", ""))))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/delete")
async def design_delete(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(views.design_delete(str(body.get("id", ""))))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/design/export")
async def design_export(request: Request) -> Response:
    _authorise(request)
    from tm.dashboard import views

    try:
        fname, text = views.design_export(str(request.query_params.get("id", "")))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return Response(
        content=text,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/design/import")
async def design_import(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(views.design_import(str(body.get("text", ""))))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/test")
async def design_test(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_test(
                str(body.get("id", "")),
                symbol=str(body.get("symbol", "")),
                regime=str(body.get("regime", "")),
            )
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/simulate")
async def design_simulate(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_simulate(
                str(body.get("id", "")),
                bars=int(body.get("bars", 1200)),
                regime=str(body.get("regime", "")),
            )
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/preview")
async def design_preview(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_preview(
                str(body.get("id", "")),
                symbol=str(body.get("symbol", "")),
                regime=str(body.get("regime", "")),
            )
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/sweep/suggest")
async def design_sweep_suggest(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_sweep_suggest(str(body.get("id", "")), list(body.get("params") or []))
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/sweep")
async def design_sweep(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(
            views.design_sweep_start(
                str(body.get("id", "")),
                symbol=str(body.get("symbol", "")),
                grid=body.get("grid") or {},
            )
        )
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/design/sweep/status")
async def design_sweep_status(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    try:
        return JSONResponse(views.design_sweep_status(str(request.query_params.get("id", ""))))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/design/ai")
async def design_ai(request: Request) -> JSONResponse:
    _authorise(request)
    from tm.dashboard import views

    body = await _json_body(request)
    try:
        return JSONResponse(views.design_ai_propose(str(body.get("id", "")), str(body.get("request", ""))))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
