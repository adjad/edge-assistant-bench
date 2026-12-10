#!/usr/bin/env python3
"""Screening pass (one trial) for the on-disk line-up: one command, resumable.

    EDAT_PRIVATE_DIR=<private folder> python scripts/run_screening.py --plan           # print, touch nothing
    EDAT_PRIVATE_DIR=<private folder> python scripts/run_screening.py --until 08:00    # run

Models run one at a time in the order below, each through five steps (agentic compact plan, tool-result
reading, quality compact set, images, in-assistant Brief and Day), then `collect` and `score`. Every step
holds the shared heavy-job lock through the run guard, which loads the one model and unloads it again.
Results go under $EDAT_PRIVATE_DIR/runs/<model>/screening/, and progress.md beside them is rewritten after
every step, as is LEADERBOARD.md (scripts/leaderboard.py).

Resume: run the same command again. Finished steps are skipped; the agentic, tool-result and images steps
continue from their last recorded case; an unfinished quality step or assistant profile starts over.
Stop: SIGINT or SIGTERM (the engine is restored), or create $EDAT_PRIVATE_DIR/runs/STOP to stop between steps.

`--reuse <folder> ...` first re-scores earlier in-assistant runs with today's scorer (no model) and places
their trial 1 Brief and Day records where the screening pass expects them, if the weights still match.

The performance run (speed, memory, 16 GB fit) is unscored and is not part of this script.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from edat.runtime import run_guard as rg  # noqa: E402
from scripts import leaderboard  # noqa: E402

BOARD = "compact-core-3"
URL = "http://127.0.0.1:8000"
PROFILES = ("student", "tech", "mixed")
MIN_FREE_GB = 4.0
BOARD_FILE = ROOT / "LEADERBOARD.md"
STEPS = ("agentic", "toolread", "quality", "images", "assistant")
# Rough minutes per step, from the manifest's assumed paces; used only for the plan and the --until cut-off.
EST_MIN = {"agentic": 40, "toolread": 15, "quality": 38, "images": 4, "assistant": 30}
# The two references, then every other model under 9B by weight size (the leaderboard's models), then the
# larger ones. (engine id, takes images, GB of weights)
LINEUP = (
    ("gemma-4-E4B-it-r5-step-01800-oQ4e-mtp", True, 5.2),
    ("gemma-4-E4B-it-oQ4e-mtp", True, 5.2),
    ("LFM3-1.7B-MLX-oQ6e", False, 1.4),
    ("LFM3-Omni-2B-MLX-8bit", True, 2.7),
    ("Qwen3.5-4B-oQ4e-mtp", True, 3.1),
    ("Spark-X2.6-4B-MLX-6bit", False, 3.1),
    ("Nanbeige4.3-3B-MLX-6bit", False, 3.2),
    ("gemma-4-E2B-it-oQ4e-mtp", True, 3.6),
    ("Ling-3.0-tiny-oQ4e", False, 4.3),
    ("gemma-4-E2B-it-oQ6e-mtp", True, 4.7),
    ("NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e-mtp", False, 5.2),   # its card lists text only
    ("gemma4_e4b_neon_unsloth_oQ4e-mtp", True, 5.2),
    ("Qwen3.5-9B-oQ4e-mtp", True, 5.8),                          # 9.7B parameters: not on the leaderboard
    ("gemma-4-12B-it-oQ4e-mtp", True, 7.5),
    ("Ornith-1.5-9B-oQ8e-mtp", True, 10.0),
)


class Stop(Exception):
    """End the whole pass cleanly (deadline, STOP file, memory)."""


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def private() -> Path:
    p = os.environ.get("EDAT_PRIVATE_DIR")
    if not p:
        sys.exit("set EDAT_PRIVATE_DIR to the private folder that holds the held-out cases")
    return Path(p).expanduser().resolve()


def runs_root() -> Path:
    return private() / "runs"


def model_dir(model: str) -> Path:
    return runs_root() / model / "screening"


def marker(model: str, name: str) -> Path:
    return model_dir(model) / "done" / f"{name}.json"


def mark(model: str, name: str, **info) -> None:
    p = marker(model, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": rg.utc_now(), **info}, indent=1))


def step_done(model: str, step: str) -> bool:
    if step == "assistant":
        return all(marker(model, f"assistant-{p}").exists() for p in PROFILES)
    return marker(model, step).exists()


def minutes_left(deadline: float | None) -> float | None:
    return None if deadline is None else (deadline - time.time()) / 60


def free_gb() -> float | None:
    pct = rg.memory_free_pct()
    if pct is None:
        return None
    return pct / 100 * os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def wait_for_room(size_gb: float, deadline: float | None, lock: str) -> None:
    """Before each load: the heavy lock free (someone else's is waited for, never removed) and memory free."""
    need = max(MIN_FREE_GB, size_gb + 2)
    short_since = None
    while True:
        if (runs_root() / "STOP").exists():
            raise Stop("the STOP file exists")
        left = minutes_left(deadline)
        if left is not None and left <= 0:
            raise Stop("the --until time was reached")
        if Path(lock).exists():
            log(f"waiting: {lock} is held by another job")
        else:
            free = free_gb()
            if free is not None and free >= need:
                return
            short_since = short_since or time.time()
            if time.time() - short_since > 20 * 60:
                raise Stop(f"only {free} GB free for 20 minutes; {need:.1f} GB needed")
            log(f"waiting: {free if free is None else round(free, 1)} GB free, {need:.1f} needed")
        time.sleep(60)


def child(argv: list[str]) -> int:
    """Run a step in its own process; an interrupt is passed on and waited for, so it can restore."""
    p = subprocess.Popen(argv, cwd=ROOT)
    try:
        return p.wait()
    except BaseException:
        p.send_signal(signal.SIGINT)
        try:
            p.wait(timeout=180)
        except subprocess.TimeoutExpired:
            p.kill()
        raise


class PeakMemory:
    """The engine process's largest footprint while a step runs, kept per model in memory.json."""

    def __init__(self, model: str, every_s: float = 2.0):
        self.path, self.every_s, self.peak = model_dir(model) / "memory.json", every_s, 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self) -> None:
        try:
            from edat.perf.memory import RusageProbe
            out = subprocess.run(["lsof", "-nP", "-iTCP:8000", "-sTCP:LISTEN", "-t"], capture_output=True,
                                 text=True, timeout=20).stdout.split()
            probe = RusageProbe(int(out[0]))
            while not self._stop.wait(self.every_s):
                self.peak = max(self.peak, probe.read().footprint)
        except Exception as exc:  # noqa: BLE001  (a missing number, never a failed step)
            log(f"memory not sampled: {type(exc).__name__}: {exc}")

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=30)
        old = json.loads(self.path.read_text()).get("peak_bytes", 0) if self.path.exists() else 0
        if self.peak:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"peak_bytes": max(old, self.peak)}))
        return False


