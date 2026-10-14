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


def test_ai_proposal_patch_is_validated_like_a_human_edit(draft):
    """The collaborator's output obeys store.validate_patch; a bad patch is flagged, not applied."""
    errors = DS.validate_patch(draft, {"params": {"dev_atr_trigger": "lots"}})
    assert errors and "finite" in errors[0]
    errors = DS.validate_patch(draft, {"universe": []})
    assert errors
    assert DS.validate_patch(draft, {"params": {"dev_atr_trigger": 1.8}}) == []
