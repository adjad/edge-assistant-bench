"""Edge Assistant Bench capability score: a pure function of six part scores.

    Capability = (20 x choosing_action + 20 x multi_step + 20 x reading + 10 x summarizing
                  + 15 x triage + 15 x planning) / sum of weights x 100

Each part is 0..1, its mean over cases and trials. The weights live in manifest.yaml.

Input, one JSON object per model (a list of them is accepted too):

    {"model": "example-4b", "trials": 1, "image_input": true, "fits_16gb": true,
     "parts": {"choosing_action": 0.7, "multi_step": 0.5,
               "reading": {"tool_results": 0.6, "documents_files": 0.8, "images": 0.4},
               "summarizing": 0.6,           # or {"coverage": 0.7, "invented_claim_rate": 0.1}
               "triage": 0.5, "planning": 0.6}}

`documents_files` may also be {"documents": x, "files": y} (their mean). A missing part, or a missing
reading kind, makes the result "incomplete" with no capability number. The one exception: a model with
`image_input: false` scores 0 on the images kind and is labelled text-only. Every result also carries
`capability_text_only`, with Reading as the mean of tool results and documents and files only.
"""
from __future__ import annotations

import math
from itertools import combinations

from edat.suite.core import PART_ORDER, READING_KINDS, manifest


class ScoreError(ValueError):
    pass


def default_weights() -> dict[str, float]:
    return {k: float(v) for k, v in manifest()["weights"].items()}


def equal_weights() -> dict[str, float]:
    return {k: 100.0 / len(PART_ORDER) for k in PART_ORDER}


def check_weights(weights: dict) -> dict[str, float]:
    if set(weights) != set(PART_ORDER):
        raise ScoreError(f"weights must name exactly the parts {', '.join(PART_ORDER)}")
    w = {k: float(weights[k]) for k in PART_ORDER}
    if any(v < 0 or math.isnan(v) for v in w.values()) or sum(w.values()) <= 0:
        raise ScoreError("weights must be non-negative with a positive sum")
    return w


def parse_weights(text: str) -> dict[str, float]:
    """`part=w,part=w,...` from the command line; every part must be named."""
    out = {}
    for item in filter(None, (x.strip() for x in text.split(","))):
        k, sep, v = item.partition("=")
        if not sep:
            raise ScoreError(f"weight {item!r} is not part=value")
        out[k.strip()] = float(v)
    return check_weights(out)


