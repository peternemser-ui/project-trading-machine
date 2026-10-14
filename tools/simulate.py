"""Run a real-time simulated trading session.

    # fast as possible, 2000 bars, mean-reverting market
    python tools/simulate.py --ledger ./sim --bars 2000

    # real-time-ish: one hourly bar every 2 seconds, watch it work
    python tools/simulate.py --ledger ./sim --speed 1800 --verbose

    # the whole S2 universe at once, so portfolio limits actually bind
    python tools/simulate.py --ledger ./sim --symbols M2K,MCL,M6E,M6A,MBT --bars 3000

    # the trend sleeve
    python tools/simulate.py --ledger ./sim --playbook s1_trend_follow --symbols M6A,M6E --regime trending

Always write to a scratch ledger with ``--ledger``. Simulated decisions must not land in the
real track record: they would inflate the trial count and pollute the calibration curve that
the live system is judged on.

``--speed`` is a multiplier on bar duration. 1 means one real hour per hourly bar, 3600 means
one real second per hourly bar, 0 means as fast as the CPU allows. Pacing is isolated from the
decision path, so a 3600x run makes exactly the same decisions a 1x run would.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--ledger", default="./sim", help="scratch ledger directory (default ./sim)")
    ap.add_argument("--playbook", default="s2_range_fade")
    ap.add_argument("--symbols", default="", help="comma separated; default is the playbook's reachable set")
    ap.add_argument("--source", default="synthetic", choices=["synthetic", "replay", "ibkr"])
    ap.add_argument("--regime", default="regime_switching",
                    help="synthetic market shape: noise, trending, mean_reverting, "
                         "regime_switching, vol_clustered")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--bars", type=int, default=1500, help="setup bars to process (0 = all)")
    ap.add_argument("--speed", type=float, default=0.0,
                    help="multiplier on bar duration; 0 = as fast as possible")
    ap.add_argument("--equity", type=float, default=0.0, help="starting equity (default: the mandate's reference)")
    ap.add_argument("--no-simulate-specs", action="store_true",
                    help="enforce the unverified-spec gate; nothing will trade, which is the "
                         "honest current state")
    ap.add_argument("--reset", action="store_true", help="wipe the scratch ledger first")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    led = Path(a.ledger).resolve()
    if a.reset and led.exists():
        import shutil

        shutil.rmtree(led)
    led.mkdir(parents=True, exist_ok=True)
    os.environ["TM_LEDGER_ROOT"] = str(led)

    from tm.alpha import sleeves
    from tm.config import capital_envelope, risk_config
    from tm.data.feed import Clock, make_feed
    from tm.data.store import Timeframe
    from tm.exec.engine import Engine, link_fills_to_decisions, write_blotter_and_ledger
    from tm.exec.simulator import PaperBroker
    from tm.instruments import get as get_instrument
    from tm.ledger import score, store

    from tm.design import store as design_store

    try:
        # Registry playbooks first, then Design Center drafts - a draft simulates through
        # the exact same engine loop as a built-in playbook.
        sl = design_store.resolve_sleeve(a.playbook)
    except (KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if a.symbols:
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    else:
        # The reachable subset, measured earlier: these are the ones that can hold one
        # position at the reference risk budget.
        default = {
            "s2_range_fade": ["M2K", "MCL", "M6E", "M6A", "MBT"],
            "s1_trend_follow": ["M6A", "M6E", "MET"],
        }
        syms = default.get(a.playbook, list(sl.universe[:3]))

    bad = [s for s in syms if s not in sl.universe]
    if bad:
        print(f"error: {bad} not in the {a.playbook} universe {list(sl.universe)}", file=sys.stderr)
        return 2

    equity = a.equity or float(risk_config()["capital"]["reference_equity_usd"])
    setup_tf, ctx_tf = Timeframe(sl.setup_tf), Timeframe(sl.context_tf)

    instruments = {s: get_instrument(s) for s in syms}
    try:
        feeds = {
            s: make_feed(
                a.source, inst, setup_tf, ctx_tf,
                regime=a.regime, seed=a.seed + i,
                n_bars=max(6000, (a.bars or 1500) + 2000),
            )
            for i, (s, inst) in enumerate(instruments.items())
        }
    except (NotImplementedError, FileNotFoundError) as e:
        print(f"\n{e}\n", file=sys.stderr)
        return 2

    broker = PaperBroker(equity=equity)
    clock = Clock(bar_minutes=setup_tf.minutes, speed=a.speed)
    env = capital_envelope()

    print()
    print("  Simulated trading run")
    print(f"  ledger     {led}")
    print(f"  playbook   {a.playbook}  ({sl.sleeve})")
    print(f"  symbols    {', '.join(syms)}")
    print(f"  feed       {next(iter(feeds.values())).source}")
    print(f"  timeframes context {ctx_tf.value} / setup {setup_tf.value}")
    print(f"  equity     ${equity:,.0f}   risk/trade {env.risk_base_pct:.2%} = ${equity * env.risk_base_pct:,.0f}")
    print(f"  pacing     {clock.describe()}")
    print(f"  specs      {'SIMULATED (unverified gate downgraded to a warning)' if not a.no_simulate_specs else 'ENFORCED (nothing will trade)'}")
    print()
    print("  Every decision row is marked code_version=SIM. Nothing here is a track record.")
    print()

    engine = Engine(
        sleeve=sl, instruments=instruments, feeds=feeds, broker=broker, clock=clock,
        simulate_specs=not a.no_simulate_specs, max_bars=a.bars, verbose=a.verbose,
    )

    t0 = __import__("time").monotonic()
    try:
        st = engine.run()
    except KeyboardInterrupt:
        print("\n  interrupted; flattening and scoring what is open\n")
        st = engine.state
    elapsed = __import__("time").monotonic() - t0

    link_fills_to_decisions(engine)
    n_shadow = engine.shadow_track()
    n_labelled = engine.flush_labels()
    n_orders, n_fills = write_blotter_and_ledger(engine)

    s = broker.summary()
    print("  " + "=" * 72)
    print(f"  {st.bars_processed} bars in {elapsed:.1f}s"
          + (f"  HALTED: {st.halt_reason}" if st.halted else ""))
    print("  " + "=" * 72)
    print(f"  decisions        {st.decisions:>8}   ({st.trades} trade, {st.no_trades} no-trade, {st.gate_blocked} gated)")
    print(f"  orders submitted {s['orders_submitted']:>8}   limits expired unfilled {s['limits_expired']}")
    print(f"  closed trades    {s['closed_trades']:>8}   still open {s['open_positions']}")
    print()
    if s["closed_trades"]:
        print(f"  realised PnL     ${s['realised_pnl']:>10,.2f}   ({s['return_pct']:+.2%} of starting equity)")
        print(f"  costs paid       ${s['total_costs']:>10,.2f}   {s['cost_pct_of_gross']:.1%} of gross activity")
        print(f"  expectancy       {s['expectancy_r']:>+10.3f}R  over {s['closed_trades']} trades")
        print(f"  win rate         {s['win_rate']:>10.1%}   best {s['best_r']:+.2f}R  worst {s['worst_r']:+.2f}R")
        pf = s["profit_factor"]
        print(f"  profit factor    {('n/a' if pf is None else format(pf, '.3f')):>10}")
        print(f"  exits            {s['exit_reasons']}")
        print(f"  falsifiers fired {s['falsifiers_fired']:>8} of {s['closed_trades']}")
    else:
        print("  No trade completed a round trip.")
    print()
    print(f"  labels written    {n_labelled} rows  "
          f"(outcome {s['closed_trades']}, counterfactual {n_shadow})")
    print(f"  ledger rows       decisions {store.count_rows('decisions.csv')}, "
          f"blotter {n_orders}, fills {n_fills}")

    cal = score.calibration()
    miss = score.miss_direction()
    print()
    print("  Calibration so far")
    print(f"    {cal.verdict}")
    if cal.sufficient:
        print(f"    Brier {cal.brier:.4f}   skill {cal.skill_score:+.3f}   "
              f"slope {'n/a' if cal.calibration_slope is None else format(cal.calibration_slope, '.3f')}"
              f"   n={cal.n_resolved}")
    print(f"    {miss.reading()}")
    print()
    print(f"  View it:  python tools/dashboard.py --ledger {led}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
