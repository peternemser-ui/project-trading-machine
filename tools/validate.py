"""Validation harness CLI.

Two modes:

``--self-test``
    Phase 1 acceptance test 3. Runs the harness against a panel of pure noise and a panel with
    one genuine planted edge, and checks that the noise is **rejected** and the edge
    **accepted**. Validating the validator before trusting it on your own ideas is the cheapest
    real check in the build, and a harness that cannot detect a known-fake edge cannot be
    trusted on a real one.

``--playbook <name>``
    Validate a registered playbook: walk-forward, purged CV, CPCV/PBO, Deflated Sharpe, and the
    cost-stress sweep, against the thresholds pre-registered in ``config/risk.yml``. The trial
    count comes from ``trials.csv`` and includes every abandoned variant (rule H12).

    Not yet wired to real playbooks: none exist. Phase 3 supplies them. Running this mode today
    reports that honestly rather than inventing a result.

    python tools/validate.py --self-test
    python tools/validate.py --self-test --panels 12 --verbose
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tm.config import risk_config  # noqa: E402
from tm.validate.metrics import deflated_sharpe_ratio, performance_report, sharpe_stats  # noqa: E402
from tm.validate.pbo import probability_of_backtest_overfitting  # noqa: E402

T_OBS, N_VAR = 2000, 100


def _thresholds() -> dict[str, float]:
    v = risk_config()["validation"]
    return {
        "dsr": float(v["dsr_threshold_promote"]),
        "pbo": float(v["pbo_threshold_promote"]),
        "retention": float(v["oos_retention_promote"]),
    }


def _evaluate(X: np.ndarray, label: str, th: dict[str, float], verbose: bool) -> dict:
    """Run the full gate set on a (T x N) panel and report pass/fail per gate."""
    sr_all = X.mean(axis=0) / X.std(axis=0, ddof=1)
    best = int(sr_all.argmax())
    st = sharpe_stats(X[:, best], periods_per_year=252.0)
    d = deflated_sharpe_ratio(X[:, best], n_trials=N_VAR, trial_sharpes=sr_all, periods_per_year=252.0)
    p = probability_of_backtest_overfitting(X, n_blocks=16)

    gates = {
        "DSR": (d.dsr, th["dsr"], d.dsr >= th["dsr"], ">="),
        "PBO": (p.pbo, th["pbo"], p.pbo <= th["pbo"], "<="),
        "OOS retention": (p.degradation, th["retention"], p.degradation >= th["retention"], ">="),
    }
    promoted = all(g[2] for g in gates.values())

    print(f"\n{label}")
    print(f"  in-sample winner      variant {best}, Sharpe {st.sharpe_annual:.3f}/yr "
          f"(skew {st.skew:+.3f}, kurtosis {st.kurtosis:.3f})")
    print(f"  deflation bar         {d.expected_max_sharpe_annual:.3f} Sharpe/yr across "
          f"{d.n_trials} trials")
    for name, (val, bar, ok, op) in gates.items():
        mark = "PASS" if ok else "FAIL"
        print(f"  {name:<21s} {val:>8.4f}  {op} {bar:<6.2f}  {mark}")
    print(f"  winner repeated OOS   {p.winner_repeat_rate:.1%} (chance {1/N_VAR:.1%})")
    print(f"  VERDICT               {'PROMOTE' if promoted else 'REJECT'}")
    if verbose:
        print(f"    {d.explain()}")
        print(f"    {p.explain()}")
        print(f"    {performance_report(X[:, best])}")
    return {"promoted": promoted, "dsr": d.dsr, "pbo": p.pbo, "retention": p.degradation}


def self_test(panels: int, verbose: bool) -> int:
    th = _thresholds()
    print("=" * 78)
    print("VALIDATING THE VALIDATOR")
    print("=" * 78)
    print(f"Thresholds from config/risk.yml: DSR >= {th['dsr']}, PBO <= {th['pbo']}, "
          f"OOS retention >= {th['retention']}")
    print(f"Panels: {T_OBS} observations x {N_VAR} variants, {panels} seeds per case.\n")
    print("A harness that cannot reject a KNOWN-FAKE edge cannot be trusted on a real one.")

    failures: list[str] = []

    # --- Case A: pure noise. Must be rejected. --------------------------
    print("\n" + "-" * 78)
    print("CASE A -- PURE NOISE. No edge exists by construction. Must be REJECTED.")
    print("-" * 78)
    null_results = []
    for i in range(panels):
        seed = 1000 + i
        X = np.random.default_rng(seed).normal(0.0, 0.01, size=(T_OBS, N_VAR))
        r = _evaluate(X, f"seed {seed}", th, verbose and i == 0)
        null_results.append(r)
        if r["promoted"]:
            failures.append(f"noise panel seed {seed} was PROMOTED (dsr={r['dsr']:.4f}, pbo={r['pbo']:.4f})")

    # --- Case B: one genuine edge. Must be accepted. --------------------
    print("\n" + "-" * 78)
    print("CASE B -- ONE GENUINE PERSISTENT EDGE. Must be ACCEPTED.")
    print("-" * 78)
    edge_results = []
    for i in range(min(panels, 4)):
        seed = 99 + i
        rng = np.random.default_rng(seed)
        X = rng.normal(0.0, 0.01, size=(T_OBS, N_VAR))
        X[:, 42] = rng.normal(0.0022, 0.01, T_OBS)
        r = _evaluate(X, f"seed {seed}", th, verbose and i == 0)
        edge_results.append(r)
        if not r["promoted"]:
            failures.append(f"real-edge panel seed {seed} was REJECTED (dsr={r['dsr']:.4f}, pbo={r['pbo']:.4f})")

    # --- Null distribution summary --------------------------------------
    print("\n" + "=" * 78)
    print("NULL DISTRIBUTION (what 'no edge' looks like)")
    print("=" * 78)
    for key, name in (("dsr", "DSR"), ("pbo", "PBO"), ("retention", "OOS retention")):
        vals = np.array([r[key] for r in null_results])
        print(f"  {name:<15s} min {vals.min():>8.4f}  median {np.median(vals):>8.4f}  max {vals.max():>8.4f}")
    print("\n  Theory requires PBO to centre on 0.50 under the null. "
          f"Measured median: {np.median([r['pbo'] for r in null_results]):.4f}")

    print("\nREAL-EDGE RESULTS")
    for key, name in (("dsr", "DSR"), ("pbo", "PBO"), ("retention", "OOS retention")):
        vals = np.array([r[key] for r in edge_results])
        print(f"  {name:<15s} min {vals.min():>8.4f}  median {np.median(vals):>8.4f}  max {vals.max():>8.4f}")

    print("\n" + "=" * 78)
    if failures:
        print(f"SELF-TEST FAILED -- {len(failures)} problem(s):")
        for f in failures:
            print(f"  {f}")
        print("\nThe harness is NOT trustworthy. Do not validate a real playbook until this passes.")
        return 1
    print(f"SELF-TEST PASSED -- {panels} noise panels rejected, "
          f"{len(edge_results)} real-edge panels accepted.")
    print("The harness separates a known-fake edge from a known-real one at the pre-registered")
    print("thresholds. It is fit to evaluate a real playbook.")
    print("=" * 78)
    return 0


def validate_playbook(name: str) -> int:
    from tm.config import project_root
    from tm.validate import trials

    pb = project_root() / "playbooks" / f"{name}.md"
    if not pb.exists():
        existing = sorted(p.stem for p in (project_root() / "playbooks").glob("*.md"))
        print(f"error: no playbook spec at playbooks/{name}.md", file=sys.stderr)
        print(f"  registered playbooks: {existing if existing else '(none yet)'}", file=sys.stderr)
        print("", file=sys.stderr)
        print("  No playbooks exist yet. Phase 3 builds the trend and mean-reversion sleeves;", file=sys.stderr)
        print("  until then there is nothing to validate. Run --self-test to confirm the", file=sys.stderr)
        print("  harness itself is sound.", file=sys.stderr)
        return 2

    h = trials.history(name)
    print(f"playbook {name}: {h.explain()}")
    print("\nPhase 3 wires the sleeve backtests into this path. Not yet implemented.")
    return 2


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--self-test", action="store_true", help="validate the validator")
    g.add_argument("--playbook", type=str, help="validate a registered playbook")
    ap.add_argument("--panels", type=int, default=6, help="seeds per case in the self-test")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test(a.panels, a.verbose)
    return validate_playbook(a.playbook)


if __name__ == "__main__":
    raise SystemExit(main())
