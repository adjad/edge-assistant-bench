"""Command line for Edge Assistant Bench's compact core. Starts nothing and contacts nothing."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from edat.suite import core
from edat.suite import score as S


def _entries(paths: list[str]) -> list[dict]:
    out = []
    for p in paths:
        d = json.loads(Path(p).read_text())
        out.extend(d if isinstance(d, list) else [d])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m edat.suite",
                                 description="Edge Assistant Bench: agents for edge devices, tested on assistant tasks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="parts, sizes, paces and hours (no model, no engine)")
    p.add_argument("--pass", dest="pass_name", choices=core.PASSES, default="screening")
    p.add_argument("--models", type=int, default=None, help="models in the line-up (default 16 screening, 6 confirm)")
    p.add_argument("--json", action="store_true")
    c = sub.add_parser("commands", help="print the commands for one model, in order (runs nothing)")
    c.add_argument("--model", required=True)
    c.add_argument("--pass", dest="pass_name", choices=core.PASSES, default="screening")
    s = sub.add_parser("score", help="capability from per-part scores (JSON files)")
    s.add_argument("inputs", nargs="+")
    s.add_argument("--weights", help="part=w,... for a sensitivity check (all six parts)")
    s.add_argument("--equal-weights-check", action="store_true",
                   help="also say whether the ranking changes under equal weights")
    r = sub.add_parser("correlate", help="correlation between parts across models")
    r.add_argument("inputs", nargs="+")
    sub.add_parser("images", help="the images selection of Reading (family: image indices)")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        if a.models is not None and a.models < 1:
            ap.error("--models must be at least 1")
        pl = core.plan(a.pass_name, a.models)
        print(json.dumps(pl, indent=1) if a.json else core.format_plan(pl))
        return 0
    if a.cmd == "commands":
        for i, x in enumerate(core.commands(a.model, a.pass_name), 1):
            print(f"# {i}. {x['run']} -> {', '.join(x['feeds']) or 'unscored measures'}"
                  + ("" if x["built"] is True else " (NOT BUILT)") + (f": {x['note']}" if x["note"] else ""))
            print(x["command"] if x["command"] else "# (no command yet)")
        return 0
    if a.cmd == "images":
        print(json.dumps(core.image_selection(), indent=1))
        return 0
    try:
        entries = _entries(a.inputs)
        if a.cmd == "correlate":
            print(json.dumps(S.part_correlations([S.capability(e) for e in entries]), indent=1))
            return 0
        w = S.parse_weights(a.weights) if a.weights else None
        results = [S.capability(e, w) for e in entries]
        out: dict = {"results": results}
        if len({x["trials"] for x in results}) == 1:
            out["ranking"] = S.rank(results)
        else:
            out["ranking"] = None
            out["note"] = "different trial counts: not ranked together"
        if a.equal_weights_check:
            out["equal_weights_check"] = S.ranking_change(entries, w)
    except (S.ScoreError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0 if all(x["status"] == "complete" for x in results) else 3


if __name__ == "__main__":
    sys.exit(main())
