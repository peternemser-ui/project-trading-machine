"""Checker framework. Module 7.

The governing principle, and the reason this package exists at all:

> **A hygiene rule that lives only in prose keeps getting violated. Enforce it with a script
> that exits non-zero.**

Until this package existed, every hard rule H1-H15 in the doctrine was marked `[PROSE-ONLY]`,
which is an honest label for "aspirational". A checker turns a sentence into an assertion.

Two properties are non-negotiable:

1. **A failure blocks.** `Verdict.BLOCK` means the order is not transmitted. There is no
   `--force`, and no override path that does not write a logged row.
2. **A failure names itself.** Every finding carries the rule id, the field, the observed value
   and what was required. "Ticket rejected" is useless; "H4: size 2 does not equal the computed
   1 (raw 1.43); rounding up doubles intended risk" is actionable.

Checkers contain no LLM and no judgement. If a rule cannot be expressed as a computation over
the decision record, it does not belong here — it belongs in the doctrine marked `[PROSE-ONLY]`
so the gap stays visible rather than being assumed closed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    PASS = "pass"
    WARN = "warn"  # recorded, does not block
    BLOCK = "block"  # order is not transmitted


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class Finding:
    """One rule violation, with everything needed to act on it."""

    rule: str  # the doctrine rule id, e.g. "H4", or a checker-local id
    checker: str
    severity: Severity
    field: str
    message: str
    observed: Any = None
    required: Any = None

    @property
    def blocks(self) -> bool:
        return self.severity is Severity.CRITICAL

    def explain(self) -> str:
        bits = [f"[{self.rule}] {self.field}: {self.message}"]
        if self.observed is not None:
            bits.append(f"observed {self.observed!r}")
        if self.required is not None:
            bits.append(f"required {self.required!r}")
        return " — ".join(bits)


@dataclass(frozen=True, slots=True)
class CheckResult:
    """A checker's complete output."""

    checker: str
    findings: tuple[Finding, ...] = field(default=())
    checks_run: int = 0

    @property
    def verdict(self) -> Verdict:
        if any(f.blocks for f in self.findings):
            return Verdict.BLOCK
        if self.findings:
            return Verdict.WARN
        return Verdict.PASS

    @property
    def passed(self) -> bool:
        return self.verdict is Verdict.PASS

    @property
    def transmits(self) -> bool:
        """Whether an order may be sent. The only question that matters at the router."""
        return self.verdict is not Verdict.BLOCK

    def blocking(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.blocks)

    def rules_fired(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for f in self.findings:
            seen.setdefault(f.rule, None)
        return tuple(seen)

    def explain(self) -> str:
        if self.passed:
            return f"{self.checker}: PASS ({self.checks_run} checks)"
        head = f"{self.checker}: {self.verdict.value.upper()} ({len(self.findings)} of {self.checks_run})"
        return head + "\n" + "\n".join("  " + f.explain() for f in self.findings)


@dataclass(frozen=True, slots=True)
class CheckSuite:
    """The combined verdict of every checker that ran.

    This is what the router consults. ``transmits`` is false if **any** checker blocked.
    """

    results: tuple[CheckResult, ...]

    @property
    def verdict(self) -> Verdict:
        if any(r.verdict is Verdict.BLOCK for r in self.results):
            return Verdict.BLOCK
        if any(r.verdict is Verdict.WARN for r in self.results):
            return Verdict.WARN
        return Verdict.PASS

    @property
    def transmits(self) -> bool:
        return self.verdict is not Verdict.BLOCK

    @property
    def checks_run(self) -> int:
        return sum(r.checks_run for r in self.results)

    def all_findings(self) -> tuple[Finding, ...]:
        return tuple(f for r in self.results for f in r.findings)

    def blocking(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.all_findings() if f.blocks)

    def gate_names(self) -> str:
        """Semicolon-separated rule ids, for the ``gates_fired`` ledger column (rule H6)."""
        seen: dict[str, None] = {}
        for f in self.blocking():
            seen.setdefault(f"{f.rule}:{f.field}", None)
        return ";".join(seen)

    def explain(self) -> str:
        return "\n".join(r.explain() for r in self.results)

    def summary(self) -> str:
        n_block = len(self.blocking())
        if self.transmits:
            w = len(self.all_findings())
            return (
                f"{self.checks_run} checks across {len(self.results)} checkers: PASS"
                + (f" with {w} warning(s)" if w else "")
            )
        return (
            f"{self.checks_run} checks across {len(self.results)} checkers: "
            f"BLOCKED by {n_block} finding(s) — " + "; ".join(
                f"{f.rule}/{f.field}" for f in self.blocking()[:4]
            )
        )


class Checker:
    """Base class. Subclasses accumulate findings and return a CheckResult."""

    name: str = ""

    def __init__(self) -> None:
        self._findings: list[Finding] = []
        self._n = 0

    def _check(
        self,
        ok: bool,
        *,
        rule: str,
        field: str,
        message: str,
        severity: Severity = Severity.CRITICAL,
        observed: Any = None,
        required: Any = None,
    ) -> bool:
        """Record one check. Returns ``ok`` so callers can short-circuit on it."""
        self._n += 1
        if not ok:
            self._findings.append(
                Finding(
                    rule=rule, checker=self.name, severity=severity, field=field,
                    message=message, observed=observed, required=required,
                )
            )
        return ok

    def _result(self) -> CheckResult:
        return CheckResult(checker=self.name, findings=tuple(self._findings), checks_run=self._n)


def _num(v: Any) -> float | None:
    """Parse a value that may arrive as a string from a CSV row."""
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("true", "yes", "1")
