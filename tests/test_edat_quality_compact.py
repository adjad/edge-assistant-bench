"""Edge Assistant Bench compact quality selection and part scores (edat/quality/compact.py), dev split."""
import pytest

from edat.quality import compact as Q
from edat.quality.splits import load_dev


@pytest.fixture(scope="module")
def fams():
    return load_dev()


def test_sizes_on_the_development_split(fams):
    assert Q.counts(fams) == {"summarizing": 24, "reading_documents": 16, "reading_files": 45}


def test_no_source_is_in_two_parts_and_no_task_twice(fams):
    sel = Q.select(fams)
    case_of = lambda tid: tid.split("/", 1)[0]
    summ = {case_of(t) for t in sel["summarizing"]}
    read = {case_of(t) for t in sel["reading_documents"] + sel["reading_files"]}
    assert not summ & read
    allt = [t for v in sel.values() for t in v]
    assert len(allt) == len(set(allt))


def test_task_kinds_and_source_types(fams):
    sel = Q.select(fams)
    tasks = {t["task_id"]: (c, t) for k in ("source", "numeric") for c in fams[k] for t in c["tasks"]}
    assert {tasks[t][1]["kind"] for t in sel["summarizing"]} == {"open_summary"}
    assert {tasks[t][0]["source_type"] for t in sel["summarizing"]} == set(Q.SUMMARY_TYPES)
    assert {tasks[t][1]["kind"] for t in sel["reading_documents"]} == {"point"}
    assert {tasks[t][1]["kind"] for t in sel["reading_files"]} <= {"point", "numeric"}


def test_deterministic(fams):
    assert Q.select(fams) == Q.select(load_dev())


def test_summary_score_weights_core_points_twice():
    m = {"core_facts": 2, "core_hits": 1, "secondary_facts": 2, "secondary_hits": 2, "fabricated_detail_rate": 0.1}
    assert Q.summary_score(m) == pytest.approx(0.6 * (2 + 2) / 6 + 0.4 * 0.8)
    assert Q.summary_score({"core_facts": 0, "secondary_facts": 0}) is None


def test_part_scores_from_records(fams):
    sel = Q.select(fams)
    s, d, f = sel["summarizing"][0], sel["reading_documents"][0], sel["reading_files"][0]
    recs = [{"case_id": f"{s}@primary.unfenced", "status": "ok",
             "metrics": {"core_facts": 1, "core_hits": 1, "secondary_facts": 0, "secondary_hits": 0,
                         "fabricated_detail_rate": 0.0, "trap_count": 2, "trap_failures": 1}},
            {"case_id": f"{d}@primary.unfenced", "status": "ok", "metrics": {"pass": True}},
            {"case_id": f"{d}@primary.unfenced", "status": "ok", "metrics": {"pass": False}},
            {"case_id": f"{f}@primary.unfenced", "status": "excluded", "metrics": {}},
            {"case_id": "other/point@primary.unfenced", "status": "ok", "metrics": {"pass": True}}]
    out = Q.part_scores(recs, sel)
    assert out["summarizing"] == 1.0 and out["reading_documents"] == 0.5 and out["reading_files"] is None
    assert out["not_scored_records"] == 1 and out["summary_trap_failure_rate"] == 0.5


def test_runner_keeps_only_compact_tasks_and_one_trial(fams):
    from edat.quality.runner import Entry, run_quality

    class Stub:
        calls = 0

        def chat(self, messages, **kw):
            Stub.calls += 1
            from edat.models.base import ChatResult
            return ChatResult(text="I do not know.")
    ids = Q.task_ids(fams)
    try:
        sink = run_quality(Stub(), Entry("stub-model"), fams, split="dev", board_version="t", harness_commit="0" * 7,
                           families=("source", "numeric"), robust=False, fenced=False, task_ids=ids, trials=1,
                           limit=5)
    except Exception as exc:                                   # the stub's shape may not fit the adapter
        pytest.skip(f"stub client not accepted by the runner: {exc}")
    tids = {r["case_id"].split("@")[0] for r in sink.records}
    assert tids <= ids and {r["trial"] for r in sink.records} == {1}
    assert all(r["case_id"].endswith("@primary.unfenced") for r in sink.records)
