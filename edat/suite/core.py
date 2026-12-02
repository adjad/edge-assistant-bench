"""Edge Assistant Bench compact core: the manifest, the time plan and the commands for one model.

Nothing here loads a model, contacts an engine or needs the network.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

MANIFEST = Path(__file__).with_name("manifest.yaml")
PASSES = ("screening", "confirm")
PART_ORDER = ("choosing_action", "multi_step", "reading", "summarizing", "triage", "planning")
READING_KINDS = ("tool_results", "documents_files", "images")
PROFILES = ("student", "tech", "mixed")
IMAGES_PER_FAMILY = 11
QUESTIONS_PER_IMAGE = 1


@lru_cache(maxsize=None)
def manifest(path: str | None = None) -> dict:
    m = yaml.safe_load(Path(path or MANIFEST).read_text())
    check(m)
    return m


def check(m: dict) -> None:
    """The manifest's own rules: six parts, weights 0..100 summing to 100, every run feeding known parts."""
    w = m["weights"]
    if tuple(w) != PART_ORDER or tuple(m["parts"]) != PART_ORDER:
        raise ValueError(f"the manifest must list the parts {PART_ORDER} in order")
    if any(not isinstance(v, (int, float)) or v < 0 for v in w.values()) or abs(sum(w.values()) - 100) > 1e-9:
        raise ValueError("weights must be non-negative and sum to 100")
    for r in m["runs"]:
        if set(r["feeds"]) - set(PART_ORDER):
            raise ValueError(f"run {r['id']} feeds an unknown part")
        if set(r["passes"]) - set(PASSES):
            raise ValueError(f"run {r['id']} names an unknown pass")


def trials(pass_name: str, m: dict | None = None) -> int:
    m = m or manifest()
    if pass_name not in PASSES:
        raise ValueError(f"unknown pass {pass_name!r}; one of {', '.join(PASSES)}")
    return int(m["passes"][pass_name]["trials"])


def perf_seconds(levels) -> float:
    """The performance run's duration at edat/perf/plans.py's assumed speeds: first token, the four
    context levels (10 repetitions), the agent replay with the cache on and defeated, load, the 16 GB fit."""
    from edat.perf.plans import Step, estimate_s
    steps = [Step("first_token", None, "plain", {}), Step("levels", None, "plain", {"levels": tuple(levels)}),
             Step("agent_replay", None, "plain", {"cache": "on"}),
             Step("agent_replay", None, "plain", {"cache": "defeated"}),
             Step("load", None, "plain", {}), Step("fit16", None, "plain", {})]
    return estimate_s(steps)


def run_seconds(run: dict, pass_name: str, m: dict | None = None) -> float:
    if pass_name not in run["passes"]:
        return 0.0
    if run["id"] == "performance":
        return perf_seconds(run["levels"])
    t = 1 if run.get("once_per_model") else trials(pass_name, m)
    return run["items"] * run["seconds_per_item"] * t


def plan(pass_name: str = "screening", models: int | None = None, m: dict | None = None) -> dict:
    """Rows (run, parts it feeds, items, trials, pace and its label, hours per model) and totals."""
    m = m or manifest()
    n = models if models is not None else m["passes"][pass_name]["lineup_default"]
    rows = []
    for r in m["runs"]:
        s = run_seconds(r, pass_name, m)
        if not s:
            continue
        rows.append({"run": r["id"], "feeds": r["feeds"] + r.get("also_reports", []), "items": r["items"],
                     "trials": 1 if r.get("once_per_model") else trials(pass_name, m),
                     "seconds_per_item": None if r["seconds_per_item"] is None else r["seconds_per_item"],
                     "pace": r["pace"], "built": r["built"], "hours_per_model": round(s / 3600, 2)})
    per_model = round(sum(x["hours_per_model"] for x in rows), 2)
    built = round(sum(x["hours_per_model"] for x in rows if x["built"] is True), 2)
    return {"name": m["name"], "pass": pass_name, "trials": trials(pass_name, m), "rows": rows,
            "hours_per_model": per_model, "hours_per_model_built_today": built,
            "models": n, "hours_lineup": round(per_model * n, 1),
            "previous_hours_per_model": m["previous_hours_per_model"]}


def format_plan(p: dict) -> str:
    out = [f"{p['name']}: {p['pass']} pass, {p['trials']} trial(s) per case", "",
           f"{'run':<26}{'feeds':<34}{'items':>6}{'trials':>7}{'s/item':>8}  {'pace':<9}{'built':<7}{'h/model':>8}"]
    for r in p["rows"]:
        spi = "-" if r["seconds_per_item"] is None else f"{r['seconds_per_item']:g}"
        out.append(f"{r['run']:<26}{','.join(r['feeds']):<34}{r['items']:>6}{r['trials']:>7}{spi:>8}  "
                   f"{r['pace']:<9}{'yes' if r['built'] is True else 'no':<7}{r['hours_per_model']:>8.2f}")
    lo, hi = p["previous_hours_per_model"]
    out += ["", f"hours per model: {p['hours_per_model']:.2f} ({p['hours_per_model_built_today']:.2f} for the runs "
                f"built today); before the compact core: {lo} to {hi}",
            f"hours for {p['models']} models: {p['hours_lineup']:.1f}",
            "paces marked assumed come from each tier's own plan code or spec; measured was timed on "
            "the reference Mac"]
    return "\n".join(out)