def _unit(name: str, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or math.isnan(v) or not 0 <= v <= 1:
        raise ScoreError(f"{name} must be a number from 0 to 1, got {v!r}")
    return float(v)


def summarizing_score(coverage: float, invented_claim_rate: float) -> float:
    """S = 0.6 x coverage + 0.4 x faithfulness, faithfulness = max(0, 1 - 2 x invented-claim rate)."""
    c = _unit("summarizing coverage", coverage)
    r = _unit("summarizing invented_claim_rate", invented_claim_rate)
    return 0.6 * c + 0.4 * max(0.0, 1.0 - 2.0 * r)


def _part(parts: dict, name: str, missing: list[str]) -> float | None:
    v = parts.get(name)
    if v is None:
        missing.append(name)
        return None
    if name == "summarizing" and isinstance(v, dict):
        if "coverage" not in v or "invented_claim_rate" not in v:
            missing.append("summarizing.coverage/invented_claim_rate")
            return None
        return summarizing_score(v["coverage"], v["invented_claim_rate"])
    return _unit(name, v)


def _reading(parts: dict, image_input: bool, missing: list[str]) -> tuple[dict, list[str]]:
    r = parts.get("reading")
    labels = []
    if r is None:
        missing.append("reading")
        return {}, labels
    if not isinstance(r, dict):
        raise ScoreError("reading must be {tool_results, documents_files, images}")
    kinds = {}
    for k in READING_KINDS:
        v = r.get(k)
        if k == "documents_files" and isinstance(v, dict):
            if v.get("documents") is None or v.get("files") is None:
                missing.append("reading.documents_files.documents/files")
                continue
            v = (_unit("reading documents", v["documents"]) + _unit("reading files", v["files"])) / 2
        if k == "images" and not image_input:
            if v not in (None, 0, 0.0):
                raise ScoreError("a model without image input cannot have an images score")
            kinds[k] = 0.0
            labels.append("text-only")
            continue
        if v is None:
            missing.append(f"reading.{k}")
            continue
        kinds[k] = _unit(f"reading.{k}", v)
    return kinds, labels


def _weighted(values: dict[str, float], w: dict[str, float]) -> float:
    return round(100 * sum(w[k] * values[k] for k in PART_ORDER) / sum(w.values()), 2)


def capability(entry: dict, weights: dict | None = None) -> dict:
    """One model's result: capability, capability_text_only, the part values, labels, and status
    "complete" or "incomplete" (with what is missing). Never treats a missing part as zero, except the
    images kind of a model declared without image input."""
    w = check_weights(weights) if weights is not None else default_weights()
    parts = entry.get("parts")
    if not isinstance(parts, dict):
        raise ScoreError("the input needs a `parts` object")
    t = entry.get("trials")
    if not isinstance(t, int) or isinstance(t, bool) or t < 1:
        raise ScoreError("the input needs `trials`, the number of trials per case (1 screening, 3 confirm)")
    image_input = entry.get("image_input", True)
    missing: list[str] = []
    values: dict[str, float] = {}
    for name in PART_ORDER:
        if name == "reading":
            continue
        v = _part(parts, name, missing)
        if v is not None:
            values[name] = v
    kinds, labels = _reading(parts, bool(image_input), missing)
    out = {"model": entry.get("model"), "trials": t,
           "pass": {1: "screening", 3: "confirm"}.get(t, f"{t}-trial"),
           "labels": labels, "fits_16gb": entry.get("fits_16gb"), "reading_kinds": kinds,
           "weights": w, "capability": None, "capability_text_only": None}
    text_kinds = [k for k in ("tool_results", "documents_files") if k in kinds]
    if len(text_kinds) == 2:
        tv = dict(values, reading=sum(kinds[k] for k in text_kinds) / 2)
        if all(k in tv for k in PART_ORDER):
            out["capability_text_only"] = _weighted(tv, w)
    if len(kinds) == len(READING_KINDS):
        values["reading"] = sum(kinds.values()) / len(kinds)
    out["parts"] = {k: round(values[k], 4) for k in PART_ORDER if k in values}
    if missing:
        out.update(status="incomplete", missing=missing)
        return out
    out.update(status="complete", missing=[], capability=_weighted(values, w))
    return out


# ------------------------------------------------------------------ ranking and sensitivity

def rank(results: list[dict], key: str = "capability") -> list[str]:
    """Models in order, best first. Only complete results that fit a 16 GB Mac are ranked, and all must
    share one trial count: a one-trial score is never ranked with a three-trial score."""
    pool = [r for r in results if r.get(key) is not None and r.get("fits_16gb") is not False]
    if len({r["trials"] for r in pool}) > 1:
        raise ScoreError("results with different trial counts cannot be ranked together")
    return [r["model"] for r in sorted(pool, key=lambda r: (-r[key], str(r["model"])))]


def ranking_change(entries: list[dict], weights: dict | None = None, other: dict | None = None) -> dict:
    """Does the ranking change between two weightings (default: the manifest's against equal weights)?
    Returns both orders, whether they differ, and the pairs that swap."""
    a = rank([capability(e, weights) for e in entries])
    b = rank([capability(e, other if other is not None else equal_weights()) for e in entries])
    pos = {m: i for i, m in enumerate(b)}
    swaps = [(x, y) for x, y in combinations(a, 2) if pos[x] > pos[y]]
    return {"ranking": a, "ranking_other": b, "changed": a != b, "swapped_pairs": swaps}


# ------------------------------------------------------------------ do two parts move together?

def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def part_correlations(results: list[dict], *, threshold: float | None = None,
                      min_models: int | None = None) -> dict:
    """Pearson correlation of every pair of parts across models (complete results of one trial count).
    A pair at or above the threshold is a candidate to merge; with fewer than `min_models` models the
    report says so and flags nothing."""
    cfg = manifest()["correlation"]
    threshold = cfg["merge_threshold"] if threshold is None else threshold
    min_models = cfg["min_models"] if min_models is None else min_models
    pool = [r for r in results if r.get("status") == "complete"]
    if len({r["trials"] for r in pool}) > 1:
        raise ScoreError("results with different trial counts cannot be pooled")
    pairs = []
    for a, b in combinations(PART_ORDER, 2):
        r = pearson([x["parts"][a] for x in pool], [x["parts"][b] for x in pool])
        pairs.append({"parts": [a, b], "r": None if r is None else round(r, 3)})
    enough = len(pool) >= min_models
    flagged = [p["parts"] for p in pairs if enough and p["r"] is not None and abs(p["r"]) >= threshold]
    return {"models": len(pool), "enough_models": enough, "threshold": threshold, "pairs": pairs,
            "merge_candidates": flagged}
