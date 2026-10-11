"""Blindness linter. Enforces H9.

The mechanism that makes blind verification more than an elaborate rationalisation engine. The
verifier seat receives only the instrument, the timeframe, the computed feature set and neutral
chart crops. It must never see the analyst's direction, the drafter's ticket, the open book, the
PnL state, or a filename that encodes a lean.

**This checker refuses to emit the brief rather than warning about it.** That distinction is the
whole point: prose discipline here decays within a week, and a warning gets clicked past. Use
:func:`emit_brief`, which returns the brief only when intake is provably clean.

The contamination surface is wider than it looks, and every item below cost the source system a
silently corrupted blind seat:

* a folder name that encodes the candidate answer (``copper-breakout-long`` vs ``copper-range-edge``);
* a screenshot wide enough to include the order form, which leaks the whole position;
* a status line that mentions a level ("verifier pending; the 4,200 level held");
* one sentence of intake prose seeding a false premise in every seat downstream.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tm.checkers.base import CheckResult, Checker, Severity

#: Words that assert or imply a direction.
DIRECTION_WORDS: tuple[str, ...] = (
    "long", "short", "buy", "sell", "bullish", "bearish", "breakout", "breakdown",
    "rally", "selloff", "sell-off", "upside", "downside", "bounce", "fade",
    "reversal", "continuation", "squeeze", "dump", "pump", "moon", "crash",
)

#: Book, position and PnL state.
BOOK_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(position|positions)\b", "position state"),
    (r"\b(p\s*&\s*l|pnl|profit and loss)\b", "PnL state"),
    (r"\b(open|current)\s+(risk|heat|exposure)\b", "portfolio risk state"),
    (r"\b(entry|stop|target)\s+(price|level|at)\b", "an existing ticket"),
    (r"\bsize[d]?\s+(at|to)\b", "a sizing decision"),
    (r"\b(up|down)\s+\d+\s*(r|%)\b", "PnL state"),
    (r"\b(win|loss|winner|loser)\b", "outcome state"),
    (r"\b(drawdown|equity curve)\b", "portfolio state"),
    (r"\bticket\b", "the drafter's ticket"),
)

#: Other seats' views.
SEAT_WORDS: tuple[str, ...] = ("analyst", "drafter", "verifier", "reviewer", "risk seat", "consensus")

#: Numeric level references in a status line are contamination even without a direction word.
LEVEL_PATTERN = r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d{3,}\.\d+\b"


@dataclass(frozen=True, slots=True)
class Brief:
    """What the blind verifier is allowed to receive."""

    symbol: str
    timeframe: str
    #: The candidate slug. Must describe the SITUATION, never the lean.
    slug: str
    #: Feature JSON, which is the only numeric source the verifier gets.
    features_json: str
    #: Neutral intake notes: what is where, never what anything means.
    intake_notes: str = ""
    #: Process-only status line.
    status_line: str = ""
    #: Crop filenames. Must not include anything showing the book.
    crop_files: tuple[str, ...] = field(default=())


class BriefChecker(Checker):
    name = "check_brief"

    def run(self, brief: Brief) -> CheckResult:
        b = brief

        # --- the slug must describe the situation, not the lean ---------
        slug = b.slug.lower()
        for w in DIRECTION_WORDS:
            self._check(
                not re.search(rf"\b{re.escape(w)}\b", slug.replace("-", " ").replace("_", " ")),
                rule="H9", field="slug",
                message=(
                    f"the candidate slug encodes a lean ({w!r}). A folder name that encodes the "
                    f"candidate answer leaks it before the verifier reads anything. Use "
                    f"'copper-range-edge', never 'copper-breakout-long'"
                ),
                observed=b.slug,
            )
        self._check(
            bool(slug.strip()),
            rule="H9", field="slug", message="the brief has no candidate slug",
        )

        # --- intake notes: what is where, never what it means -----------
        notes = b.intake_notes.lower()
        for w in DIRECTION_WORDS:
            self._check(
                not re.search(rf"\b{re.escape(w)}\b", notes),
                rule="H9", field="intake_notes",
                message=(
                    f"intake notes contain the direction word {w!r}. One sentence of intake "
                    f"prose can seed a false premise in every seat downstream; notes describe "
                    f"what is where, never what anything means"
                ),
                observed=w,
            )
        for pattern, what in BOOK_PATTERNS:
            self._check(
                re.search(pattern, notes) is None,
                rule="H9", field="intake_notes",
                message=f"intake notes leak {what}",
                observed=pattern,
            )
        for w in SEAT_WORDS:
            self._check(
                w not in notes,
                rule="H9", field="intake_notes",
                message=f"intake notes reference another seat ({w!r}); the verifier solves independently",
                observed=w,
            )

        # --- status line must be process-only ---------------------------
        status = b.status_line.lower()
        if status.strip():
            for w in DIRECTION_WORDS:
                self._check(
                    not re.search(rf"\b{re.escape(w)}\b", status),
                    rule="H9", field="status_line",
                    message=(
                        f"the status line leaks a read ({w!r}). Status lines are process-only: "
                        f"'verifier pending' is fine, 'verifier pending; the 4,200 level held' "
                        f"is contamination"
                    ),
                    observed=w,
                )
            self._check(
                re.search(LEVEL_PATTERN, b.status_line) is None,
                rule="H9", field="status_line",
                message=(
                    "the status line references a price level. Even without a direction word "
                    "that tells the verifier which level the coordinator is watching"
                ),
                observed=re.search(LEVEL_PATTERN, b.status_line).group(0)  # type: ignore[union-attr]
                if re.search(LEVEL_PATTERN, b.status_line) else None,
            )
            for pattern, what in BOOK_PATTERNS:
                self._check(
                    re.search(pattern, status) is None,
                    rule="H9", field="status_line",
                    message=f"the status line leaks {what}",
                    observed=pattern,
                )

        # --- crops must not show the book -------------------------------
        for f in b.crop_files:
            low = f.lower()
            self._check(
                not any(k in low for k in ("order", "book", "position", "blotter", "account", "pnl", "ticket")),
                rule="H9", field="crop_files",
                message=(
                    "a crop filename suggests it shows the order form or the book. A screenshot "
                    "wide enough to include your own order form leaks the whole position"
                ),
                observed=f,
            )
            self._check(
                "reveal/" not in low,
                rule="H9", field="crop_files",
                message="a file from the reveal/ quarantine is referenced in the blind brief",
                observed=f,
            )
            for w in DIRECTION_WORDS:
                self._check(
                    not re.search(rf"\b{re.escape(w)}\b", low.replace("-", " ").replace("_", " ")),
                    rule="H9", field="crop_files",
                    message=f"a crop filename encodes a lean ({w!r})",
                    observed=f,
                )

        # --- the brief must actually contain what the verifier needs ----
        self._check(
            bool(b.features_json.strip()),
            rule="BR1", field="features_json",
            message=(
                "the brief carries no feature set. The verifier reasons over computed features "
                "and uses crops only for structure; without features it would have to estimate "
                "numbers from a chart, which rule H8 forbids"
            ),
        )
        self._check(
            bool(b.symbol.strip()) and bool(b.timeframe.strip()),
            rule="BR2", field="symbol",
            message="the brief must name the instrument and timeframe",
        )
        self._check(
            '"side"' not in b.features_json and '"direction"' not in b.features_json,
            rule="H9", field="features_json",
            message="the feature JSON contains a side or direction field",
            severity=Severity.CRITICAL,
        )

        return self._result()


def check_brief(brief: Brief) -> CheckResult:
    return BriefChecker().run(brief)


class BriefRefused(RuntimeError):
    """The brief failed blindness checks and was refused rather than emitted."""


def emit_brief(brief: Brief) -> str:
    """Return the verifier's brief, or refuse.

    **This refuses rather than warning (rule H9).** A warning on a contamination finding gets
    clicked past, and then the blind seat is silently no longer blind — which is the single
    failure that makes the entire blind-verification architecture worthless while still looking
    rigorous.
    """
    result = check_brief(brief)
    if not result.transmits:
        raise BriefRefused(
            "refusing to emit the verifier brief while intake is contaminated:\n"
            + "\n".join("  " + f.explain() for f in result.blocking())
        )
    return (
        f"# Verifier brief\n\n"
        f"Instrument: {brief.symbol}\n"
        f"Timeframe: {brief.timeframe}\n"
        f"Candidate: {brief.slug}\n\n"
        f"## Computed features\n\n```json\n{brief.features_json}\n```\n\n"
        f"## Intake notes\n\n{brief.intake_notes or '(none)'}\n\n"
        f"## Crops\n\n" + ("\n".join(f"- {c}" for c in brief.crop_files) or "(none)") + "\n\n"
        f"Produce an independent direction and ticket. You have not been told, and must not "
        f"infer, what any other seat concluded.\n"
    )
