"""Design Center: draft documents, validation, sleeve building, H12 trial logging.

Drafts write under candidates/, so every test creates into a temp project? No — the store is
rooted at project_root(), which is fixed. Tests therefore create uniquely-named drafts and
archive them in teardown, and assert the ledger isolation contract separately (saves record
trials into TM_LEDGER_ROOT, which conftest isolates).
"""

from __future__ import annotations

import pytest

from tm.design import store as DS
from tm.ledger import store as ledger_store


@pytest.fixture()
def draft():
    doc = DS.create("pytest scratch strategy", "range_fade")
    yield doc
    try:
        DS.archive(doc["id"])
    except KeyError:
        pass
    # Remove the archived copy so repeated test runs do not accumulate directories.
    import shutil

    arch = DS.drafts_root() / "_archive"
    if arch.exists():
        for p in arch.iterdir():
            if p.name.startswith(doc["id"]):
                shutil.rmtree(p, ignore_errors=True)


def test_create_seeds_engine_defaults(draft):
    assert draft["engine"] == "range_fade"
    assert draft["rev"] == 1
    assert draft["params"]["dev_atr_trigger"] == 1.5
    assert "MES" in draft["universe"]
    md = DS.spec_markdown(draft["id"])
    assert "Mechanism" in md, "the spec template must demand a mechanism before statistics"


def test_save_validates_and_bumps_rev(draft):
    doc = DS.save(draft["id"], {"params": {"dev_atr_trigger": 2.0}, "universe": ["MES"]})
    assert doc["rev"] == 2
    assert doc["params"]["dev_atr_trigger"] == 2.0
    assert doc["universe"] == ["MES"]

    with pytest.raises(ValueError, match="not a parameter"):
        DS.save(draft["id"], {"params": {"made_up": 1.0}})
    with pytest.raises(ValueError, match="unknown instrument"):
        DS.save(draft["id"], {"universe": ["NOPE"]})
    with pytest.raises(ValueError, match="context_tf"):
        DS.save(draft["id"], {"context_tf": "7h"})
    with pytest.raises(ValueError, match="finite"):
        DS.save(draft["id"], {"params": {"dev_atr_trigger": float("nan")}})


def test_noop_save_does_not_bump_rev_or_log_trial(draft):
    before = len(ledger_store.read_rows("trials.csv"))
    doc = DS.save(draft["id"], {"params": {"dev_atr_trigger": draft["params"]["dev_atr_trigger"]}})
    assert doc["rev"] == 1
    assert len(ledger_store.read_rows("trials.csv")) == before


def test_param_change_records_a_trial_h12(draft):
    """H12: a parameter change is a new trial and raises the DSR bar for this strategy."""
    before = len(ledger_store.read_rows("trials.csv"))
    DS.save(draft["id"], {"params": {"zscore_trigger": 1.75}})
    rows = ledger_store.read_rows("trials.csv")
    assert len(rows) == before + 1
    assert rows[-1]["playbook"] == draft["id"]


def test_built_sleeve_runs_the_real_engine(draft):
    DS.save(draft["id"], {"params": {"dev_atr_trigger": 1.9}, "atr_stop_multiple": 2.5})
    sl = DS.resolve_sleeve(draft["id"])
    assert sl.name == draft["id"]
    assert sl.dev_atr_trigger == 1.9
    assert sl.atr_stop_multiple == 2.5
    assert sl.spec_path() == f"candidates/{draft['id']}/spec.md"
    # It evaluates like any sleeve: conditions carry tiers, thresholds and observations.
    from tm.alpha.sleeves.range_fade import RangeFade

    assert isinstance(sl, RangeFade)


def test_resolver_prefers_registry_names():
    sl = DS.resolve_sleeve("s2_range_fade")
    assert sl.name == "s2_range_fade"
    with pytest.raises(KeyError):
        DS.resolve_sleeve("no_such_strategy_anywhere")


def test_archive_removes_from_listing(draft):
    assert any(d["id"] == draft["id"] for d in DS.list_drafts())
    DS.archive(draft["id"])
    assert not any(d["id"] == draft["id"] for d in DS.list_drafts())
    with pytest.raises(KeyError):
        DS.load(draft["id"])