# ------------------------------------------------------------------ the steps (True: finished)

def step_agentic(model, ctx) -> bool:
    argv = [sys.executable, "-m", "edat.cases.agentic_run", "run", "--out", str(model_dir(model) / "agentic"),
            "--plan", "compact", "--splits", "heldout", "--trials", "1", "--board-version", BOARD,
            "--model", model, "--url", URL, "--lock", ctx["lock"]]
    if ctx["left"] is not None:
        argv += ["--max-minutes", str(max(1, round(ctx["left"])))]
    return child(argv) == 0


def _suite_kwargs(model, ctx) -> dict:
    return dict(model=model, split="heldout", trials=1, board_version=BOARD, harness_commit=ctx["commit"],
                base_url=URL, lock=ctx["lock"], max_minutes=ctx["left"], sampling=ctx["sampling"],
                sampling_source=ctx["entry"].sampling_source, thinking=ctx["entry"].thinking,
                weights_sha256=ctx["sha"], device=ctx["device"], progress=log)


def step_toolread(model, ctx) -> bool:
    from edat.suite import toolread
    toolread.init_heldout_seed()                       # once per machine; never overwrites
    return toolread.run(model_dir(model) / "toolread", **_suite_kwargs(model, ctx))["outcome"] == "finished"


def step_images(model, ctx) -> bool:
    from edat.suite import images
    rep = images.run(model_dir(model) / "images", image_input=ctx["image"], **_suite_kwargs(model, ctx))
    return rep["outcome"] == "finished"


def _guard(model, name, ctx):
    engine = rg.Engine(URL, api_key=rg.read_engine_key())
    return rg.RunGuard(model_dir(model) / f"guard-{name}", lock=ctx["lock"], engine=engine)


