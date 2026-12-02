"""Edge Assistant Bench capability score (edat/suite/score.py). Every number here is invented."""
import json

import pytest

from edat.suite import score as S
from edat.suite.__main__ import main


def entry(model="example-a", trials=1, **over):
    parts = {"choosing_action": 0.70, "multi_step": 0.50,
             "reading": {"tool_results": 0.60, "documents_files": 0.80, "images": 0.40},
             "summarizing": 0.65, "triage": 0.55, "planning": 0.60}
    parts.update(over.pop("parts", {}))
    return {"model": model, "trials": trials, "parts": parts, **over}


def test_worked_example_from_the_scope_document():
    r = S.capability(entry())
    assert r["status"] == "complete"
    assert r["capability"] == pytest.approx(59.75)
    assert r["capability_text_only"] == pytest.approx(61.75)
    assert r["parts"]["reading"] == pytest.approx(0.6)
    assert r["pass"] == "screening"


def test_weights_come_from_the_manifest_and_sum_to_100():
    w = S.default_weights()
    assert w == {"choosing_action": 20, "multi_step": 20, "reading": 20, "summarizing": 10,
                 "triage": 15, "planning": 15}
    assert sum(w.values()) == 100


def test_all_ones_and_all_zeros():
    ones = entry(parts={k: 1.0 for k in ("choosing_action", "multi_step", "summarizing", "triage", "planning")}
                 | {"reading": {"tool_results": 1, "documents_files": 1, "images": 1}})
    assert S.capability(ones)["capability"] == 100
    zeros = entry(parts={k: 0.0 for k in ("choosing_action", "multi_step", "summarizing", "triage", "planning")}
                  | {"reading": {"tool_results": 0, "documents_files": 0, "images": 0}})
    assert S.capability(zeros)["capability"] == 0


def test_summarizing_from_coverage_and_invented_claims():
    assert S.summarizing_score(0.5, 0.1) == pytest.approx(0.6 * 0.5 + 0.4 * 0.8)
    assert S.summarizing_score(1.0, 0.75) == pytest.approx(0.6)        # faithfulness floors at 0
    r = S.capability(entry(parts={"summarizing": {"coverage": 0.5, "invented_claim_rate": 0.1}}))
    assert r["parts"]["summarizing"] == pytest.approx(0.62)


def test_documents_and_files_given_apart_are_averaged():
    r = S.capability(entry(parts={"reading": {"tool_results": 0.6, "documents_files": {"documents": 0.7, "files": 0.9},
                                              "images": 0.4}}))
    assert r["reading_kinds"]["documents_files"] == pytest.approx(0.8)
    assert r["capability"] == pytest.approx(59.75)


def test_missing_part_is_incomplete_never_zero():
    e = entry()
    del e["parts"]["triage"]
    r = S.capability(e)
    assert r["status"] == "incomplete" and r["capability"] is None and "triage" in r["missing"]


def test_missing_tool_results_kind_is_incomplete_for_both_numbers():
    r = S.capability(entry(parts={"reading": {"documents_files": 0.8, "images": 0.4}}))
    assert r["status"] == "incomplete" and "reading.tool_results" in r["missing"]
    assert r["capability"] is None and r["capability_text_only"] is None


def test_missing_images_with_image_input_is_incomplete_but_text_only_is_given():
    r = S.capability(entry(parts={"reading": {"tool_results": 0.6, "documents_files": 0.8}}))
    assert r["status"] == "incomplete" and r["missing"] == ["reading.images"]
    assert r["capability_text_only"] == pytest.approx(61.75)


def test_text_only_model_scores_zero_on_images_and_is_labelled():
    r = S.capability(entry(image_input=False, parts={"reading": {"tool_results": 0.6, "documents_files": 0.8}}))
    assert r["status"] == "complete" and "text-only" in r["labels"]
    assert r["reading_kinds"]["images"] == 0.0
    assert r["capability"] == pytest.approx(59.75 - 20 * 0.4 / 3, abs=0.01)
    assert r["capability_text_only"] == pytest.approx(61.75)
    with pytest.raises(S.ScoreError):
        S.capability(entry(image_input=False))                       # an images score without image input


