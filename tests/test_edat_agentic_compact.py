"""Edge Assistant Bench compact plan of the agentic tier (edat/cases/agentic_run.py), development split only."""
import json

import pytest

from edat.cases import agentic_run as ar


@pytest.fixture(scope="module")
def dev():
    return ar.select("compact", ("dev",))


def test_compact_is_additive_to_the_other_plans():
    assert ar.PLANS[:3] == ("smoke", "smoke-long", "routine") and "compact" in ar.PLANS


def test_selection_sizes_parts_and_lane(dev):
    counts = ar.compact_counts(dev)
    assert counts["choosing_action"]["families"] == {"select": 60, "abstain": 55, "restraint": 60}
    assert counts["multi_step"]["families"] == {"sequential": 60}
    assert len(dev) == 235
    assert all(c["lane"] == "assistant" and not c.get("variant_of") for c in dev)
    left_out = {"parallel", "mixed", "pev", "recovery", "preferences", "memory", "long_session"}
    assert not left_out & {c["family"] for c in dev}


def test_every_family_maps_to_at_most_one_part():
    fams = [f for p in ar.COMPACT_PARTS.values() for f in p]
    assert len(fams) == len(set(fams))


def test_selection_is_deterministic_and_stratified(dev):
    again = ar.select("compact", ("dev",))
    assert [c["id"] for c in dev] == [c["id"] for c in again]
    assert ar.manifest(dev, "compact")["manifest_sha256"] == ar.manifest(again, "compact")["manifest_sha256"]
    subs = {c.get("sub") for c in dev if c["family"] == "sequential"}
    assert {"depth2", "depth3", "depth4"} <= subs
    restraint_subs = {c.get("sub") for c in dev if c["family"] == "restraint"}
    assert len(restraint_subs) >= 6


def test_allocate_is_proportional_and_capped():
    assert ar._allocate({"a": 10, "b": 30}, 20) == {"a": 5, "b": 15}
    assert ar._allocate({"a": 2, "b": 100}, 20) == {"a": 1, "b": 19}      # at least one per stratum
    assert sum(ar._allocate({"a": 1, "b": 1, "c": 1}, 2).values()) == 2
    assert ar._allocate({"a": 3}, 10) == {"a": 3}


def test_compact_has_no_harbor_loop_trials(dev):
    us = ar.units(dev, ar.references()[:1], 3, column=ar.no_column)
    assert {u.suite for u in us} == {"reference-loop"} and len(us) == 3 * len(dev)


def test_compact_plan_counts_and_hours():
    rep = ar.compact_plan(("dev",))
    assert rep["cases"] == 235 and rep["rates_source"].startswith("assumed")
    assert rep["hours_per_model"]["confirm_3_trials"] == pytest.approx(3 * rep["hours_per_model"]["screening_1_trial"],
                                                                       abs=0.05)


def test_plan_cli_dev_and_heldout_without_private_dir(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("EDAT_PRIVATE_DIR", raising=False)
    assert ar.main(["plan", "--out", str(tmp_path), "--plan", "compact", "--splits", "dev"]) == 0
    assert json.loads(capsys.readouterr().out)["cases"] == 235
    assert ar.main(["plan", "--out", str(tmp_path), "--plan", "compact"]) == 2      # held-out by default


def test_model_entry_for_a_reference_and_an_unknown_model():
    assert ar.model_entry(ar.references()[0].engine_id) == ar.references()[0]
    with pytest.raises(KeyError):
        ar.model_entry("no-such-model", models=[])


def test_run_refuses_held_out_compact_outside_the_private_folder(tmp_path, monkeypatch):
    from edat.runtime.run_guard import GuardError
    monkeypatch.delenv("EDAT_PRIVATE_DIR", raising=False)
    with pytest.raises(GuardError):
        ar.run(tmp_path / "out", plan="compact", board_version="v", splits=("heldout",), lock=None,
               engine=object())