def step_quality(model, ctx) -> bool:
    from edat.models import OmlxClient
    from edat.quality import compact
    from edat.quality.runner import Entry, run_quality
    from edat.quality.splits import load_heldout
    fams = load_heldout()
    role = ctx["entry"].role if ctx["entry"].role in ("baseline", "reference") else "candidate"
    entry = Entry(model, role=role, thinking=ctx["entry"].thinking, sampling=ctx["sampling"],
                  sampling_source=ctx["entry"].sampling_source, runtime={"name": "omlx", "version": None},
                  weights_sha256=ctx["sha"], device=ctx["device"])
    with _guard(model, "quality", ctx) as g:
        g.prepare(model)
        client = OmlxClient(model, base_url=URL, api_key=rg.read_engine_key())
        sink = run_quality(client, entry, fams, split="heldout", board_version=BOARD, harness_commit=ctx["commit"],
                           task_ids=compact.task_ids(fams), families=("source", "numeric"), robust=False,
                           fenced=False, trials=1)
        bad = sum(r["status"] != "ok" for r in sink.records)
        if not sink.records or bad > max(3, len(sink.records) // 50):
            log(f"quality: {bad} of {len(sink.records)} records failed; not saved, will rerun")
            g.stop(f"{bad} failed records")
        else:
            sink.store = model_dir(model) / "quality"
            sink.write()
    return g.outcome == "finished"


def step_assistant(model, ctx) -> bool:
    ok = True
    for profile in PROFILES:
        if marker(model, f"assistant-{profile}").exists():
            continue
        wait_for_room(ctx["size"], ctx["deadline"], ctx["lock"])
        left = minutes_left(ctx["deadline"])
        if left is not None and left < EST_MIN["assistant"] / len(PROFILES):
            raise Stop(f"not enough time left for the {profile} profile")
        out = model_dir(model) / "assistant" / profile
        if out.exists():                                # a partial earlier attempt would be counted twice
            aside = runs_root() / "_aborted" / f"{model}-{profile}-{int(time.time())}"
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(out), str(aside))
        with _guard(model, "assistant", ctx) as g:
            g.prepare(model)
            rc = child([sys.executable, "scripts/run_productbench.py", "--model", model, "--profile", profile,
                        "--surface", "brief,day", "--trials", "1", "--out", str(out)])
            metas = [json.loads(p.read_text()) for p in out.glob("*/meta.json")]
            good = rc == 0 and len(metas) == 1 and not metas[0].get("stopped")
            if not good:
                g.stop(f"the {profile} run did not finish (exit {rc})")
        if good and g.outcome == "finished":
            mark(model, f"assistant-{profile}")
        else:
            ok = False
            break
    return ok


RUNNERS = {"agentic": step_agentic, "toolread": step_toolread, "quality": step_quality, "images": step_images,
           "assistant": step_assistant}


# ------------------------------------------------------------------ reuse of earlier in-assistant records

