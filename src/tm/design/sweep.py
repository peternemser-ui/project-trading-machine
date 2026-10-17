"""Parameter sweep: massive computation with the search cost priced in.

The Studio's Optimize step runs this in a subprocess. It takes one draft, one instrument, and
a grid over up to four of the engine's named thresholds (for the RSI engine that is RSI plus
the volatility, participation, displacement and efficiency gates — i.e. "RSI and one to four
other indicators"), evaluates EVERY variant bar-by-bar through the real engine code, walks
each signal forward through a first-touch stop/trail/time-stop proxy, and reports a
leaderboard.

What makes this honest rather than a mirage factory:

- **Every variant is a trial (H12).** The sweep appends one row per variant to trials.csv,
  so searching 200 combinations raises the Deflated Sharpe bar this strategy must later
  clear by exactly 200 trials. Search is never free.
- **Chronological split.** The first 70% of the data is the fitting window (IS); the last 30%
  is out-of-sample (OOS). Variants are ranked by IS expectancy, and the OOS column is the
  verdict on whether the rank means anything. Expect most of the leaderboard to decay.
- **The same engine code.** Variants run through the identical ``Sleeve.evaluate`` the Desk,
  the scan and the simulator use (P-035: one implementation). Only the exit walk is a stated
  proxy: first-touch hard stop / frozen-ATR chandelier trail / fixed target / time stop,
  gross of costs, conservative tie-breaks (stop before target, gap exits at the worse price).
- **No auto-apply.** The sweep never edits the draft. Applying a row is the operator's
  explicit Save on the Configure step, which logs its own trial.

A sweep result is research diagnostics. It is not promotion evidence and cannot become any.
"""

from __future__ import annotations

import itertools
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

MAX_VARIANTS = 400
MAX_EVAL_BARS = 4000
IS_FRACTION = 0.70
#: Below this many in-sample trades a row is marked insufficient (§2.4 floor, doubled).
MIN_TRADES = 20


def suggest_grid(engine: str, params: list[str]) -> dict[str, list[float]]:
    """A sensible sweep range per chosen threshold: the default spread multiplicatively."""
    from tm.design import store as DS

    defaults = DS.engine_params(engine)
    out: dict[str, list[float]] = {}
    for p in params:
        d = defaults[p]
        if d == 0.0:
            vals = [0.0, 0.1, 0.25, 0.5]
        else:
            vals = sorted({round(d * m, 4) for m in (0.7, 0.85, 1.0, 1.15, 1.3)})
        out[p] = vals
    return out


def _walk_outcome(bars: pd.DataFrame, i: int, sig: Any, horizon_bars: int) -> tuple[int, float]:
    """First-touch exit proxy for one fired signal. Returns (exit_index, realised_R).

    Conservative on every ambiguity: a bar that touches both stop and target scores the stop;
    a gap through a level exits at the opening price, not the level.
    """
    long = sig.side == "long"
    entry, stop = float(sig.entry), float(sig.stop)
    risk = abs(entry - stop)
    if risk <= 0:
        return i, 0.0
    target = float(sig.target) if sig.target is not None else None
    trail_dist = (sig.trail_atr * sig.atr) if (sig.trail_atr and sig.atr) else None
    activate_r = float(sig.trail_activate_r or 0.0)

    highs, lows, opens, closes = (bars[c].to_numpy() for c in ("high", "low", "open", "close"))
    extreme = entry
    peak_r = 0.0
    end = min(i + horizon_bars, len(bars) - 1)
    j = i
    for j in range(i + 1, end + 1):
        hi, lo, op = highs[j], lows[j], opens[j]
        extreme = max(extreme, hi) if long else min(extreme, lo)
        peak_r = ((extreme - entry) if long else (entry - extreme)) / risk
        eff = stop
        if trail_dist is not None and peak_r >= activate_r:
            t = (extreme - trail_dist) if long else (extreme + trail_dist)
            eff = max(stop, t) if long else min(stop, t)
        hit_stop = lo <= eff if long else hi >= eff
        if hit_stop:
            px = min(op, eff) if long else max(op, eff)  # a gap exits at the worse price
            return j, ((px - entry) if long else (entry - px)) / risk
        if target is not None and (hi >= target if long else lo <= target):
            px = max(op, target) if long else min(op, target)  # a favourable gap keeps its gift
            return j, ((px - entry) if long else (entry - px)) / risk
    return end, ((closes[end] - entry) if long else (entry - closes[end])) / risk


