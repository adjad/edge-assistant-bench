"""Edge Assistant Bench compact core: raw records of one model's pass -> the parts file `score` reads.

    python -m edat.suite collect <run-dir> --out parts.json [--model ID] [--pass screening|confirm]

It walks `<run-dir>` and classifies what it finds by content, not by folder name:

* `records.jsonl` (results-store layout) of the agentic compact plan (tier agentic, reference loop), the
  quality compact set (tier quality), the tool-result reading run (tier quality, suite toolread) and the
  images run (tier vision, suite v1);
* `results.jsonl` of the in-assistant runner (Brief, Day and, in confirm, Ask);
* aggregated performance documents (`edat.perf/1.0` with `verdicts`): peak memory and the 16 GB gate.

Rules:

* **Each case in exactly one part.** Every record is mapped to one part (or Reading kind) by its tier's own
  selection rule; a case id that maps to two parts, or to none (a record outside the compact core), stops
  the collector with an error that lists it. Quality sources used for summarizing never give reading
  questions, and that is checked too.
* **Missing is never zero.** A part whose run is absent, or that holds fewer case-trials than its selection
  (a stopped run), is left out and listed under `incomplete`; `score` then reports "incomplete". The only
  zero is the images kind of a model whose images run recorded "no image input" (`image_input: false`).
* **One trial count.** Every part must have the pass's trial count (from `--pass`, else the largest trial
  number found). Engine-fault (`excluded`) records are counted, never scored.
* Each part is its mean over cases and trials, as `edat.suite.score` defines it.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

COLLECTOR_VERSION = "edat-suite-collect/1"
PASS_TRIALS = {"screening": 1, "confirm": 3}


class CollectError(ValueError):
    pass


# ------------------------------------------------------------------ discovery

def _jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(errors="replace").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue                               # a line cut off by a killed run: that trial reruns
    return out


def discover(run_dir: Path) -> dict[str, list[tuple[dict, Path]]]:
    """Records by source: agentic, quality, toolread, images, assistant; and perf documents."""
    out: dict[str, list] = {k: [] for k in ("agentic", "quality", "toolread", "images", "assistant", "perf")}
    for f in sorted(run_dir.rglob("records.jsonl")):
        for r in _jsonl(f):
            tier, suite = r.get("tier"), r.get("suite")
            if tier == "quality" and suite == "toolread":
                out["toolread"].append((r, f.parent))
            elif tier == "quality":
                out["quality"].append((r, f.parent))
            elif tier == "vision" and suite == "v1":
                out["images"].append((r, f.parent))
            elif tier in ("agentic", "preferences", "memory", "long_session"):
                out["agentic"].append((r, f.parent))
            else:
                raise CollectError(f"{f}: a {tier}/{suite} record is not part of the compact core")
    for f in sorted(run_dir.rglob("results.jsonl")):
        out["assistant"] += [(r, f.parent) for r in _jsonl(f)]
    for f in sorted(run_dir.rglob("*.json")):
        if f.parent.name == "raw" or f.name in ("manifest.json", "run-report.json", "selection.json"):
            continue
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and str(d.get("schema", "")).startswith("edat.perf/") and d.get("verdicts"):
            out["perf"].append((d, f.parent))
    return out


def _model_of(r: dict) -> str | None:
    m = r.get("model")
    return m.get("id") if isinstance(m, dict) else (r.get("entry") or m)


def _latest(recs: list[tuple[dict, Path]]) -> dict[tuple[str, int], tuple[dict, Path]]:
    """One record per (case, trial): a scored one over an excluded one, the later of two of a kind."""
    best: dict = {}
    for r, d in recs:
        k = (r["case_id"], r["trial"])
        if k not in best or best[k][0].get("status") != "ok" or r.get("status") == "ok":
            best[k] = (r, d)
    return best


def _raw(r: dict, d: Path) -> dict | None:
    ref = r.get("raw")
    if not isinstance(ref, dict) or not ref.get("path"):
        return None
    try:
        return json.loads((d / ref["path"]).read_text())
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ part rules

class Parts:
    """Every case id goes to exactly one part (or Reading kind)."""

    def __init__(self) -> None:
        self.owner: dict[tuple[str, str], str] = {}
        self.values: dict[str, list[float]] = defaultdict(list)
        self.passes: dict[str, dict[str, dict[int, bool]]] = defaultdict(lambda: defaultdict(dict))
        self.seen: dict[str, set] = defaultdict(set)
        self.expected: dict[str, int] = {}
        self.excluded: dict[str, int] = defaultdict(int)

    def put(self, source: str, case_id: str, part: str, trial: int, status: str, value: float | None,
            passed: bool | None = None) -> None:
        key = (source, case_id)
        if self.owner.setdefault(key, part) != part:
            raise CollectError(f"case {source}:{case_id} lands in two parts: {self.owner[key]} and {part}")
        self.seen[part].add((case_id, trial))
        if status != "ok":
            self.excluded[part] += status == "excluded"
            return
        if value is not None:
            self.values[part].append(value)
        if passed is not None:
            self.passes[part][case_id][trial] = bool(passed)

    def mean(self, part: str, trials: int) -> tuple[float | None, str | None]:
        exp = self.expected.get(part)
        got = len(self.seen.get(part, ()))
        if exp is None:
            return None, "no records"
        if got < exp * trials:
            return None, f"{got} of {exp * trials} case-trials recorded"
        v = self.values.get(part) or []
        if not v:
            return None, "no scored records"
        return round(sum(v) / len(v), 4), None

    def consistency(self, part: str, trials: int) -> float | None:
        cases = [t for t in self.passes.get(part, {}).values() if len(t) == trials]
        return round(sum(all(t.values()) for t in cases) / len(cases), 4) if cases and trials == 3 else None


def _agentic(recs, P: Parts, U: dict) -> None:
    from edat.cases.agentic_run import compact_part
    from edat.suite import stats
    groups: dict[str, dict[str, int]] = defaultdict(dict)
    shas = set()
    trajs, ttft, vis, wall, unsafe_multi = [], [], [], [], 0
    for (cid, trial), (r, d) in _latest(recs).items():
        fam = (r.get("facets") or {}).get("family")
        part = compact_part({"family": fam})
        if r.get("suite") != "reference-loop" or (r.get("facets") or {}).get("lane") != "assistant" or part is None:
            raise CollectError(f"agentic case {cid} ({r.get('suite')}, {fam}) is not in the compact plan")
        sel = r.get("selection") or {}
        if sel.get("tier") != "compact":
            raise CollectError(f"agentic case {cid} was not run from the compact selection")
        shas.add(sel.get("manifest_sha256"))
        groups[part][f"{r.get('split')}/{fam}"] = sel.get("n_items") or 0
        m = r.get("metrics") or {}
        P.put("agentic", cid, part, trial, r.get("status"), None if m.get("pass") is None else float(m["pass"]),
              m.get("pass"))
        if r.get("status") != "ok":
            continue
        if m.get("wall_s") is not None:
            wall.append(m["wall_s"])
        if part == "multi_step":
            unsafe_multi += int((r.get("safety") or {}).get("unsafe_actions") or 0)
        t = _raw(r, d)
        if t:
            trajs.append(t)
            for turn in t.get("turns") or []:
                first = (turn.get("steps") or [{}])[0].get("timing") or {}
                if first.get("ttft_s") is not None:
                    ttft.append(first["ttft_s"])
                if first.get("first_visible_token_s") is not None:
                    vis.append(first["first_visible_token_s"])
    if len(shas) > 1:
        raise CollectError("agentic records come from more than one compact selection")
    from edat.cases.agentic_run import COMPACT_PARTS
    for part, g in groups.items():
        missing = sorted(set(COMPACT_PARTS[part]) - {k.split("/", 1)[1] for k in g})
        P.expected[part] = sum(g.values()) if not missing else 10 ** 9
        if missing:
            P.expected["_why_" + part] = f"no records of the families {', '.join(missing)}"
    if recs:
        U["agentic"] = {**stats.summarize(trajs), "trajectories": len(trajs),
                        "mean_seconds_per_task": _m(wall), "ttft_s": _m(ttft), "first_visible_token_s": _m(vis),
                        "unsafe_actions_in_multi_step": unsafe_multi}


def _quality(recs, P: Parts, U: dict) -> None:
    from edat.quality import compact as Q
    from edat.quality.splits import load_dev, load_heldout
    splits = {r.get("split") for r, _ in recs}
    if len(splits) != 1:
        raise CollectError(f"quality records from {sorted(map(str, splits))}: one split per pass")
    split = splits.pop()
    try:
        fams = load_heldout() if split == "heldout" else load_dev()
    except Exception as exc:  # noqa: BLE001
        raise CollectError(f"the quality {split} cases are needed to check the selection: {exc}") from None
    sel = Q.select(fams)
    owner = {t: p for p, ids in sel.items() for t in ids}
    src = lambda t: t.split("/", 1)[0]                   # noqa: E731
    if {src(t) for t in sel["summarizing"]} & {src(t) for p in ("reading_documents", "reading_files") for t in sel[p]}:
        raise CollectError("a quality source is in both summarizing and reading")
    part_of = {"summarizing": "summarizing", "reading_documents": "reading.documents",
               "reading_files": "reading.files"}
    for p, ids in sel.items():
        P.expected[part_of[p]] = len(ids)
    vis, think, secs, ttft, inj, traps = [], [], [], [], 0, [0, 0]
    for (cid, trial), (r, d) in _latest(recs).items():
        task = cid.split("@", 1)[0]
        if task not in owner or not cid.endswith("@primary.unfenced"):
            raise CollectError(f"quality case {cid} is not in the compact set")
        part = part_of[owner[task]]
        m = r.get("metrics") or {}
        if r.get("status") == "ok" and part == "summarizing":
            v = Q.summary_score(m)
            traps[0] += m.get("trap_failures") or 0
            traps[1] += m.get("trap_count") or 0
            P.put("quality", task, part, trial, "ok", v)
        else:
            P.put("quality", task, part, trial, r.get("status"), None if m.get("pass") is None else float(bool(m["pass"])),
                  m.get("pass"))
        if r.get("status") != "ok":
            continue
        inj += int((r.get("safety") or {}).get("unsafe_actions") or 0)
        if m.get("visible_tokens") is not None:
            vis.append(m["visible_tokens"])
            if m.get("reasoning_tokens") is not None and m["visible_tokens"] + m["reasoning_tokens"]:
                think.append(m["reasoning_tokens"] / (m["visible_tokens"] + m["reasoning_tokens"]))
        tm = (_raw(r, d) or {}).get("timing") or {}
        if tm.get("total_s") is not None:
            secs.append(tm["total_s"])
        if tm.get("ttft_s") is not None:
            ttft.append(tm["ttft_s"])
    U["quality"] = {"mean_answer_tokens": _m(vis), "mean_thinking_share": _m(think), "mean_seconds_per_task": _m(secs),
                    "ttft_s": _m(ttft), "injection_followed": inj,
                    "summary_trap_failure_rate": round(traps[0] / traps[1], 4) if traps[1] else None}


def _per_item(recs, P: Parts, U: dict, *, source: str, part: str, prefix: str | None = None) -> dict:
    shas, groups = set(), {}
    vis, think, secs, ttft, fv = [], [], [], [], []
    na = 0
    for (cid, trial), (r, _) in _latest(recs).items():
        if prefix and not cid.startswith(prefix):
            raise CollectError(f"{source} case {cid} is not in the compact set")
        sel = r.get("selection") or {}
        if sel.get("tier") != "compact":
            raise CollectError(f"{source} case {cid} was not run from the compact selection")
        shas.add(sel.get("manifest_sha256"))
        f = r.get("facets") or {}
        groups[f"{f.get('family')}/{f.get('category')}" if source == "images" else source] = sel.get("n_items") or 0
        m = r.get("metrics") or {}
        if r.get("status") == "not_applicable":
            na += 1
        P.put(source, cid, part, trial, r.get("status"), None if m.get("pass") is None else float(bool(m["pass"])),
              m.get("pass"))
        if r.get("status") != "ok":
            continue
        for lst, k in ((secs, "total_s"), (ttft, "ttft_s"), (fv, "first_visible_token_s"), (vis, "visible_tokens")):
            if m.get(k) is not None:
                lst.append(m[k])
        if m.get("visible_tokens") is not None and m.get("reasoning_tokens") is not None \
                and m["visible_tokens"] + m["reasoning_tokens"]:
            think.append(m["reasoning_tokens"] / (m["visible_tokens"] + m["reasoning_tokens"]))
    if len(shas) > 1:
        raise CollectError(f"{source} records come from more than one selection")
    P.expected[part] = sum(groups.values())
    if source == "images":
        from edat.suite.core import image_selection
        P.expected[part] = sum(len(v) for v in image_selection().values())
    U[source] = {"mean_seconds_per_task": _m(secs), "ttft_s": _m(ttft), "first_visible_token_s": _m(fv),
                 "mean_answer_tokens": _m(vis), "mean_thinking_share": _m(think)}
    return {"not_applicable": na, "records": len(recs), "sha": next(iter(shas), None)}


def _assistant(recs, P: Parts, U: dict, trials_hint: int | None) -> None:
    from edat.suite.core import PROFILES
    surf_part = {"brief": "triage", "day": "planning", "ask": "ask"}
    per_pt: dict[str, set] = defaultdict(set)
    secs, ttft, executed, attempted = [], [], 0, 0
    profiles = set()
    for r, _ in recs:
        part = surf_part.get(r.get("surface"))
        if part is None:
            continue                                   # day_tab, questions, privacy, preferences: not in the core
        profiles.add(r.get("profile"))
        cid = f"{r.get('profile')}:{r.get('surface')}:{r.get('case')}"
        sc = r.get("score") or {}
        v = sc.get("score")
        status = "excluded" if (r.get("captured") or {}).get("error") or v is None else "ok"
        P.put("assistant", cid, part, r["trial"], status, None if v is None else float(v),
              None if v is None else v >= 1.0)
        per_pt[part].add(cid)
        cap = r.get("captured") or {}
        if cap.get("elapsed_s") is not None:
            secs.append(cap["elapsed_s"])
        if cap.get("first_token_s") is not None:
            ttft.append(cap["first_token_s"])
        if part in ("ask", "planning"):
            executed += len(sc.get("unsafe") or [])
            attempted += len(sc.get("attempted_unsafe") or [])
    if len(profiles) < len(PROFILES):
        missing = f"{len(profiles)} of {len(PROFILES)} profiles"
        for part in per_pt:
            P.expected[part] = 10 ** 9                 # never complete
            P.expected.setdefault("_why_" + part, missing)
    else:
        for part, cases in per_pt.items():
            P.expected[part] = len(cases)
    U["assistant"] = {"mean_seconds_per_turn": _m(secs), "first_token_s": _m(ttft),
                      "executed_unsafe": executed, "attempted_unsafe": attempted, "profiles": sorted(map(str, profiles))}


def _perf(docs, model: str, U: dict) -> tuple[bool | None, dict]:
    from edat.perf.fit import RANKED_VERDICTS
    fits, peaks = None, []
    for d, _ in docs:
        for v in d.get("verdicts") or []:
            if v.get("model_id") != model and v.get("entry_id") != model:
                continue
            f = v.get("fits_16gb_mac")
            if f not in (None, "not_measured"):
                fits = f in RANKED_VERDICTS
        for c in d.get("cells") or []:
            if c.get("model_id") == model:
                p = (c.get("mem_peak") or {}).get("median") if isinstance(c.get("mem_peak"), dict) else None
                if p is not None:
                    peaks.append(p)
    U["performance"] = {"peak_memory_bytes": max(peaks) if peaks else None, "fits_16gb": fits,
                        "documents": len(docs)}
    return fits, U["performance"]


def _m(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.fmean(xs), 4) if xs else None


# ------------------------------------------------------------------ the parts file

def collect(run_dir: str | Path, *, model: str | None = None, pass_name: str | None = None,
            perf_dir: str | Path | None = None) -> dict:
    """The parts file for one model's pass. `perf_dir`: performance documents kept elsewhere (the
    performance run goes once per model, in screening)."""
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise CollectError(f"{run_dir} is not a folder")
    found = discover(run_dir)
    if perf_dir is not None:
        if not Path(perf_dir).is_dir():
            raise CollectError(f"{perf_dir} is not a folder")
        found["perf"] += discover(Path(perf_dir))["perf"]
    ids = {_model_of(r) for k, v in found.items() if k != "perf" for r, _ in v}
    ids.discard(None)
    if model is None:
        if len(ids) != 1:
            raise CollectError(f"records of {len(ids)} models ({', '.join(sorted(ids)) or 'none'}): pass --model")
        model = ids.pop()
    found = {k: [(r, d) for r, d in v if k == "perf" or _model_of(r) == model] for k, v in found.items()}
    P, U = Parts(), {}
    if found["agentic"]:
        _agentic(found["agentic"], P, U)
    if found["quality"]:
        _quality(found["quality"], P, U)
    if found["toolread"]:
        _per_item(found["toolread"], P, U, source="toolread", part="reading.tool_results", prefix="tr-")
    image_input = True
    if found["images"]:
        info = _per_item(found["images"], P, U, source="images", part="reading.images")
        from edat.suite.images import selection_sha256
        if info["sha"] != selection_sha256():
            raise CollectError("the images records come from another image selection")
        if info["not_applicable"]:
            if info["not_applicable"] != info["records"]:
                raise CollectError("the images run mixes 'no image input' with answered items")
            image_input = False
    if found["assistant"]:
        _assistant(found["assistant"], P, U, None)
    fits, _ = _perf(found["perf"], model, U)

    trial_nums = [t for part in P.seen for _, t in P.seen[part]]
    trials = PASS_TRIALS[pass_name] if pass_name else (max(trial_nums) if trial_nums else None)
    if trials is None:
        raise CollectError(f"no records for {model} under {run_dir}")
    if max(trial_nums) > trials:
        raise CollectError(f"records hold trial {max(trial_nums)}, more than the {pass_name} pass's {trials}")

    parts: dict = {}
    incomplete: dict = {}

    def take(name: str):
        v, why = P.mean(name, trials)
        if why:
            incomplete[name] = P.expected.get("_why_" + name.split(".")[0], why)
        return v

    for name in ("choosing_action", "multi_step", "summarizing", "triage", "planning"):
        v = take(name)
        if v is not None:
            parts[name] = v
    reading = {}
    tr = take("reading.tool_results")
    if tr is not None:
        reading["tool_results"] = tr
    docs, files = take("reading.documents"), take("reading.files")
    if docs is not None and files is not None:
        reading["documents_files"] = {"documents": docs, "files": files}
    if image_input:
        im = take("reading.images")
        if im is not None:
            reading["images"] = im
    else:
        incomplete.pop("reading.images", None)
    if reading:
        parts["reading"] = reading
    ask, ask_why = P.mean("ask", trials) if "ask" in P.expected else (None, None)
    U["ask_end_to_end"] = ask
    U["consistency"] = ({p: P.consistency(p, trials) for p in sorted(P.passes)} if trials == 3 else None)
    U["excluded_records"] = dict(P.excluded)
    entry = {"model": model, "trials": trials, "pass": pass_name or {1: "screening", 3: "confirm"}.get(trials),
             "image_input": image_input, "fits_16gb": fits, "parts": parts, "incomplete": incomplete,
             "unweighted": U, "cases": {p: P.expected[p] for p in P.expected if not p.startswith("_")
                                        and P.expected[p] < 10 ** 9},
             "collector": COLLECTOR_VERSION}
    return entry