def test_rsi_reversion_engine_is_available_and_builds():
    """The Wilder RSI engine: a third template with its own thresholds, multi-timeframe by
    construction, never present in the playbook registry."""
    from tm.alpha.sleeves import all_sleeves
    from tm.alpha.sleeves.rsi_reversion import RsiReversion

    assert "rsi_reversion" in DS.ENGINES
    assert "rsi_reversion_template" not in all_sleeves(), "engine templates are not playbooks"
    params = DS.engine_params("rsi_reversion")
    assert params["rsi_oversold"] == 30.0 and params["rsi_overbought"] == 70.0

    doc = DS.create("pytest rsi scratch", "rsi_reversion")
    try:
        sl = DS.build_sleeve(doc)
        assert isinstance(sl, RsiReversion)
        assert sl.context_tf != sl.setup_tf != sl.trigger_tf, "multi-timeframe by default"
        doc2 = DS.save(doc["id"], {"params": {"rsi_oversold": 25.0}})
        assert DS.build_sleeve(doc2).rsi_oversold == 25.0
    finally:
        DS.archive(doc["id"])
        import shutil

        arch = DS.drafts_root() / "_archive"
        if arch.exists():
            for p in arch.iterdir():
                if p.name.startswith(doc["id"]):
                    shutil.rmtree(p, ignore_errors=True)


def _cleanup(draft_id: str) -> None:
    import shutil

    try:
        DS.archive(draft_id)
    except KeyError:
        pass
    arch = DS.drafts_root() / "_archive"
    if arch.exists():
        for p in arch.iterdir():
            if p.name.startswith(draft_id):
                shutil.rmtree(p, ignore_errors=True)


def test_research_templates_create_prewritten_drafts():
    """The studio package's TPL-A/TPL-B arrive as ordinary drafts with the mechanism already
    written — because a strategy without a written mechanism is not promotable at any Sharpe."""
    from tm.alpha.sleeves.donchian_breakout import DonchianBreakout
    from tm.alpha.sleeves.macd_trend import MacdTrend

    cat = {t["key"]: t for t in DS.template_catalog()}
    assert set(cat) == {"tpl_a", "tpl_b"}
    assert cat["tpl_a"]["engine"] == "donchian_breakout"
    assert cat["tpl_b"]["engine"] == "macd_trend"

    with pytest.raises(ValueError, match="unknown template"):
        DS.create_from_template("nope")

    doc = DS.create_from_template("tpl_a")
    try:
        md = DS.spec_markdown(doc["id"])
        assert "Mechanism" in md and "DRAFT / UNVALIDATED" in md
        sl = DS.build_sleeve(doc)
        assert isinstance(sl, DonchianBreakout)
        assert sl.context_tf == "1h" and sl.setup_tf == "15m"
        assert sl.atr_stop_multiple == 2.0 and sl.trail_atr_multiple == 3.0
        events = [h["event"] for h in DS.history(doc["id"])]
        assert "created_from_template" in events
    finally:
        _cleanup(doc["id"])

    doc_b = DS.create_from_template("tpl_b")
    try:
        assert isinstance(DS.build_sleeve(doc_b), MacdTrend)
    finally:
        _cleanup(doc_b["id"])


def test_design_preview_payload_is_honest_and_complete(monkeypatch):
    """The chart preview serves the engine's own series and pre-gate markers, labelled
    synthetic, and every marker indexes a bar inside the served window."""
    import json

    from tm.dashboard import views

    # Hermetic: whatever real bars this machine has fetched, this test exercises the
    # synthetic fallback path.
    import tm.data.store as data_store

    monkeypatch.setattr(data_store, "available", lambda **k: {})

    doc = DS.create_from_template("tpl_a")
    try:
        pv = views.design_preview(doc["id"])
        assert pv["synthetic"] is True
        assert "SYNTHETIC" in pv["note"] and "pre-gate" in pv["note"]
        assert pv["timeframes"] == {"context": "1h", "setup": "15m"}
        n = len(pv["bars"])
        assert n > 100
        ids = [o["id"] for o in pv["overlays"]]
        assert ids == ["ema_trend", "donchian_upper_prev", "donchian_lower_prev"]
        for o in pv["overlays"]:
            assert len(o["values"]) == n
        for m in pv["markers"]:
            assert 0 <= m["i"] < n
            assert m["side"] in ("long", "short")
            assert m["entry"] is not None and m["stop"] is not None
        json.dumps(pv)  # must be JSON-serialisable (NaN-free)
        with pytest.raises(ValueError, match="universe"):
            views.design_preview(doc["id"], symbol="MGC")
    finally:
        _cleanup(doc["id"])


def test_export_import_round_trip(draft):
    """Save-to-file then load-from-file: a NEW draft with the same parameters and spec, with
    the import validated and trial-logged like a human edit. Nothing is overwritten."""
    import json

    DS.save(draft["id"], {"params": {"dev_atr_trigger": 2.2}, "atr_stop_multiple": 3.0,
                          "spec_markdown": "# Round trip\n\nMechanism text survives the file."})
    text = DS.export_text(draft["id"])
    payload = json.loads(text)
    assert payload["schema"] == DS.EXPORT_SCHEMA
    assert payload["document"]["params"]["dev_atr_trigger"] == 2.2

    before = len(ledger_store.read_rows("trials.csv"))
    doc2 = DS.import_text(text)
    try:
        assert doc2["id"] != draft["id"], "a load never overwrites; it creates a new draft"
        assert doc2["engine"] == draft["engine"]
        assert doc2["params"]["dev_atr_trigger"] == 2.2
        assert doc2["atr_stop_multiple"] == 3.0
        assert "file" in DS.spec_markdown(doc2["id"])
        assert len(ledger_store.read_rows("trials.csv")) == before + 1, "an import is a trial (H12)"
        assert "imported" in [h["event"] for h in DS.history(doc2["id"])]
    finally:
        _cleanup(doc2["id"])