@pytest.mark.parametrize("bad", [1.2, -0.1, "0.5", True, float("nan")])
def test_part_values_must_be_in_0_to_1(bad):
    with pytest.raises(S.ScoreError):
        S.capability(entry(parts={"planning": bad}))


def test_trials_are_required_and_label_the_pass():
    e = entry()
    del e["trials"]
    with pytest.raises(S.ScoreError):
        S.capability(e)
    assert S.capability(entry(trials=3))["pass"] == "confirm"


def test_custom_weights_are_checked_and_rescaled():
    w = S.parse_weights("choosing_action=1,multi_step=1,reading=1,summarizing=1,triage=1,planning=1")
    r = S.capability(entry(), w)
    assert r["capability"] == pytest.approx(100 * (0.7 + 0.5 + 0.6 + 0.65 + 0.55 + 0.6) / 6, abs=0.01)
    with pytest.raises(S.ScoreError):
        S.parse_weights("choosing_action=1")
    with pytest.raises(S.ScoreError):
        S.check_weights({k: -1 for k in S.default_weights()})


def test_ranking_refuses_mixed_trial_counts_and_skips_the_16gb_gate():
    a, b = S.capability(entry("a")), S.capability(entry("b", trials=3))
    with pytest.raises(S.ScoreError):
        S.rank([a, b])
    big = S.capability(entry("big", fits_16gb=False, parts={"planning": 1.0}))
    assert S.rank([a, big]) == ["a"]


def test_equal_weights_check_reports_swaps():
    strong_tools = entry("tools", parts={"choosing_action": 0.9, "multi_step": 0.9, "triage": 0.2, "planning": 0.2,
                                         "summarizing": 0.2})
    strong_assistant = entry("assistant", parts={"choosing_action": 0.5, "multi_step": 0.5, "triage": 0.8,
                                                 "planning": 0.8, "summarizing": 0.8})
    same = S.ranking_change([strong_tools, strong_assistant])
    assert set(same["ranking"]) == {"tools", "assistant"}
    flip = S.ranking_change([strong_tools, strong_assistant],
                            weights={"choosing_action": 40, "multi_step": 40, "reading": 5, "summarizing": 5,
                                     "triage": 5, "planning": 5})
    assert flip["ranking"] == ["tools", "assistant"]
    assert flip["changed"] is (flip["ranking_other"] != flip["ranking"])
    if flip["changed"]:
        assert flip["swapped_pairs"] == [("tools", "assistant")]


def test_correlations_flag_parts_that_move_together_only_with_enough_models():
    rs = []
    for i in range(6):
        x = 0.1 + 0.15 * i
        rs.append(S.capability(entry(f"m{i}", parts={"triage": x, "planning": x / 2 + 0.1,
                                                     "multi_step": [0.3, 0.9, 0.1, 0.7, 0.5, 0.2][i]})))
    rep = S.part_correlations(rs)
    assert rep["models"] == 6 and rep["enough_models"]
    assert ["triage", "planning"] in rep["merge_candidates"]
    assert ["multi_step", "triage"] not in rep["merge_candidates"]
    few = S.part_correlations(rs[:3])
    assert not few["enough_models"] and few["merge_candidates"] == []


def test_score_cli(tmp_path, capsys):
    f = tmp_path / "parts.json"
    f.write_text(json.dumps([entry("a"), entry("b", parts={"planning": 0.9})]))
    assert main(["score", str(f), "--equal-weights-check"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ranking"] == ["b", "a"] and "equal_weights_check" in out
    g = tmp_path / "incomplete.json"
    e = entry()
    del e["parts"]["planning"]
    g.write_text(json.dumps(e))
    assert main(["score", str(g)]) == 3
    assert main(["score", str(f), "--weights", "reading=1"]) == 2
