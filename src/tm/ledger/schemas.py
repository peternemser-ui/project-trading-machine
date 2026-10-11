"""Frozen CSV schemas.

**These column lists are frozen as of 2026-10-11.** Appending a column is allowed and requires a
dated doctrine entry. Renaming, reordering or removing a column is not: the whole point of the
ledger is that a row written a year ago still parses and still means the same thing.

``decisions.csv`` is the source of truth. ``journal.xlsx`` is a human surface generated from it,
with two free-text comment columns that are read back in and never overwritten.

The most important column in the whole file is ``falsifier_outcome``, and it is the one that
starts empty. That empty column is what converts opinions into a track record.
"""

from __future__ import annotations

from enum import StrEnum

SCHEMA_VERSION = "1.0.0"
FROZEN_DATE = "2026-10-11"


# ---------------------------------------------------------------------------
# Controlled vocabularies. Free text in a decision field is how a ledger becomes unanalysable.
# ---------------------------------------------------------------------------


class Tier(StrEnum):
    FAST = "FAST"  # matches a registered playbook, no flags: computed chain
    FULL = "FULL"  # novel, flagged or close: the whole seat chain. Unsure -> FULL.


class Action(StrEnum):
    TRADE = "trade"
    NO_TRADE = "no_trade"
    CLOSE = "close"  # exit of an existing position
    GATE_BLOCKED = "gate_blocked"


class S2Tradeability(StrEnum):
    """The load-bearing question. Exactly four options, and the order matters.

    The not-tradeable screen runs BEFORE the already-in-price screen: an ill-posed setup cannot
    be "already priced", it is just ill-posed.
    """

    TRADEABLE_AS_IS = "tradeable_as_is"
    ALREADY_IN_PRICE = "already_in_price"  # real signal, no residual edge. See pitfall P-019.
    CLOSE_WITH_FIX = "close_with_fix"  # one minor AND critical specified adjustment. Rare.
    NOT_TRADEABLE = "not_tradeable"


class S4StructureClass(StrEnum):
    DETERMINISTIC = "deterministic"  # provable convergence mechanism: spread, calendar, basis
    PROBABILISTIC = "probabilistic"  # directional


class AssumptionTag(StrEnum):
    """Hard rule H1: a load-bearing CONVENTION or MODEL_DEFAULT is no trade, no weighing."""

    DATA_VERIFIED = "DATA-verified"  # computed by code from a named series, with provenance
    RULE_STATED = "RULE-stated"  # present in the playbook spec, registry or mandate
    CONVENTION = "CONVENTION"  # assumed regime, correlation, seasonality, "it usually bounces"
    MODEL_DEFAULT = "MODEL-DEFAULT"  # what a naive screen or an LLM with no abstention would say


class ProcessLabel(StrEnum):
    """Primary scoring channel: did the pre-registered falsifier fire inside its horizon?"""

    CONFIRMED = "confirmed"  # the named observable behaved as the thesis required
    REFUTED = "refuted"  # the falsifier fired
    UNRESOLVED = "unresolved"  # horizon not yet elapsed
    UNADJUDICABLE = "unadjudicable"  # the observable turned out not to be measurable


# ---------------------------------------------------------------------------
# decisions.csv — one row per decision, including every no-trade.
# ---------------------------------------------------------------------------

DECISIONS_COLUMNS: tuple[str, ...] = (
    # --- identity -------------------------------------------------------
    "decision_id",
    "ts_utc",
    "ts_local",
    "schema_version",
    "risk_config_hash",  # which mandate governed this decision
    "code_version",  # git describe at decision time
    "playbook",
    "playbook_version",
    "sleeve",
    "tier",
    # --- instrument -----------------------------------------------------
    "symbol",
    "con_id",
    "sec_type",
    "exchange",
    "cluster",
    "session_state",
    # --- scan provenance (pitfall P-037: candidate generation is a decision too) ---
    "scan_id",
    "scan_universe_size",
    "scan_rank",
    # --- decision form S1-S4 --------------------------------------------
    "s1_provenance",  # instrument_data | imported_narrative
    "s2_tradeability",
    "s2_fix_description",  # populated only for close_with_fix
    "s3_data_dependent",  # would the decision be the same without this instrument's data?
    "s4_structure_class",
    # --- assumption ledger ----------------------------------------------
    "n_data_verified",
    "n_rule_stated",
    "n_convention",
    "n_model_default",
    "load_bearing_convention",  # bool: triggers H1
    "load_bearing_model_default",  # bool: triggers H1
    "assumptions_json",  # full ledger with @feature_id/source/timestamp provenance
    "obvious_answer_inversion",
    "model_default_test",  # would a model that never abstains produce this direction?
    "inference_limit",
    # --- discrimination test --------------------------------------------
    "hypotheses_json",  # [{hypothesis, excluding_observable, excluded: bool}]
    "n_hypotheses",
    "n_excluded_by_observable",
    "undiscriminable",  # bool: an alternative excluded only by a lower prior -> no trade
    # --- multi-timeframe ------------------------------------------------
    "mtf_context_state",
    "mtf_setup_state",
    "mtf_trigger_state",
    "mtf_aligned",
    "regime",
    "regime_confidence",
    # --- ticket ---------------------------------------------------------
    "action",
    "side",
    "entry_type",
    "entry_price",
    "size",
    "size_computed_raw",  # pre-rounding, so H4 is checkable after the fact
    "stop_price",
    "target_price",
    "trail_rule",
    "time_stop_utc",
    "max_hold_minutes",
    "risk_currency",
    "risk_pct_portfolio",
    "r_multiple_target",
    "tif",
    "modelled_cost_currency",
    "edge_to_cost_ratio",
    # --- falsifier (pre-registered BEFORE entry) ------------------------
    "falsifier_observable",
    "falsifier_level",
    "falsifier_horizon_utc",
    "falsifier_outcome",  # STARTS EMPTY. This column is the whole point.
    "falsifier_resolved_utc",
    # --- tolerance band -------------------------------------------------
    "tolerance_band_low",
    "tolerance_band_high",
    "survives_both_edges",  # if false, the estimate is load-bearing -> no trade (P-023)
    # --- gates ----------------------------------------------------------
    "gates_fired",  # semicolon-separated gate names; empty if none
    "n_gates_fired",
    "gate_class_blocking",
    # --- probability ----------------------------------------------------
    "probability",
    "probability_source",  # computed | analyst | verifier | consensus
    "seat_probabilities_json",
    # --- blind verification (FULL tier / promotion packets) -------------
    "verifier_direction",
    "verifier_agreed",
    "verifier_model",
    "mismatch_type",  # none | direction | level_only
    # --- labels (Module 8, three channels) ------------------------------
    "process_label",
    "outcome_r",
    "outcome_mae_r",
    "outcome_mfe_r",
    "slippage_vs_model_ticks",
    "counterfactual_r",  # shadow-tracked no-trades. Without this, over-abstention is invisible.
    "counterfactual_resolved_utc",
    # --- comments (round-tripped from journal.xlsx, never overwritten) --
    "operator_comment",
    "review_comment",
    "pitfall_citations",  # e.g. "P-019;P-021"
)


