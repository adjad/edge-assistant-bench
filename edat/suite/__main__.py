"""Command line for Edge Assistant Bench's compact core.

`plan`, `commands`, `score`, `correlate`, `collect`, `images` (no subcommand) and `toolread plan|show` start
nothing and contact nothing. `toolread run` and `images run` call a model, through the shared run guard;
with `--fake-engine` they call no engine at all.
"""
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


def _run_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", required=True, help="the engine's model id")
    p.add_argument("--out", required=True, help="results folder (outside the repository; held-out: under "
                                                "$EDAT_PRIVATE_DIR)")
    p.add_argument("--split", default="heldout", choices=("dev", "heldout"))
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--board-version", required=True)
    p.add_argument("--harness-commit", required=True)
    p.add_argument("--url", default="http://127.0.0.1:8000", help="the engine (loopback only)")
    p.add_argument("--lock", default=None, help="the heavy-job lock (default: the run guard's)")
    p.add_argument("--max-minutes", type=float, default=None)
    p.add_argument("--thinking", action="store_true", help="the model ships with thinking on")
    p.add_argument("--temperature", type=float, default=None, help="the model author's recommended setting")
    p.add_argument("--top-p", type=float, default=None)
    p.add_argument("--top-k", type=int, default=None)
    p.add_argument("--weights-sha256", default=None)
    p.add_argument("--device-id", default="this-mac")
    p.add_argument("--fake-engine", choices=("oracle", "blank"), default=None,
                   help="dry run: a fake engine in this process, no oMLX, no engine state touched")


def _device(device_id: str | None) -> dict:
    from edat.sidekick.ceiling.run import device_block
    return device_block(device_id or "this-mac")


def _common(a, ap) -> dict:
    if a.trials < 1:
        ap.error("--trials must be at least 1")
    sampling, source = None, "engine_default"
    if any(v is not None for v in (a.temperature, a.top_p, a.top_k)):
        from edat.models.base import Sampling
        sampling = Sampling(temperature=a.temperature, top_p=a.top_p, top_k=a.top_k, source="author_recommended")
        source = "author_recommended"
    kw = dict(model=a.model, split=a.split, trials=a.trials, board_version=a.board_version,
              harness_commit=a.harness_commit, base_url=a.url, lock=a.lock, max_minutes=a.max_minutes,
              sampling=sampling, sampling_source=source, thinking=a.thinking, weights_sha256=a.weights_sha256,
              device=_device(a.device_id), progress=lambda msg: print(msg, file=sys.stderr))
    if a.fake_engine:
        kw.update(fake=True, harbor=lambda: None, free_pct=lambda: 100)
    return kw


