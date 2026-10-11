"""The five deterministic checkers. Module 7.

    check_gates     the gate panel, computed from data, no LLM
    check_brief     blindness; REFUSES to emit a contaminated brief
    check_thesis    falsifiability and the no-eyeballed-numbers rule
    check_ticket    the will-not-transmit linter
    check_decision  internal consistency of the decision record

Run all five in the loop and in CI. A failure blocks transmission, with no override path that
does not leave a logged row.
"""

from __future__ import annotations

from tm.checkers.base import CheckResult, Checker, CheckSuite, Finding, Severity, Verdict
from tm.checkers.check_brief import Brief, BriefRefused, check_brief, emit_brief
from tm.checkers.check_decision import check_decision
from tm.checkers.check_gates import GateInputs, asset_class_for, check_gates
from tm.checkers.check_thesis import check_thesis, check_thesis_row
from tm.checkers.check_ticket import Ticket, check_ticket, ticket_from_row

__all__ = [
    "Brief", "BriefRefused", "CheckResult", "CheckSuite", "Checker", "Finding",
    "GateInputs", "Severity", "Ticket", "Verdict", "asset_class_for", "check_brief",
    "check_decision", "check_gates", "check_thesis", "check_thesis_row", "check_ticket",
    "emit_brief", "ticket_from_row",
]