def run_sweep(
    draft_id: str,
    symbol: str,
    grid: dict[str, list[float]],
    out_dir: Path,
    progress_every: int = 1,
) -> dict[str, Any]:
    from tm.data.store import Timeframe, closed_context_indices, resample
    from tm.dashboard.views import _load_or_generate
    from tm.design import store as DS
    from tm.features.features import at_bar, compute_frame
    from tm.instruments import get as get_instrument
    from tm.validate import trials

    doc = DS.load(draft_id)
    known = DS.engine_params(doc["engine"])
    for p, vals in grid.items():
        if p not in known:
            raise ValueError(f"{p} is not a parameter of the {doc['engine']} engine")
        if not vals or any(float(v) != float(v) for v in vals):
            raise ValueError(f"{p}: every grid value must be a finite number")
    if not 1 <= len(grid) <= 5:
        raise ValueError("sweep one to five thresholds at a time")
    names = sorted(grid)
    combos = list(itertools.product(*(grid[n] for n in names)))
    if len(combos) > MAX_VARIANTS:
        raise ValueError(
            f"{len(combos)} variants exceeds the cap of {MAX_VARIANTS}. Shrink the grid: "
            f"every variant is a logged trial (H12), so an unbounded search is an unbounded "
            f"raise of this strategy's promotion bar."
        )
    if symbol not in doc["universe"]:
        raise ValueError(f"{symbol} is not in this strategy's universe")

    inst = get_instrument(symbol)
    setup_tf, ctx_tf = Timeframe(doc["setup_tf"]), Timeframe(doc["context_tf"])
    regime = "trending" if doc["engine"] in ("trend_follow", "donchian_breakout",
                                             "macd_trend") else "mean_reverting"
    bars, source, synthetic = _load_or_generate(symbol, inst, setup_tf, ctx_tf, regime)
    sf = compute_frame(bars, inst, setup_tf)
    cf = compute_frame(resample(bars, ctx_tf), inst, ctx_tf)
    cis = closed_context_indices(cf["ts"], ctx_tf, sf["ts"], setup_tf)

    warmup = max(320, int(ctx_tf.minutes / setup_tf.minutes) * 300)
    idx = [i for i in range(warmup, len(sf)) if cis[i] >= 0]
    step = max(1, len(idx) // MAX_EVAL_BARS)
    idx = idx[::step]
    if len(idx) < 400:
        raise ValueError(
            f"only {len(idx)} evaluable bars after warm-up — not enough data to sweep "
            f"honestly. Fetch more history first (tools/fetch_free_data.py)."
        )
    split_i = idx[int(len(idx) * IS_FRACTION)]
    split_ts = str(sf["ts"].iloc[split_i])

    # Feature sets built once, shared by every variant. The context set is cached per closed
    # context bar, exactly as the engine run loop would see it.
    out_dir.mkdir(parents=True, exist_ok=True)
    _progress(out_dir, 0, len(combos), "preparing feature sets")
    s_cache = {i: at_bar(sf, inst, setup_tf, i) for i in idx}
    c_cache: dict[int, Any] = {}
    for i in idx:
        ci = int(cis[i])
        if ci not in c_cache:
            c_cache[ci] = at_bar(cf, inst, ctx_tf, ci)

    horizon = max(1, int(doc["max_hold_minutes"]) // setup_tf.minutes)
    sweep_id = datetime.now(UTC).strftime("sweep-%Y%m%dT%H%M%SZ")
    rows: list[dict[str, Any]] = []

    for vi, combo in enumerate(combos):
        params = dict(zip(names, (float(v) for v in combo)))
        vdoc = {**doc, "params": {**doc["params"], **params}}
        sl = DS.build_sleeve(vdoc)

        trades_is: list[float] = []
        trades_oos: list[float] = []
        blocked_until = -1
        fired = 0
        for i in idx:
            if i <= blocked_until:
                continue
            s_fs = s_cache[i]
            sig = sl.evaluate(inst, c_cache[int(cis[i])], s_fs, s_fs)
            if not sig.fired:
                continue
            fired += 1
            exit_i, r = _walk_outcome(bars, i, sig, horizon)
            blocked_until = exit_i
            (trades_is if i < split_i else trades_oos).append(r)

        # H12: this parameter set was evaluated, therefore it was a trial — win or lose.
        trials.record(
            doc["id"],
            {**vdoc["params"], "universe": doc["universe"], "symbol": symbol,
             "sweep": sweep_id},
            notes=f"{sweep_id} variant {vi + 1}/{len(combos)} (H12: every sweep variant is a trial)",
        )

        rows.append(_score_row(params, trades_is, trades_oos, fired))
        if (vi + 1) % progress_every == 0 or vi + 1 == len(combos):
            _progress(out_dir, vi + 1, len(combos), "evaluating variants")

    rows.sort(key=lambda r: (r["sufficient"], r["is_expectancy_r"]), reverse=True)
    for rank, r in enumerate(rows, start=1):
        r["rank"] = rank

    result = {
        "schema": "freedonia.sweep/1",
        "sweep_id": sweep_id,
        "draft_id": draft_id,
        "engine": doc["engine"],
        "symbol": symbol,
        "data_source": source,
        "synthetic": synthetic,
        "params_swept": names,
        "grid": {k: [float(v) for v in grid[k]] for k in names},
        "variants": len(combos),
        "bars_evaluated_per_variant": len(idx),
        "timeframes": {"context": ctx_tf.value, "setup": setup_tf.value},
        "split": {"is_fraction": IS_FRACTION, "split_ts": split_ts},
        "exit_model": (
            "first-touch proxy: hard stop, frozen-ATR trail, target, time stop; gross of "
            "costs; conservative tie-breaks. The Run simulation step is the fuller model."
        ),
        "trials_logged": len(combos),
        "min_trades": MIN_TRADES,
        "finished_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rows": rows,
        "honesty": (
            f"All {len(combos)} variants were logged as trials (H12). Ranking is in-sample; "
            f"the out-of-sample columns are the only evidence a rank survived data it was "
            f"not fitted to. A beautiful IS number with decayed OOS is the search finding "
            f"noise — expected, and exactly what this table exists to show."
        ),
    }
    (out_dir / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    _progress(out_dir, len(combos), len(combos), "finished")
    return result


def _score_row(params: dict[str, float], is_r: list[float], oos_r: list[float],
               fired: int) -> dict[str, Any]:
    def stats(rs: list[float]) -> dict[str, float | int]:
        n = len(rs)
        if n == 0:
            return {"n": 0, "expectancy_r": 0.0, "win_rate": 0.0, "total_r": 0.0}
        wins = sum(1 for r in rs if r > 0)
        return {
            "n": n,
            "expectancy_r": round(sum(rs) / n, 4),
            "win_rate": round(wins / n, 4),
            "total_r": round(sum(rs), 3),
        }

    s_is, s_oos = stats(is_r), stats(oos_r)
    sufficient = s_is["n"] >= MIN_TRADES
    retention = None
    if sufficient and s_oos["n"] >= 5 and s_is["expectancy_r"] > 0:
        retention = round(s_oos["expectancy_r"] / s_is["expectancy_r"], 3)
    return {
        "params": params,
        "signals": fired,
        "is_n": s_is["n"], "is_expectancy_r": s_is["expectancy_r"],
        "is_win_rate": s_is["win_rate"], "is_total_r": s_is["total_r"],
        "oos_n": s_oos["n"], "oos_expectancy_r": s_oos["expectancy_r"],
        "oos_win_rate": s_oos["win_rate"], "oos_total_r": s_oos["total_r"],
        "oos_retention": retention,
        "sufficient": sufficient,
    }


def _progress(out_dir: Path, done: int, total: int, stage: str) -> None:
    (out_dir / "progress.json").write_text(
        json.dumps({"done": done, "total": total, "stage": stage,
                    "ts_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}),
        encoding="utf-8",
    )


def _main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m tm.design.sweep")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--grid-json", required=True, help="path to a JSON {param: [values...]}")
    ap.add_argument("--out", required=True, help="output directory for progress/results")
    a = ap.parse_args(argv)

    grid = json.loads(Path(a.grid_json).read_text(encoding="utf-8"))
    out_dir = Path(a.out)
    try:
        result = run_sweep(a.draft, a.symbol, grid, out_dir)
    except (ValueError, KeyError) as e:
        (out_dir / "progress.json").parent.mkdir(parents=True, exist_ok=True)
        (out_dir / "error.json").write_text(json.dumps({"error": str(e)}), encoding="utf-8")
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"{result['sweep_id']}: {result['variants']} variants, "
          f"{result['bars_evaluated_per_variant']} bars each")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
