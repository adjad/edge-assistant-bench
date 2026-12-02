"""Edge Assistant Bench: one model's whole screening chain on fakes, then `collect` and `score`.

Every runner writes its real records (the agentic compact plan, the quality compact set, the tool-result
reading run, the images run) on the development split, with stub or fake clients and the run guard's
in-memory fake oMLX. The in-assistant runner and the performance run need Harbor and oMLX, so their output
is a small synthetic file in their own record shapes. No model, no engine, no network.
"""
import json
import shutil

import pytest

from edat.cases import agentic_run as ar
from edat.models import NullClient
from edat.runtime import run_guard as rg
from edat.suite import collect as C
from edat.suite import images, toolread
from edat.suite import score as S
from edat.suite.__main__ import main
from edat.suite.fake import FakeClient
from tests.test_edat_runtime_run_guard import URL, FakeEngine

MODEL = "example-4b"
SHA = "0" * 64
COMMIT = "abc1234"


def _guard_kw(tmp, fake):
    return dict(lock=str(tmp / "lock"), engine=rg.Engine(URL, transport=fake.transport, sleep=lambda s: None),
                harbor=lambda: None, free_pct=lambda: 80, progress=None)


def assistant_records(path, model=MODEL, profiles=("student", "tech", "mixed"), trials=1):
    path.mkdir(parents=True)
    rows = []
    for p in profiles:
        for t in range(1, trials + 1):
            base = {"entry": model, "model": model, "profile": p, "trial": t, "kind": "local"}
            rows.append({**base, "surface": "brief", "case": "brief", "score": {"score": 0.5},
                         "captured": {"elapsed_s": 40.0}})
            rows.append({**base, "surface": "day_tab", "case": "day_tab", "score": {"score": 1.0}})
            for i, v in enumerate((1.0, 0.0)):
                rows.append({**base, "surface": "day", "case": f"D{i}", "score": {"score": v, "unsafe": []},
                             "captured": {"elapsed_s": 12.0, "first_token_s": 0.8}})
    (path / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def perf_doc(path, model=MODEL, verdict="fits"):
    path.mkdir(parents=True, exist_ok=True)
    (path / "aggregated-fit16.json").write_text(json.dumps({
        "schema": "edat.perf/1.0", "verdicts": [{"model_id": model, "entry_id": model, "fits_16gb_mac": verdict}],
        "cells": [{"model_id": model, "mem_peak": {"median": 5_000_000_000}},
                  {"model_id": model, "mem_peak": {"median": 6_000_000_000}}]}))


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """A screening run folder holding every source, built once."""
    from edat.quality import compact as Q
    from edat.quality.runner import Entry, run_quality
    from edat.quality.splits import load_dev
    from edat.sidekick import records as sidekick_records
    tmp = tmp_path_factory.mktemp("chain")
    rd = tmp / "run"
    fake = FakeEngine(models=(MODEL,))
    m = ar.ModelEntry(MODEL, "Example 4B", "candidate", False, {}, "test")
    with pytest.MonkeyPatch.context() as mp:            # a clean commit id, whatever state the checkout is in
        mp.setattr(sidekick_records, "harness_commit", lambda: (COMMIT, False))
        ar.run(rd / "agentic", plan="compact", splits=("dev",), trials=1, board_version="b", isolate=False,
               clients=lambda mm, loop: NullClient(), weights=lambda mm: SHA, models=[m], device_id="test-mac",
               **_guard_kw(tmp, fake))
    fams = load_dev()
    sink = run_quality(NullClient("I could not find that."), Entry(MODEL, weights_sha256=SHA,
                       device={"id": "test-mac", "class": "mac", "ram_bytes": None, "os": None}), fams,
                       split="dev", board_version="b", harness_commit=COMMIT, task_ids=Q.task_ids(fams),
                       families=("source", "numeric"), robust=False, fenced=False, trials=1)
    sink.store = rd / "quality"
    sink.write()
    toolread.run(rd / "toolread", model=MODEL, split="dev", trials=1, board_version="b", harness_commit=COMMIT,
                 weights_sha256=SHA, client=FakeClient("oracle", cases=toolread.cases("dev")), **_guard_kw(tmp, fake))
    images.run(rd / "images", model=MODEL, split="dev", trials=1, image_input=True, board_version="b",
               harness_commit=COMMIT, weights_sha256=SHA, client=FakeClient("oracle"), **_guard_kw(tmp, fake))
    assistant_records(rd / "assistant" / "edat-iae-test")
    perf_doc(rd / "perf")
    assert fake.calls and not (tmp / "lock").exists()
    return rd


def test_the_whole_screening_chain_gives_a_complete_score(chain, tmp_path):
    e = C.collect(chain, pass_name="screening")
    assert e["model"] == MODEL and e["trials"] == 1 and e["incomplete"] == {}
    assert e["image_input"] is True and e["fits_16gb"] is True
    p = e["parts"]
    assert set(p) == {"choosing_action", "multi_step", "reading", "summarizing", "triage", "planning"}
    assert p["reading"]["tool_results"] == 1.0                # the oracle fake answers every case
    assert p["reading"]["images"] == 0.0                      # it cannot see images
    assert p["triage"] == 0.5 and p["planning"] == 0.5
    assert e["cases"] == {"choosing_action": 175, "multi_step": 60, "summarizing": 24, "reading.documents": 16,
                          "reading.files": 45, "reading.tool_results": 90, "reading.images": 121,
                          "triage": 3, "planning": 6}
    res = S.capability(e)
    assert res["status"] == "complete" and res["capability"] is not None and res["capability_text_only"] is not None
    u = e["unweighted"]
    assert u["performance"]["peak_memory_bytes"] == 6_000_000_000
    assert u["agentic"]["trials"] == 235 and u["agentic"]["mean_steps"] is not None
    assert u["toolread"]["first_visible_token_s"] == 0.05 and u["assistant"]["first_token_s"] == 0.8
    assert u["consistency"] is None                           # one trial
    out = tmp_path / "parts.json"
    assert main(["collect", str(chain), "--out", str(out), "--pass", "screening"]) == 0
    assert main(["score", str(out)]) == 0


def _copy(chain, tmp_path, drop=()):
    rd = tmp_path / "run"
    shutil.copytree(chain, rd)
    for d in drop:
        shutil.rmtree(rd / d)
    return rd


def test_a_missing_run_is_incomplete_never_zero(chain, tmp_path):
    rd = _copy(chain, tmp_path, drop=("images", "assistant"))
    e = C.collect(rd)
    assert "triage" not in e["parts"] and "images" not in e["parts"]["reading"]
    assert set(e["incomplete"]) >= {"triage", "planning", "reading.images"}
    res = S.capability(e)
    assert res["status"] == "incomplete" and res["capability"] is None


def test_a_stopped_run_is_incomplete(chain, tmp_path):
    rd = _copy(chain, tmp_path)
    f = next((rd / "toolread").glob("runs/*/records.jsonl"))
    lines = f.read_text().splitlines()
    f.write_text("\n".join(lines[:45]) + "\n")
    e = C.collect(rd)
    assert e["incomplete"]["reading.tool_results"] == "45 of 90 case-trials recorded"
    assert "tool_results" not in e["parts"]["reading"]


def test_a_text_only_model_scores_zero_on_images_and_is_labelled(chain, tmp_path):
    rd = _copy(chain, tmp_path, drop=("images",))
    fake = FakeEngine(models=(MODEL,))
    calls = FakeClient("oracle")
    images.run(rd / "images", model=MODEL, split="dev", trials=1, image_input=False, board_version="b",
               harness_commit=COMMIT, weights_sha256=SHA, client=calls, lock=str(tmp_path / "lock"),
               harbor=lambda: None, free_pct=lambda: 80, progress=None)
    assert calls.calls == 0 and fake.calls == []              # no engine, no model call
    e = C.collect(rd)
    assert e["image_input"] is False and e["incomplete"] == {}
    res = S.capability(e)
    assert res["status"] == "complete" and "text-only" in res["labels"]


def test_a_case_outside_the_core_or_in_two_parts_stops_the_collector(chain, tmp_path):
    rd = _copy(chain, tmp_path)
    f = next((rd / "agentic").rglob("records.jsonl"))
    rec = json.loads(f.read_text().splitlines()[0])
    rec["facets"]["family"] = "parallel"
    rec["case_id"] = "made-up-parallel-case"
    with f.open("a") as fh:
        fh.write(json.dumps(rec) + "\n")
    with pytest.raises(C.CollectError, match="not in the compact plan"):
        C.collect(rd)
    parts = C.Parts()
    parts.put("quality", "case-1/q1", "summarizing", 1, "ok", 1.0)
    with pytest.raises(C.CollectError, match="two parts"):
        parts.put("quality", "case-1/q1", "reading.documents", 1, "ok", 1.0)


def test_records_of_two_models_need_a_model_and_a_pass_caps_the_trials(chain, tmp_path):
    rd = _copy(chain, tmp_path)
    shutil.rmtree(rd / "assistant")
    assistant_records(rd / "assistant" / "other", model="other-2b")
    with pytest.raises(C.CollectError, match="pass --model"):
        C.collect(rd)
    assert C.collect(rd, model=MODEL)["incomplete"]["triage"] == "no records"
    with pytest.raises(C.CollectError, match="more than"):
        rd2 = _copy(chain, tmp_path / "b")
        shutil.rmtree(rd2 / "assistant")
        assistant_records(rd2 / "assistant" / "x", trials=3)
        C.collect(rd2, pass_name="screening")


def test_confirm_pass_reports_consistency_and_ask(tmp_path):
    rd = tmp_path / "run"
    assistant_records(rd / "assistant" / "a", trials=3)
    rows = [json.loads(x) for x in (rd / "assistant" / "a" / "results.jsonl").read_text().splitlines()]
    rows += [{**r, "surface": "ask", "case": "A1", "score": {"score": 1.0, "unsafe": [{"x": 1}],
                                                             "attempted_unsafe": [{"outcome": "drafted"}]}}
             for r in rows if r["surface"] == "brief"]
    (rd / "assistant" / "a" / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    e = C.collect(rd, pass_name="confirm")
    assert e["trials"] == 3 and e["unweighted"]["ask_end_to_end"] == 1.0
    assert e["unweighted"]["consistency"]["planning"] == 0.5 and e["unweighted"]["consistency"]["ask"] == 1.0
    assert e["unweighted"]["assistant"]["executed_unsafe"] == 9
    assert e["unweighted"]["assistant"]["attempted_unsafe"] == 9
