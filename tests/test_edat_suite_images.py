"""Edge Assistant Bench, Reading images (edat/suite/images.py): the compact selection through run_vision.

Fake engine only: no model, no oMLX, nothing written but the records.
"""
import json

from edat.suite import core, images
from edat.suite.__main__ import main


def _records(out):
    return [json.loads(x) for f in out.glob("runs/*/records.jsonl") for x in f.read_text().splitlines() if x.strip()]


def test_items_are_the_selection_with_one_question_each():
    its = list(images.items("dev"))
    sel = core.image_selection()
    assert len(its) == sum(len(v) for v in sel.values()) == 121
    assert all(len(meta["questions"]) == 1 and meta["questions"][0]["kind"] != "reading" for meta, _ in its)
    assert {meta["family"] for meta, _ in its} == set(sel)


def test_fake_engine_run_writes_one_record_per_question_and_resumes(tmp_path, capsys):
    out = tmp_path / "o"
    args = ["images", "run", "--model", "example-4b", "--out", str(out), "--split", "dev", "--image-input", "yes",
            "--board-version", "b", "--harness-commit", "abc1234", "--lock", str(tmp_path / "lock"),
            "--fake-engine", "oracle"]
    assert main(args) == 0
    recs = _records(out)
    assert len(recs) == 121 and {r["status"] for r in recs} == {"ok"}
    r = recs[0]
    assert r["tier"] == "vision" and r["suite"] == "v1" and r["selection"]["tier"] == "compact"
    assert r["selection"]["manifest_sha256"] == images.selection_sha256()
    assert r["metrics"]["first_visible_token_s"] == 0.05
    capsys.readouterr()
    assert main(args) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["counts"]["items_skipped_done"] == 121 and len(_records(out)) == 121


def test_a_text_only_model_is_recorded_not_applicable(tmp_path):
    out = tmp_path / "o"
    assert main(["images", "run", "--model", "text-1b", "--out", str(out), "--split", "dev", "--image-input", "no",
                 "--board-version", "b", "--harness-commit", "abc1234", "--lock", str(tmp_path / "lock"),
                 "--fake-engine", "blank"]) == 0
    recs = _records(out)
    assert len(recs) == 121 and {(r["status"], r["status_detail"]) for r in recs} == {("not_applicable",
                                                                                      "no image input")}
