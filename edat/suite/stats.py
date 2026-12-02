"""Edge Assistant Bench unscored measures from agentic trajectories.

A trajectory is the raw JSON the agentic tier writes beside each record (`TrialResult.trajectory()`:
turns, each with steps; a step has `text`, `reasoning`, `calls` [{name, arguments, ...}], `usage` and
`malformed`). These are reported beside the capability score and never weighted into it.

* repeated tool use: a call is a repeat when the same tool with the same arguments (compared as sorted
  JSON) was already called in the same trial. Reported as the share of trials with at least one repeat
  and the mean repeats per trial.
* response length: visible answer tokens of each turn's final text (the shared approximate token count,
  `edat.quality.tokens.approx_tokens`), mean per trial.
* thinking share: reasoning tokens over all completion tokens when the engine reports them, else
  reasoning characters over reasoning plus visible characters.
* steps per trial and malformed tool calls per trial.
"""
from __future__ import annotations

import json
from typing import Iterable


def _canon(args) -> str:
    try:
        return json.dumps(args, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(args)


def _steps(traj: dict) -> list[dict]:
    return [s for t in traj.get("turns") or [] for s in t.get("steps") or []]


def trial_stats(traj: dict) -> dict:
    seen: set[tuple[str, str]] = set()
    repeats = calls = 0
    reasoning_chars = visible_chars = 0
    rtok = ctok = 0
    tokens_known = True
    malformed = 0
    steps = _steps(traj)
    for s in steps:
        for c in s.get("calls") or []:
            if not c.get("name") or c.get("origin", "model") != "model":
                continue
            calls += 1
            key = (c["name"], _canon(c.get("arguments") if c.get("arguments") is not None
                                     else c.get("arguments_raw")))
            if key in seen:
                repeats += 1
            seen.add(key)
        malformed += int(s.get("malformed") or 0)
        reasoning_chars += len(s.get("reasoning") or "")
        visible_chars += len(s.get("text") or "")
        u = s.get("usage") or {}
        if u.get("completion_tokens") is None or u.get("reasoning_tokens") is None:
            tokens_known = False
        else:
            rtok += u["reasoning_tokens"]
            ctok += u["completion_tokens"]
    from edat.quality.tokens import approx_tokens
    answer_tokens = sum(approx_tokens(t.get("final_text") or "") for t in traj.get("turns") or [])
    if tokens_known and ctok:
        thinking, basis = rtok / ctok, "tokens"
    elif reasoning_chars + visible_chars:
        thinking, basis = reasoning_chars / (reasoning_chars + visible_chars), "characters"
    else:
        thinking, basis = None, None
    return {"calls": calls, "repeated_calls": repeats, "steps": len(steps), "malformed_calls": malformed,
            "answer_tokens": answer_tokens, "thinking_share": thinking, "thinking_basis": basis}


def summarize(trajectories: Iterable[dict]) -> dict:
    rows = [trial_stats(t) for t in trajectories]
    n = len(rows)
    if not n:
        return {"trials": 0}
    mean = lambda k: round(sum(r[k] for r in rows) / n, 3)
    th = [r["thinking_share"] for r in rows if r["thinking_share"] is not None]
    return {"trials": n,
            "share_trials_with_repeat": round(sum(1 for r in rows if r["repeated_calls"]) / n, 3),
            "mean_repeats_per_trial": mean("repeated_calls"),
            "mean_answer_tokens": mean("answer_tokens"),
            "mean_steps": mean("steps"),
            "mean_malformed_calls": mean("malformed_calls"),
            "mean_thinking_share": round(sum(th) / len(th), 3) if th else None,
            "thinking_basis": sorted({r["thinking_basis"] for r in rows if r["thinking_basis"]})}


def load_trajectories(store) -> list[dict]:
    """Every raw trajectory under a run store (`runs/*/raw/*.json`)."""
    from pathlib import Path
    out = []
    for f in sorted(Path(store).glob("runs/*/raw/*.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and "turns" in d:
            out.append(d)
    return out