# ---------------------------------------------------------------------------
# calibration.csv — per-seat / per-playbook probability vs realised label.
# ---------------------------------------------------------------------------

CALIBRATION_COLUMNS: tuple[str, ...] = (
    "decision_id",
    "ts_utc",
    "playbook",
    "sleeve",
    "seat",  # computed | analyst | drafter | verifier | consensus
    "model",
    "probability",
    "probability_band",  # 0.0-0.1, 0.1-0.2, ...
    "process_label",
    "process_label_binary",  # 1 confirmed, 0 refuted, blank unresolved
    "outcome_r",
    "counterfactual_r",
    "miss_direction",  # took_bad_trade | skipped_good_trade | correct | unresolved
    "brier_contribution",
    "log_loss_contribution",
    "resolved_utc",
)


# ---------------------------------------------------------------------------
# trials.csv — the multiplicity counter. Hard rule H12.
#
# Logs EVERY parameter set ever evaluated for a playbook, including the ones abandoned and the
# ones "just looked at". This count feeds the Deflated Sharpe Ratio threshold. It must be built
# before any searching starts, because it cannot be reconstructed afterwards.
# ---------------------------------------------------------------------------

TRIALS_COLUMNS: tuple[str, ...] = (
    "trial_id",
    "ts_utc",
    "playbook",
    "params_json",
    "params_hash",
    "data_span_start",
    "data_span_end",
    "n_observations",
    "in_sample_sharpe",
    "oos_sharpe",
    "n_trades",
    "cost_multiplier",
    "outcome",  # evaluated | abandoned | promoted | rejected
    "notes",
    "code_version",
)


# ---------------------------------------------------------------------------
# blotter.csv — intended orders. ledger.csv — actual broker fills.
# Reconciliation compares the two; divergence is a bug, not a rounding quirk.
# ---------------------------------------------------------------------------

BLOTTER_COLUMNS: tuple[str, ...] = (
    "order_id",
    "decision_id",
    "ts_submitted_utc",
    "symbol",
    "con_id",
    "side",
    "order_type",
    "quantity",
    "limit_price",
    "stop_price",
    "target_price",
    "tif",
    "oca_group",
    "parent_order_id",
    "bracket_role",  # parent | stop | target | synthetic_stop
    "checker_results_json",
    "status",
    "ts_final_utc",
)

LEDGER_COLUMNS: tuple[str, ...] = (
    "fill_id",
    "order_id",
    "decision_id",
    "ts_fill_utc",
    "symbol",
    "con_id",
    "side",
    "quantity",
    "fill_price",
    "commission",
    "exchange_fees",
    "realised_pnl",
    "position_after",
    "avg_cost_after",
    "slippage_ticks",
    "broker_exec_id",
    "reconciled",
)


# ---------------------------------------------------------------------------
# Registry of every ledger file, so that creation and validation have one source.
# ---------------------------------------------------------------------------

LEDGER_FILES: dict[str, tuple[str, ...]] = {
    "decisions.csv": DECISIONS_COLUMNS,
    "calibration.csv": CALIBRATION_COLUMNS,
    "trials.csv": TRIALS_COLUMNS,
    "blotter.csv": BLOTTER_COLUMNS,
    "ledger.csv": LEDGER_COLUMNS,
}

# Columns that must never be auto-populated or overwritten by machine code.
OPERATOR_OWNED_COLUMNS: frozenset[str] = frozenset(
    {"operator_comment", "review_comment", "pitfall_citations"}
)

# Columns whose emptiness at write time is correct and expected.
STARTS_EMPTY_COLUMNS: frozenset[str] = frozenset(
    {
        "falsifier_outcome",
        "falsifier_resolved_utc",
        "process_label",
        "outcome_r",
        "outcome_mae_r",
        "outcome_mfe_r",
        "slippage_vs_model_ticks",
        "counterfactual_r",
        "counterfactual_resolved_utc",
        "operator_comment",
        "review_comment",
        "pitfall_citations",
    }
)
