"""Edge Assistant Bench compact core: Reading, images (one third of part 3).

Runs the compact image selection (`core.image_selection()`: 11 media V1 families x 11 images x 1 question,
a prefix of the media core tier's order) through the media tier's own `run_vision`, one record per
question per trial. Images are rendered in memory from the split's seed (the held-out seed lives only at
`$EDAT_PRIVATE_DIR/media/heldout_seed`); nothing is written but the records.

A model declared without image input (`--image-input no`) makes no engine call: every item is recorded
`not_applicable`, "no image input", and the collector labels the model text-only. Every engine call goes
through the shared run guard. A rerun with the same OUT resumes.

    python -m edat.suite images                      # the selection (family: image indices)
    python -m edat.suite images run --model ID --out DIR --image-input yes|no --split heldout --trials 1 ...
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from pathlib import Path

SUITE = "v1"


def items(split: str, *, seed: str | None = None):
    """(meta, png) per selected image, its questions cut to the first one in the core tier's order."""
    from edat.media.tiers import load_manifest
    from edat.media.vision.generate import build, tier_questions
    from edat.suite.core import QUESTIONS_PER_IMAGE, image_selection
    qseed = load_manifest("core").seed
    for fam, idx in image_selection().items():
        for i in idx:
            meta, png, _ = build(fam, i, split=split, seed=seed)
            yield tier_questions(meta, questions_per_image=QUESTIONS_PER_IMAGE, reading=False, seed=qseed), png


def selection_sha256() -> str:
    from edat.suite.core import image_selection
    return hashlib.sha256(json.dumps(image_selection(), sort_keys=True).encode()).hexdigest()


def tier_run():
    from edat.media.tiers import TierRun
    from edat.suite.core import image_selection
    groups = {f"{SUITE}/{fam}": len(idx) for fam, idx in image_selection().items()}
    groups[SUITE] = sum(groups.values())
    return TierRun("compact", selection_sha256(), groups)


def done_items(out: Path) -> dict[str, set[int]]:
    """item id -> trials already recorded (ok, not_applicable)."""
    done: dict[str, set[int]] = {}
    for f in Path(out).glob("runs/*/records.jsonl"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
                if r.get("status") in ("ok", "not_applicable"):
                    done.setdefault(r["case_id"].split("/", 1)[0], set()).add(r["trial"])
            except (ValueError, KeyError, TypeError):
                continue
    return done


def run(out: str | Path, *, model: str, split: str, trials: int, image_input: bool, board_version: str,
        harness_commit: str, base_url: str = "http://127.0.0.1:8000", lock: str | None = None,
        max_minutes: float | None = None, client=None, engine=None, fake: bool = False, harbor=None,
        free_pct=None, sampling=None, sampling_source: str = "author_recommended", thinking: bool = False,
        weights_sha256: str | None = None, device: dict | None = None, seed: str | None = None,
        progress=print, install_signals: bool = True) -> dict:
    from edat.media.runner import RunConfig, open_sink, run_vision
    from edat.runtime import run_guard as rg
    out = Path(out).expanduser().resolve()
    if split == "heldout":
        priv = os.environ.get("EDAT_PRIVATE_DIR")
        if not priv or not out.is_relative_to(Path(priv).expanduser().resolve()):
            raise rg.GuardError("a held-out run writes under $EDAT_PRIVATE_DIR only")
    calls_engine = image_input and not fake
    key = None
    if client is None and calls_engine:
        base_url = rg.loopback_base_url(base_url)
        key = rg.read_engine_key()
        from edat.models import OmlxClient
        client = OmlxClient(model, base_url=base_url, api_key=key)
    if engine is None and calls_engine:
        engine = rg.Engine(base_url, api_key=key)
    run_id = time.strftime("%Y-%m-%dT%H-%M-%SZ", time.gmtime()) + "-" + secrets.token_hex(2)
    if weights_sha256 is None and not fake:
        raise rg.GuardError("a local record needs the model's weights_sha256 (--weights-sha256)")
    model_block = {"id": model, "role": "candidate", "weights_sha256": weights_sha256}
    if fake:
        model_block["weights_fingerprint"] = hashlib.sha256(b"edge-assistant-bench fake engine").hexdigest()
    if device is None:
        from edat.sidekick.ceiling.run import device_block
        device = device_block("this-mac")
    cfg = RunConfig(model=model_block,
                    runtime={"name": "fake" if fake else "omlx", "version": None}, thinking=thinking,
                    board_version=board_version, harness_commit=harness_commit, device=device, sampling=sampling,
                    sampling_source=sampling_source, trials=trials, split=split, run_id=run_id,
                    capabilities={"image": bool(image_input), "audio": False}, tier_run=tier_run())
    guard = rg.RunGuard(out, lock=lock or rg.LOCK, engine=engine, max_minutes=max_minutes,
                        harbor=harbor or rg.harbor_running, free_pct=free_pct or rg.memory_free_pct,
                        install_signals=install_signals)
    counts = {"items_ran": 0, "items_skipped_done": 0, "records": 0, "not_applicable": 0, "excluded": 0}
    with guard as g:
        g.report.update(run="images", model=model, split=split, trials=trials, image_input=bool(image_input),
                        selection_sha256=selection_sha256(), fake=fake)
        done = done_items(out)
        want = set(range(1, trials + 1))
        prepared = False
        with open_sink(out, run_id, tier="vision", suite=SUITE) as sink:
            for meta, png in items(split, seed=seed):
                if want <= done.get(meta["item_id"], set()):
                    counts["items_skipped_done"] += 1
                    continue
                if g.should_stop():
                    break
                if calls_engine and not prepared:
                    g.prepare(model)
                    prepared = True
                for rec in run_vision(client, [(meta, png)], cfg, sink, suite=SUITE):
                    g.note(rec["status"])
                    counts["records"] += 1
                    counts["not_applicable"] += rec["status"] == "not_applicable"
                    counts["excluded"] += rec["status"] == "excluded"
                counts["items_ran"] += 1
        g.report["counts"] = counts
    if progress:
        progress(f"images: {g.outcome}" + (f" ({g.stop_reason})" if g.stop_reason else ""))
    return g.report
