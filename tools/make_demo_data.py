"""Generate a clearly-marked synthetic demo dataset for the dashboard.

**This data is fake.** It exists so the dashboard can be seen working before any real decisions
have been made. Every row it writes carries ``playbook`` prefixed ``demo_`` and
``code_version`` set to ``SYNTHETIC-DEMO``, and the dashboard shows a persistent banner whenever
it finds any such row. Nothing here is a backtest result and nothing here is evidence.

It writes to ``TM_LEDGER_ROOT`` if set, so you can keep the demo entirely out of the real
ledger:

    TM_LEDGER_ROOT=./demo python tools/make_demo_data.py
    python tools/dashboard.py --ledger ./demo

Written with deliberately imperfect statistics, because a demo where everything looks healthy
teaches nothing about reading the panels. As generated it shows a calibration slope around 1.25
(under-confident), a 59% win rate on a NEGATIVE expectancy -- the pitfall P-039 shape -- and an
83.9% abstention rate with the error mass on the skipped-good-trade side.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tm.config import capital_envelope, risk_config  # noqa: E402
from tm.instruments import get as get_instrument  # noqa: E402
from tm.ledger import store  # noqa: E402
from tm.ledger.schemas import Action, ProcessLabel, S2Tradeability, Tier  # noqa: E402
from tm.validate import trials  # noqa: E402

DEMO_MARKER = "SYNTHETIC-DEMO"

PLAYBOOKS = [
    ("demo_s2_meanrev", "S2_mean_reversion", ["M2K", "MCL", "M6E", "MET", "BTI"]),
    ("demo_s1_trend", "S1_trend", ["BTI", "ETI", "M6A", "M6E"]),
]

GATES = [
    ("spec_not_verified", 34),
    ("size_rounds_to_zero", 21),
    ("event_blackout", 14),
    ("open_heat_breach", 9),
    ("edge_below_cost_floor", 8),
    ("max_positions_per_cluster_reached", 6),
    ("stale_quote", 5),
    ("cluster_heat_breach", 4),
    ("crypto_spot_below_min_order", 3),
    ("cross_vendor_disagreement", 2),
]


def _probability(rng: random.Random, truth: int) -> float:
    """A deliberately miscalibrated forecast.

    Beta-drawn by outcome then stretched away from 0.5, which combined with the abstention base
    rate yields a calibration slope near 1.25 -- readably *under*-confident. A demo with perfect
    calibration makes the panel look decorative.
    """
    base = rng.betavariate(5, 2) if truth else rng.betavariate(2, 5)
    stretched = 0.5 + (base - 0.5) * 1.25
    return min(0.97, max(0.03, stretched))


def generate(n_decisions: int, seed: int, days: int) -> dict[str, int]:
    rng = random.Random(seed)
    env = capital_envelope()
    equity = float(risk_config()["capital"]["reference_equity_usd"])
    start = datetime.now(UTC) - timedelta(days=days)

    store.ensure_all()
    counts = {"trade": 0, "no_trade": 0, "gate_blocked": 0}

    # A gate-fire pool, drawn without replacement so the gate wall has a realistic shape.
    gate_pool: list[str] = []
    for g, k in GATES:
        gate_pool.extend([g] * k)
    rng.shuffle(gate_pool)
    gi = 0

    for i in range(n_decisions):
        ts = start + timedelta(hours=i * (days * 24 / max(1, n_decisions)))
        pb_name, sleeve, syms = PLAYBOOKS[i % len(PLAYBOOKS)]
        sym = rng.choice(syms)
        inst = get_instrument(sym)
        did = f"{ts:%Y%m%dT%H%M%S}-demo{i:04d}"

        # The abstention profile: roughly 80% no-trade, matching the loss function.
        roll = rng.random()
        if roll < 0.42:
            action, s2 = Action.GATE_BLOCKED, S2Tradeability.NOT_TRADEABLE
        elif roll < 0.80:
            action, s2 = Action.NO_TRADE, rng.choice(
                [S2Tradeability.NOT_TRADEABLE, S2Tradeability.ALREADY_IN_PRICE]
            )
        else:
            action, s2 = Action.TRADE, S2Tradeability.TRADEABLE_AS_IS

        side = rng.choice(["long", "short"])
        entry = inst.round_to_tick(inst.indicative_price_usd * rng.uniform(0.96, 1.04))
        atr = entry * rng.uniform(0.002, 0.006)
        stop = inst.round_to_tick(entry - 2.0 * atr if side == "long" else entry + 2.0 * atr)
        target = inst.round_to_tick(entry + 4.0 * atr if side == "long" else entry - 4.0 * atr)
        rpc = inst.risk_per_contract(entry, stop)
        size = max(0, int((equity * env.risk_base_pct) // rpc)) if rpc > 0 else 0
        raw = (equity * env.risk_base_pct) / rpc if rpc > 0 else 0.0

        gates = ""
        if action == Action.GATE_BLOCKED:
            k = rng.choice([1, 1, 1, 2])
            picks = []
            for _ in range(k):
                if gi < len(gate_pool):
                    picks.append(gate_pool[gi])
                    gi += 1
            gates = ";".join(dict.fromkeys(picks)) or "spec_not_verified"
        elif action == Action.NO_TRADE and rng.random() < 0.25:
            gates = "edge_below_cost_floor"

        horizon = ts + timedelta(hours=rng.choice([6, 12, 24, 48]))
        # The last few decisions stay unresolved, so the chase report has something in it.
        resolvable = i < n_decisions - 9

        row: dict[str, object] = {
            "decision_id": did,
            "ts_utc": ts,
            "ts_local": ts,
            "schema_version": "1.0.0",
            "risk_config_hash": env.config_hash,
            "code_version": DEMO_MARKER,
            "playbook": pb_name,
            "playbook_version": "0.1.0-demo",
            "sleeve": sleeve,
            "tier": Tier.FAST if rng.random() < 0.75 else Tier.FULL,
            "symbol": sym,
            "con_id": "",
            "sec_type": inst.sec_type,
            "exchange": inst.exchange,
            "cluster": inst.cluster,
            "session_state": rng.choice(["open_liquid", "open_overnight", "open_thin"]),
            "scan_id": f"scan-{ts:%Y%m%d}-{i // 8:02d}",
            "scan_universe_size": 14,
            "scan_rank": rng.randint(1, 14),
            "s1_provenance": "instrument_data",
            "s2_tradeability": s2,
            "s3_data_dependent": "true",
            "s4_structure_class": "probabilistic",
            "n_data_verified": rng.randint(4, 11),
            "n_rule_stated": rng.randint(1, 4),
            "n_convention": 0 if action == Action.TRADE else rng.randint(0, 2),
            "n_model_default": 0 if action == Action.TRADE else rng.randint(0, 1),
            "load_bearing_convention": action != Action.TRADE and rng.random() < 0.22,
            "load_bearing_model_default": action != Action.TRADE and rng.random() < 0.10,
            "obvious_answer_inversion": "crowd reads the range edge as a breakout",
            "model_default_test": "a momentum screen with no abstention option would go long here",
            "inference_limit": f"thesis unsupported below {stop:.4g}",
            "n_hypotheses": rng.randint(2, 4),
            "n_excluded_by_observable": rng.randint(0, 3),
            "undiscriminable": action != Action.TRADE and rng.random() < 0.35,
            "mtf_context_state": rng.choice(["range", "up", "down"]),
            "mtf_setup_state": rng.choice(["range", "up", "down"]),
            "mtf_trigger_state": rng.choice(["range", "up", "down"]),
            "mtf_aligned": action == Action.TRADE,
            "regime": rng.choice(["range", "trend", "transition"]),
            "regime_confidence": round(rng.uniform(0.4, 0.9), 3),
            "action": action,
            "gates_fired": gates,
            "n_gates_fired": len([g for g in gates.split(";") if g]),
            "gate_class_blocking": gates.split(";")[0] if gates else "",
            "probability_source": "computed",
            "falsifier_observable": rng.choice(
                ["dev_atr", "donchian_pos", "efficiency_ratio", "zscore", "tsmom_vol_scaled"]
            ),
            "falsifier_level": stop,
            "falsifier_horizon_utc": horizon,
            "tolerance_band_low": round(entry * 0.999, 6),
            "tolerance_band_high": round(entry * 1.001, 6),
            "survives_both_edges": "true",
        }

        if action == Action.TRADE:
            counts["trade"] += 1
            # Negative-skew payoff: more winners than losers, losers larger. The shape the
            # mean-reversion sleeve actually produces, and the one pitfall P-039 warns about.
            won = rng.random() < 0.63
            truth = 1 if won else 0
            r_mult = rng.uniform(0.6, 1.8) if won else -rng.uniform(0.9, 3.1)
            row.update(
                {
                    "side": side,
                    "entry_type": "limit",
                    "entry_price": entry,
                    "size": size,
                    "size_computed_raw": round(raw, 6),
                    "stop_price": stop,
                    "target_price": target,
                    "trail_rule": "atr_2.0_after_1R",
                    "time_stop_utc": horizon,
                    "max_hold_minutes": int((horizon - ts).total_seconds() / 60),
                    "risk_currency": round(size * rpc, 2),
                    "risk_pct_portfolio": round(size * rpc / equity, 6),
                    "r_multiple_target": 2.0,
                    "tif": "GTC",
                    "modelled_cost_currency": round(inst.round_trip_cost() * max(size, 1), 2),
                    "edge_to_cost_ratio": round(rng.uniform(2.0, 6.5), 2),
                    "probability": round(_probability(rng, truth), 4),
                }
            )
            if resolvable:
                row.update(
                    {
                        "process_label": ProcessLabel.CONFIRMED if won else ProcessLabel.REFUTED,
                        "falsifier_outcome": "not_fired" if won else "fired",
                        "falsifier_resolved_utc": horizon,
                        "outcome_r": round(r_mult, 4),
                        "outcome_mae_r": round(-abs(rng.uniform(0.1, 0.9)), 4),
                        "outcome_mfe_r": round(abs(rng.uniform(0.3, 2.2)), 4),
                        "slippage_vs_model_ticks": round(rng.gauss(0.35, 0.5), 3),
                    }
                )
        else:
            counts[str(action)] += 1
            # `truth` is "would the thesis have worked", matching the scorer's single
            # definition of `probability`. About 28% of abstentions turn out to have skipped a
            # good trade, which is what puts a readable number in the over-abstention channel.
            truth = 1 if rng.random() < 0.28 else 0
            row["probability"] = round(_probability(rng, truth), 4)
            if resolvable:
                row["counterfactual_r"] = round(
                    rng.uniform(0.3, 2.0) if truth else -rng.uniform(0.2, 2.4), 4
                )
                row["counterfactual_resolved_utc"] = horizon

        if rng.random() < 0.10:
            row["operator_comment"] = rng.choice(
                [
                    "tape looked thin into the close",
                    "second verifier disagreed on direction - stood down",
                    "already-in-price: the move happened on the release",
                    "gate fired before I had a view; agree with it",
                ]
            )
        if rng.random() < 0.06:
            row["pitfall_citations"] = rng.choice(["P-019", "P-021", "P-020;P-023", "P-039"])

        store.append_row("decisions.csv", row)

    # Trial history, so the DSR bar on the validation panel is a real number.
    for pb_name, _, _ in PLAYBOOKS:
        for k in range(rng.randint(18, 40)):
            trials.record(
                pb_name,
                {"variant": k, "atr_mult": round(1.0 + 0.25 * (k % 9), 2), "lookback": 20 + 5 * (k % 7)},
                in_sample_sharpe=round(rng.gauss(0.045, 0.030), 5),
                oos_sharpe=round(rng.gauss(0.015, 0.035), 5),
                n_trades=rng.randint(80, 600),
                cost_multiplier=1.0,
                outcome=trials.TrialOutcome.ABANDONED if k else trials.TrialOutcome.EVALUATED,
                notes=DEMO_MARKER,
                now=start + timedelta(days=k % max(1, days)),
            )

    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--decisions", type=int, default=180)
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--seed", type=int, default=20261011)
    ap.add_argument("--force", action="store_true", help="append even if rows already exist")
    a = ap.parse_args()

    existing = store.count_rows("decisions.csv")
    if existing and not a.force:
        print(f"decisions.csv already has {existing} row(s) at {store.ledger_path('decisions.csv')}")
        print("Refusing to mix synthetic demo rows into an existing ledger.")
        print("Either set TM_LEDGER_ROOT to a scratch directory, or pass --force.")
        return 2

    print(f"Writing synthetic demo data to {store.ledger_path('decisions.csv').parent}")
    counts = generate(a.decisions, a.seed, a.days)
    print(f"  decisions : {sum(counts.values())}  {counts}")
    print(f"  trials    : {trials.count()}")
    print()
    print("THIS DATA IS FAKE. Every row is marked code_version=SYNTHETIC-DEMO and the")
    print("dashboard will show a persistent banner while any such row is present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
