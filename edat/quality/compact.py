"""Edge Assistant Bench compact core: the quality tier's two compact selections, and their part scores.

Edge Assistant Bench (agents for edge devices, tested on assistant tasks) scores six parts that never share a
case or a criterion (docs/SCOPE.md). This tier supplies two of them:

* **Summarizing** (part 4): the open summary of email, thread and document sources. Score per task:
  0.6 x coverage + 0.4 x faithfulness, where coverage weights the planted key points by importance (core 2,
  secondary 1) and faithfulness = max(0, 1 - 2 x invented-detail rate).
* **Reading accurately, documents and files** (one third of part 3): point questions and exact numeric
  questions with one right answer. Half from documents (email, thread, document sources), half from files
  (spreadsheets and calendars, including the numeric cases). Score per task: the task's `pass`.

No source case is in both: in each (source type, length tier) cell of email, thread and document sources,
the first 5/9 (rounded) in a fixed hash order are summarizing sources, and only the rest give reading
questions. Extraction (JSON) and schema tasks are left out: they test an output format, not reading.
Every selected task runs once per trial, primary rendering, unfenced. The same case files give the same
selection.

    python -m edat.quality run ... --set compact [--trials 1]
"""
from __future__ import annotations

import hashlib
from typing import Iterable

SUMMARY_TYPES = ("email", "thread", "document")
FILE_TYPES = ("sheet", "calendar")
SUMMARY_SHARE = (5, 9)                 # 5 of every 9 sources per cell: 5 of 9 held-out, 2 of 3 development
READING_DOCUMENTS = 45
READING_FILES = 45
COVERAGE_WEIGHTS = {"core": 2.0, "secondary": 1.0}
PARTS = ("summarizing", "reading_documents", "reading_files")


def _h(*parts: str) -> str:
    return hashlib.sha256("|".join(("edge-assistant-bench", "compact-quality") + parts).encode()).hexdigest()


def _tasks(case: dict) -> list[dict]:
    from edat.quality.generate import iter_tasks
    return list(iter_tasks(case))


def _allocate(sizes: dict, total: int) -> dict:
    from edat.cases.agentic_run import _allocate as alloc
    return alloc(sizes, total)


def _take(items: list[tuple[str, dict]], total: int) -> list[dict]:
    """`total` items spread over strata (the str) in proportion to their size, fixed hash order inside."""
    strata: dict[str, list[dict]] = {}
    for key, t in items:
        strata.setdefault(key, []).append(t)
    quota = _allocate({k: len(v) for k, v in strata.items()}, total)
    out = []
    for k in sorted(strata):
        out.extend(sorted(strata[k], key=lambda t: _h("task", t["task_id"]))[:quota[k]])
    return out


def summarizing_sources(fams: dict[str, list[dict]]) -> list[dict]:
    cells: dict[tuple, list[dict]] = {}
    for c in fams.get("source", []):
        if c.get("source_type") in SUMMARY_TYPES:
            cells.setdefault((c["source_type"], c["tier"]), []).append(c)
    a, b = SUMMARY_SHARE
    out = []
    for key in sorted(cells):
        cs = sorted(cells[key], key=lambda c: _h("source", c["case_id"]))
        out.extend(cs[:int(len(cs) * a / b + 0.5)])
    return out


def select(fams: dict[str, list[dict]]) -> dict[str, list[str]]:
    """Task ids per part: {summarizing, reading_documents, reading_files}, each sorted."""
    summ = summarizing_sources(fams)
    summ_ids = {c["case_id"] for c in summ}
    summarizing = [t["task_id"] for c in summ for t in _tasks(c) if t["kind"] == "open_summary"]
    docs, files = [], []
    for c in fams.get("source", []):
        st = c.get("source_type")
        for t in _tasks(c):
            if st in SUMMARY_TYPES and c["case_id"] not in summ_ids and t["kind"] == "point":
                docs.append((f"{st}/{c['tier']}", t))
            elif st in FILE_TYPES and t["kind"] in ("point", "numeric"):
                files.append((f"source/{st}/{t['kind']}", t))
    for c in fams.get("numeric", []):
        for t in _tasks(c):
            files.append((f"numeric/{c.get('source_type') or '-'}", t))
    return {"summarizing": sorted(summarizing),
            "reading_documents": sorted(t["task_id"] for t in _take(docs, READING_DOCUMENTS)),
            "reading_files": sorted(t["task_id"] for t in _take(files, READING_FILES))}


def task_ids(fams: dict[str, list[dict]]) -> set[str]:
    return {t for ids in select(fams).values() for t in ids}


def counts(fams: dict[str, list[dict]]) -> dict[str, int]:
    return {k: len(v) for k, v in select(fams).items()}


# ------------------------------------------------------------------ part scores from records

def summary_score(m: dict) -> float | None:
    """0.6 x importance-weighted coverage + 0.4 x faithfulness for one summary record's metrics."""
    num = den = 0.0
    for sal, w in COVERAGE_WEIGHTS.items():
        facts = m.get(f"{sal}_facts") or 0
        num += w * (m.get(f"{sal}_hits") or 0)
        den += w * facts
    if not den:
        return None
    rate = m.get("fabricated_detail_rate") or 0.0
    return 0.6 * (num / den) + 0.4 * max(0.0, 1.0 - 2.0 * rate)


def _task_of(rec: dict) -> str:
    return rec["case_id"].split("@", 1)[0]


def part_scores(records: Iterable[dict], selection: dict[str, list[str]]) -> dict:
    """Mean over cases and trials of each part's per-task score, from `edat.quality` records.
    Records of other tasks are ignored. A part with no scored record is None. Excluded and errored
    records are counted, never scored."""
    owner = {t: p for p, ids in selection.items() for t in ids}
    vals: dict[str, list[float]] = {p: [] for p in PARTS}
    skipped = 0
    trivia = [0, 0]
    for r in records:
        part = owner.get(_task_of(r))
        if part is None:
            continue
        if r.get("status") != "ok":
            skipped += 1
            continue
        m = r.get("metrics") or {}
        if part == "summarizing":
            s = summary_score(m)
            trivia[0] += m.get("trap_failures") or 0
            trivia[1] += m.get("trap_count") or 0
        else:
            s = None if m.get("pass") is None else float(bool(m["pass"]))
        if s is not None:
            vals[part].append(s)
    out = {p: (round(sum(v) / len(v), 4) if v else None) for p, v in vals.items()}
    out["n"] = {p: len(v) for p, v in vals.items()}
    out["not_scored_records"] = skipped
    out["summary_trap_failure_rate"] = round(trivia[0] / trivia[1], 4) if trivia[1] else None
    return out