def test_import_refuses_garbage_and_cleans_up():
    with pytest.raises(ValueError, match="invalid JSON"):
        DS.import_text("not a file at all")
    with pytest.raises(ValueError, match="schema"):
        DS.import_text("{}")
    with pytest.raises(ValueError, match="unknown engine"):
        DS.import_text('{"schema": "freedonia.strategy/1", "document": {"engine": "nope"}}')
    # A file that fails parameter validation leaves nothing half-imported behind.
    import json

    bad = {
        "schema": DS.EXPORT_SCHEMA,
        "document": {"engine": "range_fade", "title": "pytest bad import",
                     "universe": ["NOT_AN_INSTRUMENT"]},
    }
    ids_before = {d["id"] for d in DS.list_drafts()}
    with pytest.raises(ValueError, match="unknown instrument"):
        DS.import_text(json.dumps(bad))
    assert {d["id"] for d in DS.list_drafts()} == ids_before


def test_delete_removes_files_permanently():
    doc = DS.create("pytest delete scratch", "range_fade")
    assert (DS.drafts_root() / doc["id"]).exists()
    DS.delete(doc["id"])
    assert not (DS.drafts_root() / doc["id"]).exists()
    assert not any(d["id"] == doc["id"] for d in DS.list_drafts())
    with pytest.raises(KeyError):
        DS.delete(doc["id"])


def test_sweep_prices_in_its_own_search(monkeypatch, tmp_path):
    """The optimizer: every variant runs through the real engine, every variant is a logged
    trial (H12), results carry the IS/OOS split, and oversized grids are refused."""
    from tm.design import sweep

    import tm.data.store as data_store

    monkeypatch.setattr(data_store, "available", lambda **k: {})  # hermetic: synthetic path

    doc = DS.create("pytest sweep scratch", "rsi_reversion")
    try:
        grid = sweep.suggest_grid("rsi_reversion", ["rsi_oversold", "rsi_overbought"])
        assert set(grid) == {"rsi_oversold", "rsi_overbought"}
        assert all(len(v) >= 3 for v in grid.values())

        with pytest.raises(ValueError, match="not a parameter"):
            sweep.run_sweep(doc["id"], doc["universe"][0], {"nope": [1.0]}, tmp_path / "a")
        with pytest.raises(ValueError, match="cap"):
            sweep.run_sweep(doc["id"], doc["universe"][0],
                            {"rsi_oversold": [float(i) for i in range(25)],
                             "rsi_overbought": [float(i) for i in range(25)]}, tmp_path / "b")
        with pytest.raises(ValueError, match="universe"):
            sweep.run_sweep(doc["id"], "NOPE_SYM", {"rsi_oversold": [30.0]}, tmp_path / "c")

        before = len(ledger_store.read_rows("trials.csv"))
        small = {"rsi_oversold": [25.0, 30.0], "rsi_overbought": [70.0]}
        out = tmp_path / "sweep"
        res = sweep.run_sweep(doc["id"], doc["universe"][0], small, out)

        assert res["variants"] == 2
        assert len(res["rows"]) == 2
        assert (out / "results.json").exists() and (out / "progress.json").exists()
        # H12: two variants evaluated means exactly two trial rows appended.
        rows = ledger_store.read_rows("trials.csv")
        assert len(rows) == before + 2
        assert all(res["sweep_id"] in r["notes"] for r in rows[-2:])
        for r in res["rows"]:
            assert set(r["params"]) == {"rsi_oversold", "rsi_overbought"}
            assert "is_expectancy_r" in r and "oos_expectancy_r" in r
            assert "oos_retention" in r and "sufficient" in r
            assert r["rank"] in (1, 2)
        assert "H12" in res["honesty"]
        assert res["split"]["is_fraction"] == pytest.approx(0.70)
    finally:
        _cleanup(doc["id"])


def test_ai_proposal_patch_is_validated_like_a_human_edit(draft):
    """The collaborator's output obeys store.validate_patch; a bad patch is flagged, not applied."""
    errors = DS.validate_patch(draft, {"params": {"dev_atr_trigger": "lots"}})
    assert errors and "finite" in errors[0]
    errors = DS.validate_patch(draft, {"universe": []})
    assert errors
    assert DS.validate_patch(draft, {"params": {"dev_atr_trigger": 1.8}}) == []
