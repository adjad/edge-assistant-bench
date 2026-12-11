#!/usr/bin/env python3
"""Write LEADERBOARD.md from the results store: on-device models under 9B parameters that fit a 16 GB Mac.

    EDAT_PRIVATE_DIR=<private folder> python scripts/leaderboard.py [--out LEADERBOARD.md]

Reads each model's screening results under $EDAT_PRIVATE_DIR/runs/<model>/screening/ (parts.json, the
step markers and the peak memory the runner sampled). Writes aggregate numbers only: no cases, answers or
paths. Starts nothing and contacts no engine.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from edat.perf.constants import B16_BYTES  # noqa: E402
from edat.suite import score  # noqa: E402

MAX_PARAMS_B = 9.0
# engine id: (name, billions of parameters counted from the weight files, quantisation, note)
MODELS = {
    "gemma-4-E4B-it-r5-step-01800-oQ4e-mtp": ("Gemma 4 E4B, assistant-tuned (r5)", 7.9, "4-bit", "baseline"),
    "gemma-4-E4B-it-oQ4e-mtp": ("Gemma 4 E4B", 7.9, "4-bit", "reference"),
    "LFM3-1.7B-MLX-oQ6e": ("LFM3 1.7B", 1.7, "6-bit", ""),
    "LFM3-Omni-2B-MLX-8bit": ("LFM3 Omni 2B", 2.2, "8-bit", ""),
    "Qwen3.5-4B-oQ4e-mtp": ("Qwen3.5 4B", 4.7, "4-bit", ""),
    "Spark-X2.6-4B-MLX-6bit": ("Spark X2.6 4B", 4.1, "6-bit", ""),
    "Nanbeige4.3-3B-MLX-6bit": ("Nanbeige 4.3 3B", 4.2, "6-bit", ""),
    "gemma-4-E2B-it-oQ4e-mtp": ("Gemma 4 E2B", 5.1, "4-bit", ""),
    "Ling-3.0-tiny-oQ4e": ("Ling 3.0 tiny", 7.9, "4-bit", ""),
    "gemma-4-E2B-it-oQ6e-mtp": ("Gemma 4 E2B", 5.1, "6-bit", ""),
    "NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e-mtp": ("Nemotron 3.5 Bolt E4B", 8.8, "4-bit", ""),
    "gemma4_e4b_neon_unsloth_oQ4e-mtp": ("Gemma 4 E4B, Neon fine-tune", 7.9, "4-bit", ""),
    "Qwen3.5-9B-oQ4e-mtp": ("Qwen3.5 9B", 9.7, "4-bit", ""),
    "gemma-4-12B-it-oQ4e-mtp": ("Gemma 4 12B", 12.0, "4-bit", ""),
    "Ornith-1.5-9B-oQ8e-mtp": ("Ornith 1.5 9B", 9.7, "8-bit", ""),
}
PARTS = (("choosing_action", "Choosing"), ("multi_step", "Multi-step"), ("reading", "Reading"),
         ("summarizing", "Summarizing"), ("triage", "Triage"), ("planning", "Planning"))


def eligible(model: str) -> bool:
    return model in MODELS and MODELS[model][1] < MAX_PARAMS_B


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def provenance(folder: Path) -> str:
    """Which numbers were run for this board and which were carried over from an earlier run."""
    reused = []
    for f in sorted((folder / "done").glob("assistant-*.json")):
        run = _json(f).get("reused_from")
        if run:
            m = re.search(r"(\d{4})(\d\d)(\d\d)", run)
            reused.append("-".join(m.groups()) if m else "an earlier run")
    if not reused:
        return "all new"
    share = "" if len(reused) == 3 else f" ({len(reused)} of 3 profiles)"
    return f"Triage, Planning reused from {min(reused)}{share}; rest new"


def row(model: str, runs: Path) -> dict | None:
    folder = runs / model / "screening"
    entry = _json(folder / "parts.json")
    if not entry:
        return None
    res = score.capability(entry)
    agentic = (entry.get("unweighted") or {}).get("agentic") or {}
    peak = _json(folder / "memory.json").get("peak_bytes")
    return {"model": model, "result": res, "trials": entry.get("trials"), "provenance": provenance(folder),
            "ttft": agentic.get("ttft_s"), "per_task": agentic.get("mean_seconds_per_task"), "peak": peak,
            "fits": None if peak is None else peak <= B16_BYTES}


def _num(v, fmt="{:.1f}") -> str:
    return "–" if v is None else fmt.format(v)


def _part(res: dict, key: str) -> str:
    v = (res.get("parts") or {}).get(key)
    return "–" if v is None else f"{100 * v:.0f}"


def _line(rank: str, r: dict) -> str:
    name, params, quant, note = MODELS[r["model"]]
    res = r["result"]
    cells = [rank, name + (f" ({note})" if note else ""), f"{params:.1f}B", quant,
             f"**{_num(res.get('capability'))}**", _num(res.get("capability_text_only"))]
    cells += [_part(res, k) for k, _ in PARTS]
    cells += [_num(r["ttft"], "{:.2f} s"), _num(r["per_task"], "{:.1f} s"),
              "–" if r["peak"] is None else f"{r['peak'] / 2**30:.1f} GB", str(r["trials"]), r["provenance"]]
    return "| " + " | ".join(cells) + " |"


def render(runs: Path, today: str) -> str:
    rows = [r for m in MODELS if eligible(m) and (r := row(m, runs))]
    done = [r for r in rows if r["result"].get("capability") is not None]
    ranked = sorted((r for r in done if r["fits"] is not False), key=lambda r: -r["result"]["capability"])
    too_big = [r for r in done if r["fits"] is False]
    scored = {r["model"] for r in done}
    waiting = [MODELS[m][0] + f" ({MODELS[m][2]})" for m in MODELS if eligible(m) and m not in scored]
    head = ["#", "Model", "Params", "Weights", "Score", "Text only"] + [t for _, t in PARTS] + \
           ["First token", "Per task", "Peak memory", "Trials", "Results"]
    table = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out = ["# Leaderboard: on-device models under 9B (screening, 1 trial)", "",
           "Models under 9 billion parameters that fit a 16 GB Mac, ranked by the Edge Assistant Bench",
           "capability score (0 to 100, six parts). [How it is scored](docs/SCOPE.md).", "",
           f"Updated {today}. Measured on a MacBook Pro (M5 Pro, 24 GB) through oMLX. "
           "Written by `scripts/leaderboard.py`; do not edit by hand.", ""]
    if ranked:
        out += table + [_line(str(i), r) for i, r in enumerate(ranked, 1)]
    else:
        out += ["No model has all six parts scored yet."]
    if too_big:
        out += ["", "## Over the 16 GB memory budget (shown, not ranked)", ""] + table + \
               [_line("–", r) for r in too_big]
    if waiting:
        out += ["", "## Not scored yet", "", ", ".join(waiting) + "."]
    out += ["", "## Reading the table", "",
            "- **One trial per case** (the screening pass). Scores a few points apart are ties: a part with 60",
            "  cases has a 95 % interval of about plus or minus 13 points.",
            "- **Score** counts images as part of Reading, so a text-only model scores 0 there. **Text only**",
            "  leaves images out for every model.",
            "- The six part columns are 0 to 100.",
            "- **First token** and **Per task** are means over the tool-use cases. Models that think before",
            "  answering take longer per task.",
            "- **Peak memory** is the engine process's largest footprint seen during the run. A model is ranked",
            f"  if that is at most {B16_BYTES / 2**30:.0f} GB. This is an estimate made on a 24 GB Mac, not the",
            "  dedicated 16 GB fit test.",
            "- **Reused** results come from an earlier run with identical weights and cases, re-scored with the",
            "  current scorer.",
            "- The assistant-tuned baseline was trained on data from the assistant that Triage and Planning run",
            "  inside, so it has a home advantage on those two parts.", ""]
    return "\n".join(out)


def write(out: Path, runs: Path) -> None:
    out.write_text(render(runs, dt.date.today().isoformat()), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "LEADERBOARD.md"))
    a = ap.parse_args()
    priv = os.environ.get("EDAT_PRIVATE_DIR")
    if not priv:
        sys.exit("set EDAT_PRIVATE_DIR to the private folder that holds the runs")
    write(Path(a.out), Path(priv).expanduser() / "runs")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