def _guarded(fn) -> int:
    from edat.runtime.run_guard import EXIT, GuardError, RunInterrupted
    try:
        rep = fn()
    except GuardError as exc:
        print(f"not started or stopped by the guard: {exc}", file=sys.stderr)
        return 1
    except RunInterrupted as exc:
        print(f"interrupted by {exc}; the engine restore and the report are in the results folder", file=sys.stderr)
        return 128 + exc.signum
    print(json.dumps({k: v for k, v in rep.items() if k not in ("engine_before",)}, indent=1, default=str))
    return EXIT[rep["outcome"]]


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
    c.add_argument("--run-dir", default=None, help="the pass's results folder (default under $EDAT_PRIVATE_DIR)")
    s = sub.add_parser("score", help="capability from per-part scores (JSON files)")
    s.add_argument("inputs", nargs="+")
    s.add_argument("--weights", help="part=w,... for a sensitivity check (all six parts)")
    s.add_argument("--equal-weights-check", action="store_true",
                   help="also say whether the ranking changes under equal weights")
    r = sub.add_parser("correlate", help="correlation between parts across models")
    r.add_argument("inputs", nargs="+")
    k = sub.add_parser("collect", help="raw records of one model's pass -> the parts file (runs nothing)")
    k.add_argument("run_dir")
    k.add_argument("--out", required=True)
    k.add_argument("--model", default=None)
    k.add_argument("--pass", dest="pass_name", choices=core.PASSES, default=None)
    k.add_argument("--perf-dir", default=None, help="performance documents of another folder (the screening "
                                                    "pass's, for a confirm pass)")
    im = sub.add_parser("images", help="Reading, images: the selection, or `run` it on an engine")
    im_sub = im.add_subparsers(dest="images_cmd")
    im_sub.add_parser("select", help="the selection (family: image indices); the default")
    ir = im_sub.add_parser("run", help="run the images through the vision runner (needs the go-ahead)")
    _run_args(ir)
    ir.add_argument("--image-input", required=True, choices=("yes", "no"),
                    help="does the model accept images? no: every item is recorded 'no image input'")
    t = sub.add_parser("toolread", help="Reading, what a tool returned: plan, show, init-heldout-seed, run")
    t_sub = t.add_subparsers(dest="toolread_cmd", required=True)
    tp = t_sub.add_parser("plan", help="sizes and checks of a split's cases (no model)")
    tp.add_argument("--split", default="dev", choices=("dev", "heldout"))
    ts = t_sub.add_parser("show", help="one development case and the messages sent")
    ts.add_argument("--index", type=int, required=True)
    t_sub.add_parser("init-heldout-seed", help="create the held-out seed under $EDAT_PRIVATE_DIR (once)")
    tr = t_sub.add_parser("run", help="run the cases on an engine (needs the go-ahead)")
    _run_args(tr)
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        if a.models is not None and a.models < 1:
            ap.error("--models must be at least 1")
        pl = core.plan(a.pass_name, a.models)
        print(json.dumps(pl, indent=1) if a.json else core.format_plan(pl))
        return 0
    if a.cmd == "commands":
        for i, x in enumerate(core.commands(a.model, a.pass_name, run_dir=a.run_dir), 1):
            print(f"# {i}. {x['run']} -> {', '.join(x['feeds']) or 'unscored measures'}"
                  + ("" if x["built"] is True else " (NOT BUILT)") + (f": {x['note']}" if x["note"] else ""))
            print(x["command"] if x["command"] else "# (no command yet)")
        return 0
    if a.cmd == "images":
        if a.images_cmd in (None, "select"):
            print(json.dumps(core.image_selection(), indent=1))
            return 0
        from edat.suite import images
        kw = _common(a, ap)
        if a.fake_engine:
            from edat.suite.fake import FakeClient
            kw["client"] = FakeClient(a.fake_engine)
        return _guarded(lambda: images.run(a.out, image_input=a.image_input == "yes", **kw))
    if a.cmd == "toolread":
        from edat.suite import toolread as T
        try:
            if a.toolread_cmd == "plan":
                print(json.dumps(T.plan(a.split), indent=1))
                return 0
            if a.toolread_cmd == "show":
                case = T.make_case(a.index, split="dev", seed=T.DEV_SEED)
                print(json.dumps({"case": case, "messages": T.messages(case)}, indent=1, ensure_ascii=False))
                return 0
            if a.toolread_cmd == "init-heldout-seed":
                print(f"held-out seed at {T.init_heldout_seed()}")
                return 0
        except T.ToolreadError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        kw = _common(a, ap)
        if a.fake_engine:
            from edat.suite.fake import FakeClient
            kw["client"] = FakeClient(a.fake_engine, cases=T.cases(a.split))
        return _guarded(lambda: T.run(a.out, **kw))
    if a.cmd == "collect":
        from edat.suite.collect import CollectError, collect
        try:
            entry = collect(a.run_dir, model=a.model, pass_name=a.pass_name, perf_dir=a.perf_dir)
        except CollectError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        Path(a.out).write_text(json.dumps(entry, indent=1) + "\n")
        res = S.capability(entry)
        print(json.dumps({"out": a.out, "model": entry["model"], "trials": entry["trials"], "status": res["status"],
                          "capability": res["capability"], "missing": res.get("missing"),
                          "incomplete": entry["incomplete"]}, indent=1))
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
