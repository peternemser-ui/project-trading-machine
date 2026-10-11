"""Decision-consistency checker. Enforces H1, H3, H5, H6, H10 and the S1-S4 form.

Catches the class of error where each field is individually plausible but the record as a whole
contradicts itself: a no-trade ruling carrying an order, a load-bearing CONVENTION tag beside a
transmitted ticket, a fired gate with no matching action. Those are the ones prose never catches,
because reading a row field by field makes every line look fine.
"""

from __future__ import annotations

from typing import Any

from tm.checkers.base import CheckResult, Checker, Severity, _bool, _num
from tm.ledger.schemas import Action, S2Tradeability


class DecisionChecker(Checker):
    name = "check_decision"

    def run(self, row: dict[str, Any]) -> CheckResult:
        action = str(row.get("action", "") or "").strip()
        s2 = str(row.get("s2_tradeability", "") or "").strip()
        has_order = (_num(row.get("size")) or 0) > 0

        # --- H3: a no-trade may never carry an order --------------------
        if action in (Action.NO_TRADE, Action.GATE_BLOCKED):
            self._check(
                not has_order,
                rule="H3", field="size",
                message=(
                    "a no_trade or gate_blocked ruling is carrying a non-zero size; the "
                    "decision and the order disagree about whether to trade"
                ),
                observed=row.get("size"), required="0 or empty",
            )
            self._check(
                not (_num(row.get("risk_currency")) or 0) > 0,
                rule="H3", field="risk_currency",
                message="an abstention is carrying risk",
                observed=row.get("risk_currency"), required="0 or empty",
            )

        # --- H1: load-bearing CONVENTION or MODEL-DEFAULT ---------------
        lb_conv = _bool(row.get("load_bearing_convention"))
        lb_dflt = _bool(row.get("load_bearing_model_default"))
        if lb_conv or lb_dflt:
            tag = "CONVENTION" if lb_conv else "MODEL-DEFAULT"
            self._check(
                action != Action.TRADE,
                rule="H1", field="load_bearing_convention",
                message=(
                    f"a load-bearing {tag} assumption is present and this is a trade. The rule "
                    f"is no trade, no weighing - not discount it. 'Obvious' is not a tag"
                ),
                observed=f"{tag} load-bearing, action={action}",
                required="action must not be trade",
            )

        # --- discrimination: undiscriminable means no trade -------------
        if _bool(row.get("undiscriminable")):
            self._check(
                action != Action.TRADE,
                rule="DS1", field="undiscriminable",
                message=(
                    "the record says the data does not discriminate between the competing "
                    "hypotheses, and this is still a trade. An alternative excluded only by a "
                    "lower prior is not excluded, however far ahead the leading hypothesis sits"
                ),
                observed=f"undiscriminable, action={action}",
            )

        n_hyp = _num(row.get("n_hypotheses")) or 0
        n_exc = _num(row.get("n_excluded_by_observable")) or 0
        if action == Action.TRADE:
            self._check(
                n_hyp >= 2,
                rule="DS2", field="n_hypotheses",
                message=(
                    "a trade must name at least one competing hypothesis. A thesis with no "
                    "named alternative has not been tested against anything"
                ),
                observed=n_hyp, required=">= 2",
            )
            self._check(
                n_exc >= n_hyp - 1,
                rule="DS3", field="n_excluded_by_observable",
                message=(
                    "not every competing hypothesis was excluded by an observable; the "
                    "remainder are excluded only by a lower prior, which is not exclusion"
                ),
                observed=f"{n_exc:.0f} excluded of {max(0, n_hyp - 1):.0f} needed",
            )

        # --- S1-S4 form completeness ------------------------------------
        s1 = str(row.get("s1_provenance", "") or "").strip()
        self._check(
            s1 in ("instrument_data", "imported_narrative"),
            rule="S1", field="s1_provenance",
            message="S1 provenance must be recorded",
            observed=s1 or None,
        )
        if s1 == "imported_narrative":
            self._check(
                action != Action.TRADE,
                rule="S1", field="s1_provenance",
                message=(
                    "an unanchored thesis imported from narrative or analogy is an immediate "
                    "no-trade; a thesis not derived from this instrument's own data is a story"
                ),
            )
        self._check(
            s2 in tuple(S2Tradeability),
            rule="S2", field="s2_tradeability",
            message="S2 must be one of the four tradeability options",
            observed=s2 or None, required=sorted(str(x) for x in S2Tradeability),
        )

        # The ruling and the action must agree.
        if s2 == S2Tradeability.TRADEABLE_AS_IS and action == Action.NO_TRADE:
            self._check(
                bool(str(row.get("gates_fired", "") or "").strip()),
                rule="DC1", field="action",
                message=(
                    "ruled tradeable as is, no trade was taken, and no gate fired. Something "
                    "refused silently, which rule H6 forbids"
                ),
            )
        if s2 in (S2Tradeability.NOT_TRADEABLE, S2Tradeability.ALREADY_IN_PRICE):
            self._check(
                action != Action.TRADE,
                rule="DC2", field="action",
                message=f"ruled {s2} and yet traded",
                observed=f"s2={s2}, action={action}",
            )
        if s2 == S2Tradeability.CLOSE_WITH_FIX:
            self._check(
                bool(str(row.get("s2_fix_description", "") or "").strip()),
                rule="S2", field="s2_fix_description",
                message=(
                    "a 'close, tradeable IF' ruling must state the one minor AND critical fix. "
                    "If the fix changes what you are betting on it is a no-trade, not Close"
                ),
            )

        # --- H6: a fired gate produces no order and a logged row --------
        gates = str(row.get("gates_fired", "") or "").strip()
        named = [g for g in gates.split(";") if g.strip()]
        if gates:
            self._check(
                action in (Action.GATE_BLOCKED, Action.NO_TRADE),
                rule="H6", field="gates_fired",
                message=(
                    "a gate fired and the action is still a trade. A fired gate produces no "
                    "order and a logged row naming the gate, never a silent override"
                ),
                observed=f"gates={gates}, action={action}",
            )
            n_declared = _num(row.get("n_gates_fired"))
            self._check(
                n_declared == len(named),
                rule="H6", field="n_gates_fired",
                message="the declared gate count does not match the named gates",
                observed=n_declared, required=len(named),
                severity=Severity.WARNING,
            )
        if action == Action.GATE_BLOCKED:
            self._check(
                bool(gates),
                rule="H6", field="gates_fired",
                message="blocked by a gate but no gate is named; the row records a silent skip",
            )

        # --- H5: a sub-one computed size must not become a trade --------
        raw = _num(row.get("size_computed_raw"))
        if raw is not None and 0 < raw < 1 and action == Action.TRADE:
            self._check(
                False,
                rule="H5", field="size_computed_raw",
                message=(
                    "the computed size was below one contract and a trade was taken anyway. "
                    "Rounding up is how a small account quietly multiplies its risk"
                ),
                observed=raw,
            )

        # --- tolerance band (pitfall P-023) -----------------------------
        if action == Action.TRADE and str(row.get("survives_both_edges", "") or "").strip():
            self._check(
                _bool(row.get("survives_both_edges")),
                rule="TB1", field="survives_both_edges",
                message=(
                    "the decision does not survive both edges of its own tolerance band, so an "
                    "estimate is load-bearing. A range does not rescue an uncertain read"
                ),
            )

        # --- probability present and in range ---------------------------
        p = _num(row.get("probability"))
        if self._check(
            p is not None,
            rule="PR1", field="probability",
            message=(
                "every decision carries a stated probability; without it the decision cannot "
                "enter the calibration ledger and is unscoreable"
            ),
        ):
            self._check(
                0.0 <= float(p) <= 1.0,
                rule="PR1", field="probability",
                message="probability outside [0, 1]", observed=p,
            )

        # --- H10: a blind direction mismatch is evidence, not a tie -----
        if str(row.get("mismatch_type", "") or "").strip() == "direction":
            self._check(
                action != Action.TRADE,
                rule="H10", field="mismatch_type",
                message=(
                    "the blind verifier disagreed on direction and a trade was taken. "
                    "Disagreement between two competent independent solves is affirmative "
                    "evidence that the data does not discriminate - not a tie to break, and "
                    "not a case for the more senior seat"
                ),
            )

        # --- provenance for the audit trail -----------------------------
        for fld, rule in (
            ("decision_id", "AU1"),
            ("risk_config_hash", "AU2"),
            ("code_version", "AU3"),
        ):
            self._check(
                bool(str(row.get(fld, "") or "").strip()),
                rule=rule, field=fld,
                message=(
                    f"{fld} is required so the decision can be traced to the exact code and "
                    f"mandate that produced it"
                ),
                severity=Severity.WARNING,
            )

        return self._result()


def check_decision(row: dict[str, Any]) -> CheckResult:
    return DecisionChecker().run(row)
