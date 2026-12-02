"""Edge Assistant Bench unscored measures from agentic trajectories (edat/suite/stats.py). Invented data."""
import json

from edat.suite import stats


def call(name, args, origin="model"):
    return {"name": name, "arguments": args, "arguments_raw": json.dumps(args), "origin": origin}


def traj(steps, final="Done, the meeting is moved."):
    return {"case_id": "x", "trial": 1, "turns": [{"user": "u", "steps": steps, "final_text": final}]}


def step(calls=(), text="", reasoning="", usage=None, malformed=0):
    return {"calls": list(calls), "text": text, "reasoning": reasoning, "usage": usage or {}, "malformed": malformed}


def test_repeats_need_the_same_tool_and_the_same_arguments():
    t = traj([step([call("find_event", {"q": "a", "n": 1})]),
              step([call("find_event", {"n": 1, "q": "a"}), call("find_event", {"q": "b"})]),
              step([call("find_event", {"q": "a", "n": 1})]),
              step([call("find_event", {"q": "a", "n": 1}, origin="host")])])
    s = stats.trial_stats(t)
    assert s["calls"] == 4 and s["repeated_calls"] == 2 and s["steps"] == 4


def test_thinking_share_uses_tokens_when_reported_else_characters():
    by_tokens = traj([step(usage={"completion_tokens": 100, "reasoning_tokens": 25})])
    assert stats.trial_stats(by_tokens)["thinking_share"] == 0.25
    by_chars = traj([step(text="abc", reasoning="abcdefg", usage={"completion_tokens": 10})])
    s = stats.trial_stats(by_chars)
    assert s["thinking_share"] == 0.7 and s["thinking_basis"] == "characters"


def test_summary_over_trials():
    a = traj([step([call("t", {"a": 1})]), step([call("t", {"a": 1})], malformed=1)])
    b = traj([step([call("t", {"a": 2})])], final="")
    s = stats.summarize([a, b])
    assert s["trials"] == 2
    assert s["share_trials_with_repeat"] == 0.5 and s["mean_repeats_per_trial"] == 0.5
    assert s["mean_steps"] == 1.5 and s["mean_malformed_calls"] == 0.5
    assert s["mean_answer_tokens"] > 0
    assert stats.summarize([]) == {"trials": 0}


def test_load_trajectories_reads_a_run_store(tmp_path):
    raw = tmp_path / "runs" / "r1" / "raw"
    raw.mkdir(parents=True)
    (raw / "a.json").write_text(json.dumps(traj([step()])))
    (raw / "b.json").write_text("{not json")
    (raw / "c.json").write_text(json.dumps({"other": 1}))
    assert len(stats.load_trajectories(tmp_path)) == 1


def test_a_real_trial_result_trajectory_has_the_fields_used():
    """The fields come from TrialResult.trajectory() (edat/cases/runner.py) via the loop's to_record()."""
    from edat.loop import CallRecord, StepRecord, TurnTrace
    c = CallRecord(step=1, index=0, id="c1", name="t", arguments_raw="{}", arguments={}, parse_error=None,
                   known=True, offered=True)
    tr = TurnTrace(steps=[StepRecord(1, "hi", "", "stop", [c], {"completion_tokens": 3}, {"ttft_s": 0.1})],
                   final_text="hi").to_record()
    s = stats.trial_stats({"turns": [tr]})
    assert s["calls"] == 1 and s["steps"] == 1