def image_selection() -> dict[str, list[int]]:
    """The images third of Reading: per V1 family, the first 11 image indices of the media core tier's
    seeded order (so compact images are core images), one question each (the first in the item's
    question order)."""
    from edat.media.tiers import load_manifest, select_vision
    v1 = select_vision(load_manifest("core"))["v1"]
    return {fam: list(sel["indices"][:IMAGES_PER_FAMILY]) for fam, sel in v1.items()}


def commands(model: str, pass_name: str = "screening", m: dict | None = None, *,
             run_dir: str | None = None) -> list[dict]:
    """The commands for one model and pass, in run order, ending with `collect` and `score`. Printed only:
    nothing is started. Every run writes under one folder per model and pass (`run_dir`), which `collect`
    reads. Placeholders in angle brackets are filled by whoever runs them (engine port, board version,
    commit, device, the model author's sampling, whether the model takes images)."""
    m = m or manifest()
    t = trials(pass_name, m)
    rd = run_dir or f"$EDAT_PRIVATE_DIR/runs/{model}/{pass_name}"
    out = []
    by_id = {r["id"]: r for r in m["runs"]}

    def add(run_id: str, cmd: str | None, note: str = "", feeds: list | None = None, built=None):
        r = by_id.get(run_id)
        if r is None or pass_name in r["passes"]:
            out.append({"run": run_id, "feeds": feeds if feeds is not None else r["feeds"] + r.get("also_reports", []),
                        "built": r["built"] if built is None else built, "command": cmd, "note": note})

    sampling = "--temperature <author's> --top-p <author's> --top-k <author's>"
    common = (f"--model {model} --split heldout --trials {t} --board-version <board version> "
              f"--harness-commit <commit> --url http://127.0.0.1:<engine port> --device-id <device> "
              f"--weights-sha256 <sha256> {sampling}")
    add("agentic", f"python -m edat.cases.agentic_run run --out {rd}/agentic --plan compact "
                   f"--board-version <board version> --trials {t} --model {model} "
                   f"--url http://127.0.0.1:<engine port>",
        "held-out split; plan first with: python -m edat.cases.agentic_run plan --out <dir> --plan compact")
    add("reading_tool_results", f"python -m edat.suite toolread run --out {rd}/toolread {common}",
        "once per machine first: python -m edat.suite toolread init-heldout-seed")
    add("quality", f"python -m edat.quality run --model {model} --base-url http://127.0.0.1:<engine port> "
                   f"--split heldout --set compact --trials {t} --board-version <board version> "
                   f"--harness-commit <commit> --device-id <device> --weights-sha256 <sha256> "
                   f"{sampling} --store {rd}/quality",
        "sampling: the model author's recommended settings; thinking as the model ships")
    add("images", f"python -m edat.suite images run --out {rd}/images --image-input <yes|no> {common}",
        "--image-input no records every item 'no image input' without an engine call")
    prof = " ".join(f"--profile {p}" for p in PROFILES)
    add("assistant_brief_day", f"python scripts/run_productbench.py --model {model} {prof} --surface brief,day "
                               f"--trials {t} --out {rd}/assistant",
        "Harbor must be closed; the run uses its own isolated ports")
    add("assistant_ask_brief_day", f"python scripts/run_productbench.py --model {model} {prof} "
                                   f"--surface ask,brief,day --trials {t} --out {rd}/assistant",
        "Ask is reported beside the score, not weighted")
    lv = " ".join(str(x) for x in by_id["performance"]["levels"])
    for plan_name, extra in (("speed", f" --levels {lv}"), ("load", ""), ("fit16", "")):
        add("performance", f"python -m edat.perf run --manifest <models.json> --models {model} --plan {plan_name}"
                           f"{extra} --engine http://127.0.0.1:<engine port> --out {rd}/perf/{plan_name}",
            "once per model, in the first pass it takes part in")
        add("performance", f"python -m edat.perf aggregate {rd}/perf/{plan_name}/<run id>/run-<run id>.json "
                           f"--out {rd}/perf/aggregated-{plan_name}.json", "cells and verdicts for the collector")
    perf = "" if "screening" in by_id["performance"]["passes"] and pass_name == "screening" else \
        f" --perf-dir {run_dir.rsplit('/', 1)[0] if run_dir else f'$EDAT_PRIVATE_DIR/runs/{model}'}/screening/perf"
    add("collect", f"python -m edat.suite collect {rd} --model {model} --pass {pass_name}{perf} --out {rd}/parts.json",
        "every part, or the list of what is incomplete; fails loudly if a case is in two parts",
        feeds=["the parts file"], built=True)
    add("score", f"python -m edat.suite score {rd}/parts.json", "", feeds=["capability"], built=True)
    return out
