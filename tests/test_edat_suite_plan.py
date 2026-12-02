"""Edge Assistant Bench compact core: manifest, plan, commands and the images selection (edat/suite/core.py)."""
import copy
import socket

import pytest

from edat.suite import core
from edat.suite.__main__ import main


def test_manifest_has_six_parts_weights_to_100_and_known_runs():
    m = core.manifest()
    assert m["name"] == "Edge Assistant Bench"
    assert tuple(m["parts"]) == core.PART_ORDER
    assert sum(m["weights"].values()) == 100
    fed = {p for r in m["runs"] for p in r["feeds"]}
    assert fed == set(core.PART_ORDER)                       # every part is fed by some run


def test_manifest_check_rejects_bad_weights():
    m = copy.deepcopy(core.manifest())
    m["weights"]["triage"] = 30
    with pytest.raises(ValueError):
        core.check(m)


def test_each_part_is_fed_once_per_pass():
    """No part is measured by two runs in one pass, except Reading's three kinds."""
    m = core.manifest()
    for p in core.PASSES:
        seen: dict[str, list[str]] = {}
        for r in m["runs"]:
            if p in r["passes"]:
                for part in r["feeds"]:
                    seen.setdefault(part, []).append(r["id"])
        for part, runs in seen.items():
            if part == "reading":
                assert sorted(runs) == ["images", "quality", "reading_tool_results"]
            elif part == "summarizing":
                assert runs == ["quality"]
            else:
                assert len(runs) == 1, (p, part, runs)


def test_plan_hours_and_labels():
    s = core.plan("screening")
    c = core.plan("confirm")
    assert s["trials"] == 1 and c["trials"] == 3
    assert 2 <= s["hours_per_model"] <= 4
    assert 8 <= c["hours_per_model"] <= 11
    assert {r["pace"] for r in s["rows"]} <= {"measured", "assumed"}
    assert "assistant_ask_brief_day" not in {r["run"] for r in s["rows"]}       # Ask in confirm only
    assert "performance" not in {r["run"] for r in c["rows"]}                   # once per model, in screening
    assert core.plan("screening", 10)["hours_lineup"] == pytest.approx(s["hours_per_model"] * 10, abs=0.1)
    assert s["hours_per_model_built_today"] == s["hours_per_model"]                # every run is built


def test_unknown_pass():
    with pytest.raises(ValueError):
        core.trials("final")


def test_commands_print_without_contacting_anything(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("no network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    cmds = core.commands("example-4b", "screening")
    runs = [c["run"] for c in cmds]
    assert runs[0] == "agentic" and "assistant_ask_brief_day" not in runs
    by = {c["run"]: c for c in cmds}
    assert "--plan compact" in by["agentic"]["command"] and "--trials 1" in by["agentic"]["command"]
    assert "--set compact" in by["quality"]["command"]
    assert "--surface brief,day" in by["assistant_brief_day"]["command"]
    assert "toolread run" in by["reading_tool_results"]["command"] and "--split heldout" in by["images"]["command"]
    assert "--image-input <yes|no>" in by["images"]["command"]
    assert runs[-2:] == ["collect", "score"] and all(c["built"] is True and c["command"] for c in cmds)
    assert runs.index("reading_tool_results") < runs.index("collect")
    rd = "$EDAT_PRIVATE_DIR/runs/example-4b/screening"
    for run in ("agentic", "reading_tool_results", "quality", "images", "assistant_brief_day"):
        assert f"{rd}/" in by[run]["command"]                                    # one folder that collect reads
    assert by["collect"]["command"].startswith(f"python -m edat.suite collect {rd} ")
    assert sum(1 for r in runs if r == "performance") == 6                    # three plans, each aggregated
    conf = {c["run"]: c for c in core.commands("example-4b", "confirm")}
    assert "--surface ask,brief,day --trials 3" in conf["assistant_ask_brief_day"]["command"]
    assert "--perf-dir $EDAT_PRIVATE_DIR/runs/example-4b/screening/perf" in conf["collect"]["command"]
    assert "performance" not in conf


def test_image_selection_is_a_prefix_of_the_media_core_tier():
    from edat.media.tiers import load_manifest, select_vision
    sel = core.image_selection()
    v1 = select_vision(load_manifest("core"))["v1"]
    assert len(sel) == 11
    assert sum(len(v) for v in sel.values()) == 121
    for fam, idx in sel.items():
        assert idx == v1[fam]["indices"][:core.IMAGES_PER_FAMILY]


def test_cli_plan_and_commands(capsys):
    assert main(["plan"]) == 0
    out = capsys.readouterr().out
    assert "Edge Assistant Bench" in out and "assumed" in out and "65 to 76" in out
    assert main(["plan", "--pass", "confirm", "--models", "4", "--json"]) == 0
    assert '"models": 4' in capsys.readouterr().out
    assert main(["commands", "--model", "example-4b"]) == 0
    out = capsys.readouterr().out
    assert "NOT BUILT" not in out and "python -m edat.suite score" in out
    assert main(["images"]) == 0 and main(["images", "select"]) == 0
