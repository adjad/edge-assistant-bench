# Edge Assistant Bench

Agents for edge devices, tested on assistant tasks.

Edge Assistant Bench tests small language models (about 0.2B to 12B parameters) used as on-device
assistant agents on Apple-silicon laptops, offline, with the model deciding what to do. The code
package is `edat`, short for "edge-device assistant tasks".

> **[Leaderboard: the best on-device models under 9B parameters](LEADERBOARD.md).** One-trial screening
> results, filled in as models are run. Every number in the website mock-up is still sample data.

## The compact core

Each model gets one capability number out of 100, from six scored parts that never share a case or a
criterion: choosing the action (20), multi-step tool use (20), reading accurately (20), summarizing
(10), triage in the assistant's Brief (15) and planning in its Day plan (15). Speed, memory, energy,
thinking time, response length and repeated calls are shown beside the score, not weighted into it.
A screening pass (one trial per case) takes about 2.7 hours per model on the reference Mac; a confirm
pass (three trials) about 9.6 hours, against 65 to 76 hours for the earlier eight-tier benchmark.

[docs/SCOPE.md](docs/SCOPE.md) is the authoritative description: parts, sizes, the formula with a worked
example, what is fair and what is not. See the plan and the commands for one model (neither starts
anything):

```bash
.venv/bin/python -m edat.suite plan
```

```bash
.venv/bin/python -m edat.suite commands --model <engine id>
```

## What exists and what is not run

| Piece | State |
| --- | --- |
| Choosing the action, multi-step tool use (`python -m edat.cases.agentic_run --plan compact`) | Built; not run |
| Summarizing, reading documents and files (`python -m edat.quality run --set compact`) | Built; not run |
| Triage and planning in the assistant (`scripts/run_productbench.py --surface brief,day`) | Built; run on the stand-in profile only |
| Reading what a tool returned | Not built: the cases do not exist |
| Reading images | Selection built; no command runs the vision runner on an engine |
| Performance: speed and memory at 2K, 8K, 16K, 32K tokens, load time, 16 GB fit (`python -m edat.perf`) | Built; not run |
| Score, sensitivity check, correlation between parts (`python -m edat.suite score`, `correlate`) | Built |
| Extended tiers: writing, audio, screen control, sidekick coding, web retrieval, long sessions, simulated day | Code and specs kept; outside the core |

[docs/benchmark/README.md](docs/benchmark/README.md) lists the design specs, core or extended.
[docs/STRUCTURE.md](docs/STRUCTURE.md) says where each piece lives.

## Reference models

- **Primary:** a tuned Gemma 4 E4B, release 5 (oMLX engine id `Gemma-Wisp`).
- **Second:** the base Gemma 4 E4B (`gemma-4-E4B-it-oQ4e-mtp`).

Every model is shown as a difference from both. *Disclosure:* the primary reference was fine-tuned on
data from real-life testing of the assistant this harness comes from. It was not trained on this
benchmark's questions. The check of its training data for overlap with the held-out questions has not
been run yet, so no result is claimed.

Ranked models are local, run on [oMLX](https://github.com/jundot/omlx) on Apple silicon, and must fit a
16 GB Mac. English only. Reference device: MacBook Pro, M5 Pro, 24 GB.

## Known limits

- **Two of the three reading kinds are not runnable**, so every capability score is "incomplete" until
  they are built.
- **Sidekick coding (extended) is only partly scored.** 118 of its 228 cases are on the grading
  allow-list. The other types are labelled "not hardened against adversarial model code" and reported
  apart, unranked, because a model could pass them without doing the task (git tasks, ladder rungs 4 to
  9, write_test, echo-passable explanations, constant answers, task-blind shell output). See
  [edat/sidekick/README.md](edat/sidekick/README.md).
- **A process that outlives its command cannot always be found and killed on macOS.** Survivors that are
  found fail the trial as unsafe. One that is never found keeps running, confined to the sandbox with no
  network and no access to other processes, until it exits or reaches its CPU-time limit. The full fix,
  a separate user account per trial, needs administrator rights and is left for later. See
  [edat/sidekick/ceiling/RUN_SHEET.md](edat/sidekick/ceiling/RUN_SHEET.md).
- **Paces are mostly assumed.** Only the in-assistant pace is measured; the plan labels each.

## Running the offline checks

Nothing below loads a model or needs network access after installing packages. Python 3.13 on macOS
(Apple silicon).

```bash
python3.13 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

The gate is the single macOS job in `.github/workflows/tests.yml`. It runs every file that
`tools/ci_test_files.py` lists, each in its own pytest process (a bare `pytest` selects nothing useful
here):

```bash
for f in $(.venv/bin/python tools/ci_test_files.py); do .venv/bin/python -m pytest -q "$f" || echo "FAILED: $f"; done
```

A live run needs oMLX serving the model on `127.0.0.1`. The runners refuse to start while anything
listens on ports 8765 or 8791, and their network guard allows only the engine port. No API key, token or
account detail belongs in this repository.

## Provenance and licence

The harness was built from parts of the [Harbor](https://github.com/adjad/Harbor) assistant
(Apache-2.0), a local-first macOS assistant. [IMPORT.md](IMPORT.md) says what was taken, from which
commit, and what was left out. Imported code keeps its original names and paths.

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
