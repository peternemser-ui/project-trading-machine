"""Universe audit: which instruments are actually reachable at a given equity.

Answers the question that the sizing finding of 2026-10-11 made unavoidable: *at my capital, with
my risk budget, which instruments can I hold a single contract of?*

Run before any research, and again whenever equity or the risk budget changes. Reachability is a
hard economic fact about the account, not a strategy preference, and discovering it during a
live decision is the expensive way to learn it.

    python tools/universe_audit.py
    python tools/universe_audit.py --equity 45000 --atr-multiple 2.0
    python tools/universe_audit.py --equity 20000 --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tm.config import capital_envelope, risk_config  # noqa: E402
from tm.instruments import Session, registry  # noqa: E402

#: Indicative DAILY ATR as a fraction of price, per cluster. Planning estimates only, replaced
#: by measured ATR from the feature store as soon as bars exist.
DAILY_ATR_PCT: dict[str, float] = {
    "equity_index": 0.011,
    "metals": 0.010,
    "energy": 0.022,
    "fx": 0.006,
    "crypto": 0.030,
}

#: Bar duration in days, for scaling daily ATR down to a timeframe.
TIMEFRAME_DAYS: dict[str, float] = {
    "15m": 15.0 / 1440.0,
    "1h": 1.0 / 24.0,
    "4h": 4.0 / 24.0,
    "1d": 1.0,
}

#: Which timeframe each sleeve stops against. This is the load-bearing link between the sleeve
#: design and the capital requirement: a trend sleeve holding for days needs a daily-ATR stop,
#: which is roughly 5x wider than the hourly-ATR stop a mean-reversion sleeve uses, and
#: therefore needs roughly 5x the equity to hold one contract.
SLEEVE_STOP_TIMEFRAME: dict[str, str] = {
    "S2_mean_reversion": "1h",
    "S1_trend": "1d",
}


def atr_pct_for(cluster: str, timeframe: str) -> float:
    """Scale daily ATR to a timeframe by the square root of time.

    A diffusion assumption, and an approximation: real intraday ranges are fatter than
    sqrt-of-time implies because volatility clusters. It is good enough to decide reachability
    and is replaced by measured ATR once bars exist.
    """
    daily = DAILY_ATR_PCT.get(cluster, 0.010)
    return daily * (TIMEFRAME_DAYS[timeframe] ** 0.5)


def audit(
    equity: float, atr_multiple: float, risk_pct: float | None = None, timeframe: str = "1h"
) -> list[dict]:
    env = capital_envelope()
    rpct = risk_pct if risk_pct is not None else env.risk_base_pct
    budget = equity * rpct
    ccfg = risk_config()["crypto"]

    rows: list[dict] = []
    for sym, inst in registry().items():
        atr = inst.indicative_price_usd * atr_pct_for(inst.cluster, timeframe)
        stop_distance = atr_multiple * atr

        if inst.is_crypto_spot:
            # Spot is notional-constrained, not contract-constrained: the binding limit is the
            # USD 1,500 minimum order, not granularity.
            min_notional = float(ccfg["spot_min_order_usd"])
            risk_at_min = min_notional * (stop_distance / inst.indicative_price_usd)
            risk_at_min /= float(ccfg["spot_size_multiplier"])  # 0.5x multiplier shrinks size
            reachable = risk_at_min <= budget
            rows.append(
                {
                    "symbol": sym,
                    "cluster": inst.cluster,
                    "session": inst.session.value,
                    "risk_per_unit": round(risk_at_min, 2),
                    "unit": f"min order USD {min_notional:,.0f}",
                    "min_equity": round(risk_at_min / rpct, 0),
                    "reachable": reachable,
                    "contracts_affordable": 1 if reachable else 0,
                    "blocker": "" if reachable else "min_order_risk_exceeds_budget",
                    "spec_verified": inst.spec_verified,
                    "status": inst.status.value,
                }
            )
            continue

        rpc = inst.risk_per_contract(inst.indicative_price_usd, inst.indicative_price_usd - stop_distance)
        n = int(budget // rpc) if rpc > 0 else 0
        margin_ok = inst.margin_indicative_usd * 2.0 <= equity * env.deployment_cap_pct
        rows.append(
            {
                "symbol": sym,
                "cluster": inst.cluster,
                "session": inst.session.value,
                "risk_per_unit": round(rpc, 2),
                "unit": "1 contract",
                "min_equity": round(rpc / rpct, 0),
                "reachable": n >= 1 and margin_ok,
                "contracts_affordable": n,
                "blocker": (
                    "" if (n >= 1 and margin_ok)
                    else "rounds_to_zero" if n < 1
                    else "margin_headroom_vs_deployment_cap"
                ),
                "spec_verified": inst.spec_verified,
                "status": inst.status.value,
            }
        )
    return sorted(rows, key=lambda r: (not r["reachable"], r["min_equity"]))


def main() -> int:
    env = capital_envelope()
    ref = float(risk_config()["capital"]["reference_equity_usd"])

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--equity", type=float, default=ref, help=f"account equity (default: reference {ref:,.0f})")
    ap.add_argument("--atr-multiple", type=float, default=env.atr_stop_multiple_default)
    ap.add_argument("--risk-pct", type=float, default=None, help="override per-trade risk fraction")
    ap.add_argument("--timeframe", choices=sorted(TIMEFRAME_DAYS), default="1h",
                    help="which timeframe's ATR the stop is measured against (default 1h)")
    ap.add_argument("--by-sleeve", action="store_true",
                    help="report reachability for each sleeve's own stop timeframe")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.by_sleeve:
        return _by_sleeve(a.equity, a.atr_multiple, a.risk_pct)

    rows = audit(a.equity, a.atr_multiple, a.risk_pct, a.timeframe)
    rpct = a.risk_pct if a.risk_pct is not None else env.risk_base_pct

    if a.json:
        print(json.dumps({"equity": a.equity, "risk_pct": rpct,
                          "atr_multiple": a.atr_multiple, "instruments": rows}, indent=2))
        return 0

    print(f"Universe audit @ equity USD {a.equity:,.0f}, risk {rpct:.2%} "
          f"(USD {a.equity * rpct:,.0f}/trade), stop {a.atr_multiple:.2f}x {a.timeframe} ATR")
    print(f"Deployment cap {env.deployment_cap_pct:.0%} = USD {a.equity * env.deployment_cap_pct:,.0f}; "
          f"reserve {env.reserve_pct:.0%} = USD {a.equity * env.reserve_pct:,.0f} untouchable\n")
    print(f"{'sym':5s} {'cluster':13s} {'session':11s} {'risk/unit':>10s} {'affordable':>10s} "
          f"{'min equity':>11s} {'spec':>5s}  blocker")
    print("-" * 95)
    for r in rows:
        mark = "  " if r["reachable"] else "X "
        print(f"{mark}{r['symbol']:3s} {r['cluster']:13s} {r['session']:11s} "
              f"{r['risk_per_unit']:10.2f} {r['contracts_affordable']:10d} "
              f"{r['min_equity']:11,.0f} {'ok' if r['spec_verified'] else 'NO':>5s}  {r['blocker']}")

    reach = [r for r in rows if r["reachable"]]
    clusters = sorted({r["cluster"] for r in reach})
    always_open = [r["symbol"] for r in reach if r["session"] == Session.TRUE_24_7.value]
    print("-" * 95)
    print(f"\nREACHABLE: {len(reach)}/{len(rows)} instruments across {len(clusters)} clusters: {', '.join(clusters)}")
    print(f"  symbols: {', '.join(r['symbol'] for r in reach)}")
    print(f"  genuinely 24/7 among them: {', '.join(always_open) if always_open else 'NONE'}")
    unreach = [r for r in rows if not r["reachable"]]
    if unreach:
        print(f"\nOUT OF REACH: {', '.join(r['symbol'] for r in unreach)}")
        cheapest = min(unreach, key=lambda r: r["min_equity"])
        print(f"  next unlocked at USD {cheapest['min_equity']:,.0f} equity: {cheapest['symbol']}")
    missing = sorted({r["cluster"] for r in rows} - set(clusters))
    if missing:
        print(f"\nCLUSTERS WITH NO REACHABLE INSTRUMENT: {', '.join(missing)}")
        print("  Diversification is thinner than the gate taxonomy anticipates. Not a defect,")
        print("  but the regime router has fewer uncorrelated places to go.")
    if not any(r["spec_verified"] for r in rows):
        print("\nNOTE: spec_verified is 'NO' for every instrument. Nothing is tradeable until")
        print("      tools/verify_specs.py reconciles the registry against IBKR reqContractDetails.")
        print("      The numbers above use INDICATIVE prices and ATRs and are planning estimates.")
    return 0


def _by_sleeve(equity: float, atr_multiple: float, risk_pct: float | None) -> int:
    """Reachability per sleeve, because each stops against a different timeframe."""
    env = capital_envelope()
    rpct = risk_pct if risk_pct is not None else env.risk_base_pct
    print(
        f"Sleeve reachability @ equity USD {equity:,.0f}, risk {rpct:.2%} "
        f"(USD {equity * rpct:,.0f}/trade), stop {atr_multiple:.2f}x ATR"
    )
    print()
    print("A trend sleeve holds for days and must stop against DAILY ATR. A mean-reversion")
    print("sleeve holds for hours and stops against HOURLY ATR, roughly 5x tighter. So the two")
    print("sleeves have very different capital requirements on the same instruments.")
    print()

    for sleeve, tf in SLEEVE_STOP_TIMEFRAME.items():
        rows = audit(equity, atr_multiple, risk_pct, tf)
        reach = [r for r in rows if r["reachable"]]
        clusters = sorted({r["cluster"] for r in reach})
        print(f"{sleeve}  (stops on {tf} ATR)")
        print(f"  reachable: {len(reach)}/{len(rows)} across {len(clusters)} cluster(s)")
        print(f"  symbols  : {', '.join(r['symbol'] for r in reach) if reach else 'NONE'}")
        if reach:
            print(f"  clusters : {', '.join(clusters)}")
        unreach = [r for r in rows if not r["reachable"]]
        if unreach:
            cheap = min(unreach, key=lambda r: r["min_equity"])
            print(f"  blocked  : {', '.join(r['symbol'] for r in unreach)}")
            print(f"             next unlocked at USD {cheap['min_equity']:,.0f} ({cheap['symbol']})")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