def reuse(sources: list[str]) -> None:
    from scripts.productbench.engine_prep import weights_sha256
    from edat.sidekick.ceiling.models import model_dir_from_settings, scan
    folders = [str(Path(s).expanduser()) for s in sources]
    out = private() / "reused" / dt.datetime.now().strftime("rescored-%Y%m%d-%H%M%S")
    if child([sys.executable, "-m", "scripts.productbench.rescore", *folders, "--out", str(out)]) != 0:
        sys.exit("re-scoring failed; nothing was reused")
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines() if x.strip()]
    mdir = model_dir_from_settings()
    found = {m.engine_id: m for m in scan(mdir)[0]}
    picked: dict = {}
    for r in rows:
        model = r.get("model")
        if r.get("surface") in ("brief", "day") and r.get("trial") == 1 and model in found:
            picked.setdefault((model, r["profile"]), []).append(dict(r, entry=model))
    shas: dict = {}
    for (model, profile), recs in sorted(picked.items()):
        if marker(model, f"assistant-{profile}").exists():
            log(f"reuse: {model} {profile} already filled")
            continue
        if {r["surface"] for r in recs} != {"brief", "day"}:
            log(f"reuse: {model} {profile} lacks a surface; it will run")
            continue
        if len({r.get("run") for r in recs}) != 1:
            log(f"reuse: {model} {profile} comes from more than one run; it will run")
            continue
        shas.setdefault(model, weights_sha256(mdir / found[model].folder))
        recorded = _recorded_sha(folders, found[model].folder)
        if shas[model] != recorded:
            log(f"reuse: {model} weights differ from the earlier run's; it will run")
            continue
        d = model_dir(model) / "assistant" / profile / "reused"
        d.mkdir(parents=True, exist_ok=True)
        (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
        mark(model, f"assistant-{profile}", reused_from=recs[0].get("run"), weights_sha256=recorded,
             records=len(recs))
        log(f"reuse: {model} {profile}: {len(recs)} records from {recs[0].get('run')}")


def _recorded_sha(folders: list[str], model_folder: str) -> str | None:
    """The hash the earlier run wrote down (weights-sha256*.txt beside the run folders)."""
    name = Path(model_folder).name
    seen = set()
    for f in folders:
        for parent in (Path(f).parent, Path(f).parent.parent):
            for t in parent.glob("weights-sha256*.txt"):
                for line in t.read_text().splitlines():
                    bits = line.split()
                    if len(bits) >= 2 and bits[0] == name:
                        seen.add(bits[1])
    return seen.pop() if len(seen) == 1 else None


# ------------------------------------------------------------------ plan and progress

def result_of(model: str) -> dict | None:
    p = model_dir(model) / "parts.json"
    if not p.exists():
        return None
    from edat.suite import score
    e = json.loads(p.read_text())
    return {**score.capability(e), "parts_raw": e.get("parts") or {}}


def score_model(model: str) -> None:
    child([sys.executable, "-m", "edat.suite", "collect", str(model_dir(model)), "--model", model,
           "--pass", "screening", "--out", str(model_dir(model) / "parts.json")])


def _fmt(v) -> str:
    if isinstance(v, dict):
        return " / ".join(_fmt(x) for x in v.values())
    return "-" if v is None else f"{v:.2f}"


def table(models) -> str:
    from edat.suite.core import PART_ORDER
    lines = [f"# Screening progress ({dt.datetime.now():%Y-%m-%d %H:%M}), one trial, private",
             "", "| Model | Steps done | " + " | ".join(PART_ORDER) + " | Capability | Text-only |",
             "|" + "---|" * (len(PART_ORDER) + 4)]
    for model, _, _ in models:
        done = sum(step_done(model, s) for s in STEPS)
        r = result_of(model) or {}
        parts = r.get("parts_raw") or {}
        lines.append(f"| {model} | {done}/{len(STEPS)} | " + " | ".join(_fmt(parts.get(p)) for p in PART_ORDER)
                     + f" | {r.get('capability') or '-'} | {r.get('capability_text_only') or '-'} |")
    return "\n".join(lines) + "\n"


def write_progress(models, note: str) -> None:
    runs_root().mkdir(parents=True, exist_ok=True)
    try:
        body = table(models)
    except Exception as exc:  # noqa: BLE001  (the summary must never end a run)
        body = f"# Screening progress\n\n(table failed: {type(exc).__name__}: {exc})\n"
    (runs_root() / "progress.md").write_text(body + f"\nLast event: {note}\n")
    try:
        leaderboard.write(BOARD_FILE, runs_root())
    except Exception as exc:  # noqa: BLE001
        log(f"leaderboard not written: {type(exc).__name__}: {exc}")


def plan(models) -> None:
    total = 0
    for model, image, size in models:
        todo = [s for s in STEPS if not step_done(model, s)]
        mins = sum(EST_MIN[s] if s != "images" or image else 0 for s in todo)
        if "assistant" in todo:
            have = sum(marker(model, f"assistant-{p}").exists() for p in PROFILES)
            mins -= round(EST_MIN["assistant"] * have / len(PROFILES))
        total += mins
        print(f"{model:<46}{size:>5.1f} GB  {'images' if image else 'text':<7}"
              f"{mins / 60:>5.1f} h  to run: {', '.join(todo) or 'nothing'}")
    print(f"total about {total / 60:.1f} h (assumed paces; thinking models may take longer)")


# ------------------------------------------------------------------ the pass

def until_epoch(hhmm: str) -> float:
    h, m = (int(x) for x in hhmm.split(":"))
    now = dt.datetime.now()
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return (t if t > now else t + dt.timedelta(days=1)).timestamp()


def run_pass(models, deadline: float | None, lock: str) -> int:
    from edat.cases.agentic_run import model_entry, sampling_for
    from edat.sidekick.ceiling.models import model_dir_from_settings, scan
    from edat.sidekick.ceiling.run import device_block, weights_for
    from edat.sidekick.records import harness_commit

    sha, dirty = harness_commit()
    commit = sha + ("-dirty" if dirty else "")
    h = rg.harbor_running()
    if h:
        sys.exit(f"Harbor appears to be running ({h}); not starting")
    engine = rg.Engine(URL, api_key=rg.read_engine_key())
    listed = {m["id"] for m in engine.status()}
    if engine.loaded():
        sys.exit(f"a model is already loaded ({', '.join(engine.loaded())}); unload it first")
    mdir = model_dir_from_settings()
    found = {m.engine_id: m for m in scan(mdir)[0]}
    subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    log(f"screening pass at {commit}; {len(models)} models")
    failures = 0
    try:
        for model, image, size in models:
            if all(step_done(model, s) for s in STEPS):
                score_model(model)
                write_progress(models, f"{model} already complete")
                continue
            if model not in listed or model not in found:
                log(f"SKIP {model}: the engine does not list it")
                write_progress(models, f"skipped {model}: not served")
                continue
            entry = model_entry(model)
            ctx = {"lock": lock, "commit": commit, "entry": entry, "sampling": sampling_for(entry),
                   "image": image, "size": size, "deadline": deadline, "device": device_block("this-mac"),
                   "sha": weights_for(runs_root(), mdir, found[model])}
            model_failed = False
            for step in STEPS:
                if step_done(model, step):
                    continue
                wait_for_room(size, deadline, lock)
                ctx["left"] = minutes_left(deadline)
                if step == "quality" and ctx["left"] is not None and ctx["left"] < EST_MIN[step]:
                    raise Stop("not enough time left for the quality step")
                log(f"START {model} {step}")
                t0 = time.time()
                try:
                    with PeakMemory(model):
                        ok = RUNNERS[step](model, ctx)
                except Stop:
                    raise
                except Exception as exc:  # noqa: BLE001  (recorded; the next step still runs)
                    log(f"{model} {step} raised {type(exc).__name__}: {exc}")
                    ok = False
                mins = (time.time() - t0) / 60
                if ok and step != "assistant":
                    mark(model, step, minutes=round(mins, 1), commit=commit)
                log(f"END {model} {step}: {'done' if ok else 'NOT finished'} after {mins:.0f} min")
                score_model(model)
                write_progress(models, f"{model} {step} {'done' if ok else 'not finished'}")
                if engine.loaded():
                    raise Stop(f"a model is still loaded after {step}: {engine.loaded()}")
                if Path(f"{lock}.engine-save.json").exists():
                    raise Stop("the engine state was not restored; see the run report")
                if not ok:
                    model_failed = True
                    if step == "agentic":               # the model does not serve: skip its other steps
                        break
            failures = failures + 1 if model_failed else 0
            if failures >= 3:
                raise Stop("three models in a row had failed steps")
    except Stop as exc:
        log(f"STOPPED: {exc}")
        write_progress(models, f"stopped: {exc}")
        return 3
    except (KeyboardInterrupt, rg.RunInterrupted):
        write_progress(models, "interrupted")
        return 130
    write_progress(models, "pass finished")
    log("pass finished")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", action="store_true", help="print what is left and stop")
    ap.add_argument("--until", metavar="HH:MM", help="start nothing that cannot fit before this time")
    ap.add_argument("--only", action="append", default=[], help="engine id; repeat for several")
    ap.add_argument("--reuse", nargs="+", metavar="RUN_DIR", help="earlier in-assistant run folders")
    ap.add_argument("--lock", default=rg.LOCK)
    a = ap.parse_args()
    private()
    unknown = set(a.only) - {m[0] for m in LINEUP}
    if unknown:
        ap.error(f"not in the line-up: {', '.join(sorted(unknown))}")
    models = [m for m in LINEUP if not a.only or m[0] in a.only]
    if a.reuse:
        reuse(a.reuse)
    if a.plan:
        plan(models)
        return 0
    if a.reuse and not a.until:
        return 0                                        # reuse alone starts nothing

    def term(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, term)
    return run_pass(models, until_epoch(a.until) if a.until else None, a.lock)


if __name__ == "__main__":
    sys.exit(main())
