"""Falsifiability linter. Enforces H8 and H11.

Two jobs:

1. **The thesis must be falsifiable.** It has to name an observable and a time. "Due for a
   bounce" and "should resume its uptrend" are banned outright: they cannot be wrong, so they
   cannot be scored, so they teach nothing and they accumulate forever.
2. **Seats never estimate a number from a chart (H8).** Any numeric claim must correspond to a
   computed feature. An LLM reading a price level off an image reproduces exactly the
   hallucination failure the whole architecture exists to catch.
"""

from __future__ import annotations

import re
from typing import Any

from tm.checkers.base import CheckResult, Checker, Severity

#: Phrases asserting a direction with no observable and no horizon. Banned rather than
#: discouraged, because each one is unfalsifiable by construction.
BANNED_PHRASES: tuple[str, ...] = (
    "due for a bounce",
    "due for a pullback",
    "has to come back",
    "cannot go lower",
    "cannot go higher",
    "should resume",
    "will resume",
    "bound to revert",
    "has to revert",
    "must revert",
    "looks like it wants to",
    "feels like",
    "gut says",
    "obviously going",
    "clearly going",
    "guaranteed",
    "risk free",
    "risk-free",
    "always bounces",
    "never breaks",
    "oversold so it will",
    "overbought so it will",
)

#: References to the book, to PnL, or to other seats. In a thesis each is contamination: the
#: position and the other seats' views are not evidence about the market.
CONTAMINATION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(my|our|the)\s+(position|book|exposure)\b", "references the current book"),
    (r"\b(p\s*&\s*l|pnl|profit and loss)\b", "references PnL state"),
    (r"\b(analyst|drafter|verifier|reviewer)\b", "references another seat"),
    (r"\balready (long|short)\b", "references an existing position"),
    # "averaging" as well as "average"/"avg": the gerund is the form people actually write,
    # and the narrower pattern let "averaging down here" through.
    (r"\b(averag(e|ing)|avg) (down|up)\b", "proposes averaging into a loser (pitfall P-007)"),
    (r"\bneeds? (this|it) to work\b", "states a need rather than an observation"),
    (r"\bmake back\b", "frames the trade as recovering a prior loss"),
    (r"\bdown on the (day|week|month)\b", "references PnL state"),
    # R-denominated or percentage PnL: "down 3R on the week", "up 2% today". The prose-only
    # pattern above missed the numeric form, which is the one a trader is far more likely to
    # write.
    (r"\b(up|down)\s+\d+(\.\d+)?\s*(r|%|pct)\b", "references PnL state"),
)


class ThesisChecker(Checker):
    name = "check_thesis"

    def run(
        self,
        thesis: str,
        *,
        falsifier_observable: str = "",
        falsifier_horizon: str = "",
        known_features: set[str] | None = None,
        numeric_claims: dict[str, float] | None = None,
    ) -> CheckResult:
        from tm.features.features import REGISTRY as FEATURES

        features = known_features if known_features is not None else set(FEATURES)
        raw = thesis or ""
        text = raw.lower()

        self._check(
            bool(text.strip()),
            rule="TH1", field="thesis", message="the thesis is empty",
        )

        # --- banned unfalsifiable phrasing ------------------------------
        for phrase in BANNED_PHRASES:
            self._check(
                phrase not in text,
                rule="TH2", field="thesis",
                message=(
                    f"banned phrase {phrase!r}: it asserts a direction with no observable and "
                    f"no horizon, so it can never be wrong and can never be scored"
                ),
                observed=phrase,
            )

        # --- contamination ----------------------------------------------
        for pattern, why in CONTAMINATION_PATTERNS:
            self._check(
                re.search(pattern, text) is None,
                rule="TH3", field="thesis",
                message=(
                    f"thesis {why}; the book and the other seats are not evidence about the "
                    f"market"
                ),
                observed=pattern,
            )

        # --- H11: observable and horizon --------------------------------
        if self._check(
            bool(falsifier_observable.strip()),
            rule="H11", field="falsifier_observable",
            message="the falsifier must name an observable",
        ):
            self._check(
                falsifier_observable in features,
                rule="H11", field="falsifier_observable",
                message=(
                    "the named observable is not a computed feature, so the falsifier can "
                    "never be adjudicated and the decision can never be scored"
                ),
                observed=falsifier_observable,
                required="a feature_id present in features.REGISTRY",
            )
        self._check(
            bool(falsifier_horizon.strip()),
            rule="H11", field="falsifier_horizon_utc",
            message="the falsifier must name a time by which it resolves",
        )

        # --- H8: numbers come from features -----------------------------
        if numeric_claims:
            for claim in numeric_claims:
                self._check(
                    claim in features,
                    rule="H8", field="numeric_claims",
                    message=(
                        "a numeric claim does not correspond to a computed feature. Seats never "
                        "estimate a number from a chart; all numerics come from features.py"
                    ),
                    observed=claim,
                )

        # A bare decimal price level in the prose is a smell: usually eyeballed. Warning rather
        # than blocking, because a cited feature value legitimately appears this way.
        for lit in re.findall(r"\b\d{3,}\.\d+\b", raw)[:5]:
            self._check(
                False,
                rule="H8", field="thesis",
                message=(
                    "a literal price level appears in the prose. If it came from a feature, "
                    "cite the feature id; if it was read off a chart it is a hallucination risk"
                ),
                observed=lit,
                severity=Severity.WARNING,
            )

        return self._result()


def check_thesis(
    thesis: str,
    *,
    falsifier_observable: str = "",
    falsifier_horizon: str = "",
    numeric_claims: dict[str, float] | None = None,
) -> CheckResult:
    return ThesisChecker().run(
        thesis,
        falsifier_observable=falsifier_observable,
        falsifier_horizon=falsifier_horizon,
        numeric_claims=numeric_claims,
    )


def check_thesis_row(row: dict[str, Any]) -> CheckResult:
    """Lint the thesis prose fields of a decisions.csv row."""
    prose = " ".join(
        str(row.get(k, "") or "")
        for k in ("inference_limit", "obvious_answer_inversion", "model_default_test")
    )
    return check_thesis(
        prose,
        falsifier_observable=str(row.get("falsifier_observable", "") or ""),
        falsifier_horizon=str(row.get("falsifier_horizon_utc", "") or ""),
    )
