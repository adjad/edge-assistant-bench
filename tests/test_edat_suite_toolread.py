"""Edge Assistant Bench, Reading "what a tool returned" (edat/suite/toolread.py): generator, grading, runner.

No model and no engine: the run guard gets the in-memory fake oMLX, the model a fake client.
"""
import json

import pytest

from edat.runtime import run_guard as rg
from edat.suite import toolread as T
from edat.suite.__main__ import main
from edat.suite.fake import FakeClient
from tests.test_edat_runtime_run_guard import URL, FakeEngine


@pytest.fixture(scope="module")
def dev():
    return T.cases("dev")


def test_ninety_cases_seven_kinds_three_sizes_and_all_valid(dev):
    p = T.plan("dev")
    assert p["cases"] == 90 and p["invalid"] == {}
    assert set(p["by_kind"]) == set(T.KINDS) and min(p["by_kind"].values()) >= 12
    assert set(p["by_size"]) == set(T.SIZES)
    assert p["answer_modes"]["anchor"] and p["answer_modes"]["count"]
    assert p["result_tokens"]["max"] > 4 * p["result_tokens"]["min"]          # sizes really differ
    assert len({c["case_id"] for c in dev}) == 90
    assert all(c["distractors"] for c in dev)


def test_deterministic_and_the_seed_changes_everything(dev):
    assert T.manifest_sha256(T.cases("dev")) == T.manifest_sha256(dev)
    other = T.cases("dev", seed="another secret")
    assert T.manifest_sha256(other) != T.manifest_sha256(dev)
    same = sum(json.dumps(a["result"]) == json.dumps(b["result"]) for a, b in zip(dev, other))
    assert same == 0


def test_heldout_needs_the_private_seed(tmp_path, monkeypatch):
    monkeypatch.delenv("EDAT_PRIVATE_DIR", raising=False)
    with pytest.raises(T.ToolreadError):
        T.seed_for("heldout")
    monkeypatch.setenv("EDAT_PRIVATE_DIR", str(tmp_path))
    with pytest.raises(T.ToolreadError):
        T.seed_for("heldout")
    path = T.init_heldout_seed()
    first = path.read_text()
    assert T.init_heldout_seed().read_text() == first                         # never overwritten
    held = T.cases("heldout")
    assert held[0]["case_id"].startswith("tr-heldout-") and not T.plan("heldout")["invalid"]
    assert T.manifest_sha256(held) != T.manifest_sha256(T.cases("dev"))


def test_messages_hold_one_call_its_result_then_the_question_and_offer_no_tools(dev):
    msgs = T.messages(dev[0])
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool", "assistant", "user"]
    call = msgs[2]["tool_calls"][0]
    assert call["function"]["name"] == dev[0]["tool"] and msgs[3]["tool_call_id"] == call["id"]
    assert json.loads(msgs[3]["content"]) == dev[0]["result"]
    assert msgs[-1]["content"] == dev[0]["question"]


def _case(dev, kind, mode="anchor"):
    return next(c for c in dev if c["kind"] == kind and c["answer"]["mode"] == mode)


def test_grading_is_exact_first_value_wins(dev):
    c = _case(dev, "calendar")
    gold, wrong = c["answer"]["value"], c["wrong"][0]["value"]
    assert T.grade(f"It starts at {gold}.", c)["pass"]
    assert not T.grade(f"It starts at {wrong}.", c)["pass"]
    assert not T.grade(f"Either {wrong} or {gold}.", c)["pass"]               # a hedge that names a wrong value first
    assert T.grade(f"{gold} (it was {wrong} before it moved).", c)["pass"]
    assert not T.grade("", c)["pass"]
    n = _case(dev, "reminders", "count")
    v = n["answer"]["value"]
    assert T.grade(f"You have {v} open reminders, due by 2027-03-18.", n)["pass"]
    assert not T.grade(f"You have {v + 1}.", n)["pass"]


def test_run_through_the_guard_restores_the_engine_and_resumes(tmp_path, dev):
    fake = FakeEngine(models=("example-4b",))
    before = fake.loaded()
    out = tmp_path / "out"

    def go(client):
        return T.run(out, model="example-4b", split="dev", trials=1, board_version="b", harness_commit="abc1234",
                     weights_sha256="0" * 64, lock=str(tmp_path / "lock"), client=client,
                     engine=rg.Engine(URL, transport=fake.transport, sleep=lambda s: None),
                     harbor=lambda: None, free_pct=lambda: 80, progress=None)
    oracle = FakeClient("oracle", cases=dev)
    rep = go(oracle)
    assert rep["outcome"] == "finished" and rep["counts"]["ran"] == 90 and oracle.calls == 90
    assert fake.loaded() == before                                             # restored
    assert "POST /v1/models/example-4b/load" in fake.calls
    recs = [json.loads(x) for f in out.glob("runs/*/records.jsonl") for x in f.read_text().splitlines()]
    assert len(recs) == 90 and all(r["metrics"]["pass"] for r in recs)
    r = recs[0]
    assert r["tier"] == "quality" and r["suite"] == "toolread" and r["selection"]["tier"] == "compact"
    assert r["metrics"]["first_visible_token_s"] == 0.05 and r["model"]["id"] == "example-4b"
    again = FakeClient("blank")
    assert go(again)["counts"]["skipped_done"] == 90 and again.calls == 0


def test_heldout_run_refuses_a_folder_outside_the_private_one(tmp_path, monkeypatch):
    monkeypatch.setenv("EDAT_PRIVATE_DIR", str(tmp_path / "private"))
    with pytest.raises(rg.GuardError):
        T.run(tmp_path / "public", model="m", split="heldout", trials=1, board_version="b", harness_commit="abc1234",
              client=FakeClient("blank"), fake=True)


def test_cli_plan_show_and_fake_engine_run(tmp_path, capsys):
    assert main(["toolread", "plan"]) == 0
    assert '"cases": 90' in capsys.readouterr().out
    assert main(["toolread", "show", "--index", "4"]) == 0
    assert '"tool_calls"' in capsys.readouterr().out
    rc = main(["toolread", "run", "--model", "example-4b", "--out", str(tmp_path / "o"), "--split", "dev",
               "--board-version", "b", "--harness-commit", "abc1234", "--lock", str(tmp_path / "lock"),
               "--fake-engine", "blank"])
    assert rc == 0
    rep = json.loads((tmp_path / "o" / "run-report.json").read_text())
    assert rep["fake"] is True and rep["engine"] == "engine untouched"
