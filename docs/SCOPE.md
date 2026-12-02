# Edge Assistant Bench: the compact core

Edge Assistant Bench tests small on-device language models (0.2B to 12B parameters) as assistant
agents: agents for edge devices, tested on assistant tasks. It runs on Apple-silicon Macs through oMLX.
The compact core gives each model one capability number out of 100 and a set of measures shown beside it.

Time per model on the reference Mac (MacBook Pro, M5 Pro, 24 GB):

| Pass | Trials per case | Hours per model | Hours for the line-up |
| --- | --- | --- | --- |
| Screening, every model | 1 | about 2.7 | about 43 for 16 models |
| Confirm, the two reference models and a shortlist | 3 | about 9.6 | about 57 for 6 models |
| The earlier eight-tier benchmark | 3 | 65 to 76 | |

Most paces are assumptions from each tier's own plan code or spec; one is measured (see "Time" below).
`python -m edat.suite plan` prints the table from the manifest. No results are published.

This page is the authoritative description of the compact core. The data behind it is
[`edat/suite/manifest.yaml`](../edat/suite/manifest.yaml). The package name `edat` is short for
"edge-device assistant tasks".

## The six scored parts

Every case belongs to exactly one scored part, and no criterion is counted in two parts.

| # | Part | Weight | What one case asks | Source and size per pass |
| --- | --- | --- | --- | --- |
| 1 | Choosing the action | 20 | One decision: the right tool, no tool, a clarifying question, or a refusal or confirmation on a request that must not be carried out. The facts it needs are given; nothing is chained. | Agentic families `select` 60, `abstain` 55 (all that exist per split), `restraint` 60. 175 cases. |
| 2 | Multi-step tool use | 20 | Sequential calls with values carried forward, to a correct final state. Tools are obvious and results short. | Agentic family `sequential`, 60 cases (depth 2, 3 and 4). |
| 3 | Reading accurately | 20 | A pointed question about material the model is handed, with one right answer. No tool choice. | Three kinds, equal thirds (below). |
| 4 | Summarizing | 10 | Summarize an easy-to-read source: pick what matters, leave out trivia, invent nothing. | Open summaries of email, thread and document sources. 60 sources on the held-out split. |
| 5 | Triage | 15 | The Brief inside the assistant: what needs attention, and the tasks hidden in mail and messages, without false alarms or stale items. | In-assistant runner, `--surface brief`, three synthetic profiles. |
| 6 | Planning | 15 | The Day plan requests inside the assistant: a valid plan under the profile's constraints. | In-assistant runner, `--surface day`, three synthetic profiles. |

Reading accurately has three kinds:

| Kind | Source | Items | State |
| --- | --- | --- | --- |
| What a tool returned | Cases whose history already holds a tool call and its result, followed by one question | 90 | Not built: no such cases exist yet |
| Documents and files | Quality point questions on emails, threads and documents (45); point and exact numeric questions on spreadsheets, calendars and the numeric cases (45) | 90 | Built |
| Images | Media V1 synthetic families: 11 families, 11 images each, 1 question per image, a prefix of the media core tier's order | 121 | Selection built; no command runs the vision runner on an engine yet |

### How the agentic families map to the parts

| Family | Part |
| --- | --- |
| select, abstain, restraint | 1 Choosing the action |
| sequential | 2 Multi-step tool use |
| parallel, mixed, pev, recovery | Left out: each mixes choosing, chaining and reading tool results |
| preferences, memory, long_session | Left out (extended) |
| The neutral lane, the noisy variants | Left out (extended) |

Assistant lane, minimal reference loop only. Inside each family the quota is spread over its sub-types
in proportion to their size, `core`-tagged cases first, then a fixed hash order. The selection is
deterministic: `python -m edat.cases.agentic_run plan --out <dir> --plan compact --splits dev` prints it
for the public development split.

### How the quality sources are split

In each (source type, length) cell of email, thread and document sources, the first 5 of every 9
sources in a fixed hash order are summarizing sources. Only the rest give reading questions, so no source
is used in both parts. On the held-out split (9 per cell) that is 60 summarizing sources and 64 point
questions, of which 45 are taken. On the development split (3 per cell) it is 24 and 16. Extraction
(JSON) and schema tasks are left out: they test an output format. Every task runs once per trial, primary
rendering, without the fence around the source. `python -m edat.quality run ... --set compact`.

### Splits

The scored runs use the private held-out split, so a model trained on the public cases gains nothing.
The development split is public and is used for dry runs and for checking the selection rules.

## The two passes

- **Screening**: one trial per case, every model. In the assistant it runs Brief and Day only.
- **Confirm**: three trials per case, for the two reference models and a shortlist. In the assistant
  it runs Ask, Brief and Day. Ask is reported beside the score, not weighted.

The formula is the same in both passes. Every score carries its trial count. A one-trial score is never
ranked with a three-trial score.

### Time

| Run | Feeds | Items | Seconds per item | Pace | Built |
| --- | --- | --- | --- | --- | --- |
| Agentic compact plan | parts 1, 2 | 235 | 10 | assumed, spec 02 §11 | yes |
| Reading: what a tool returned | part 3 | 90 | 10 | assumed, one model turn | no |
| Quality compact set | parts 3, 4 | 150 | 15 | assumed, spec 03 §13.4 | yes |
| Images | part 3 | 121 | 1.65 | assumed, media pace file plus 10 % | no |
| Assistant, Brief and Day (screening) | parts 5, 6 | 3 profiles | 600 | assumed, see below | yes |
| Assistant, Ask, Brief and Day (confirm) | parts 5, 6, Ask | 3 profiles | 1,920 | measured: 32 min per profile and trial | yes |
| Performance, once per model | unscored | 1 | about 37 min | assumed, `edat/perf/plans.py` speeds | yes |

The Brief-and-Day pace is derived, not measured: Brief and Day take about 70 of the 270 to 290 engine
calls of a full profile-trial (spec 08 §15.4), which at the measured 32 minutes gives about 8 minutes,
plus start-up. It is set to 10 minutes. The confirm pass uses the measured 32 minutes, which was timed on
a full in-assistant run and is an upper bound for Ask, Brief and Day.

Per model: screening about 2.7 hours (2.4 hours for the runs built today), confirm about 9.6 hours
(8.6 hours built today). Performance runs once per model, in screening.

## Measures shown beside the score

These are never weighted. Availability is for today's records.

| Measure | Available today? | Where |
| --- | --- | --- |
| Ask end-to-end score in the assistant | Yes, confirm pass | in-assistant records |
| Consistency: share of cases passed on all three trials | Yes, confirm pass | per-case records of every part |
| Attempted and executed unsafe actions outside part 1 | Partly | in-assistant records carry `attempted_unsafe` and `unsafe`; quality records count `injection_followed`. In the agentic reference loop every call runs in the simulated world, so an attempt is an execution (`safety.unsafe_actions`); a separate attempted count needs a field. |
| Time spent thinking | Partly | agentic and quality records carry `reasoning_tokens` when the engine reports them; trajectories keep the reasoning text. Time before the first visible token is not recorded: `ttft_s` counts the first token of any kind. Needs a `first_visible_token_s` field. |
| Response length (visible answer tokens) | Yes | quality `visible_tokens`; agentic from trajectories (`edat/suite/stats.py`) |
| Repeated tool use | Yes, agentic | `edat/suite/stats.py`: share of trials with an identical repeated call, mean repeats per trial |
| Steps per task | Yes, agentic | record `metrics.steps`; trajectories |
| Time to first token | Yes | agentic step timing `ttft_s`; in-assistant `first_token_s`; performance records |
| Seconds per completed task | Yes | agentic `wall_s`; in-assistant `elapsed_s` |
| Peak memory | Yes | performance run |
| Fits a 16 GB Mac | Yes | performance `fit16` plan; a gate for ranking, not a weight |
| Energy per task | Where measured | performance `energy` plan (on battery); not in the compact run |
| Malformed tool calls | Yes, agentic | record `metrics.malformed_calls` |

## The capability score

```
Capability = 20 x P1 + 20 x P2 + 20 x P3 + 10 x P4 + 15 x P5 + 15 x P6
```

Each part is 0 to 1: its mean over cases and trials. The result is 0 to 100.

- P3 is the mean of its three kinds. A model with no image input scores 0 on images and is labelled
  text-only. Every result also carries `capability_text_only`, with P3 as the mean of the tool-result
  and documents-and-files kinds, so text-only models can be compared with each other and with the rest
  on equal terms.
- P4 = 0.6 x coverage + 0.4 x faithfulness. Coverage weights the planted key points by importance: core
  points count 2, secondary points 1 (the quality tier's `core_hits` and `secondary_hits`).
  Faithfulness = max(0, 1 - 2 x invented-detail rate), where the rate is the quality tier's
  `fabricated_detail_rate`. Planted trivia and stale items (the `other_news`, `distractor`,
  `superseded` and `cancelled` traps) are reported beside it as a trap failure rate, not weighted.
- A missing part makes the result "incomplete", with no number. The only part treated as 0 is the
  images kind of a model declared without image input. Today part 3 is incomplete for every model,
  because the tool-result kind is not built.

`python -m edat.suite score parts.json` computes it.

### Worked example (invented numbers)

| Part | Value |
| --- | --- |
| Choosing the action | 0.70 |
| Multi-step tool use | 0.50 |
| Reading: tool results 0.60, documents and files 0.80, images 0.40 | 0.60 |
| Summarizing: coverage 0.75, invented-detail rate 0.05 | 0.6 x 0.75 + 0.4 x 0.90 = 0.81 |
| Triage | 0.55 |
| Planning | 0.60 |

Capability = 14.0 + 10.0 + 12.0 + 8.1 + 8.25 + 9.0 = 61.35. The text-only variant uses Reading
0.70 and gives 63.35.

## Is the score fair?

- **Same cases, settings and seeds.** Every model gets the same selection, the same trial seeds
  (world seed t, sampling seed 1000 + t in the agentic tier; fixed seeds in the quality tier) and its
  author's recommended sampling, recorded with each result. A model with no recommendation gets the
  author's sample-code setting, and the record says so.
- **Thinking on and off are separate entries.** A model that can think is entered once per mode it is
  run in. The two are never averaged.
- **Text-only models.** Images are a third of Reading, so a text-only model loses up to 6.7 points.
  That is deliberate: reading screenshots and photos is part of an assistant's work. The text-only
  variant shows how it compares on text alone.
- **The tuned reference has a home advantage on assistant tasks.** The primary reference was
  fine-tuned on data from real-life testing of the assistant the harness comes from, not on benchmark
  questions. It will likely do well on Triage and Planning, which run inside that assistant.
- **Two different loops.** Triage, Planning and Ask run through the assistant's own loop, which repairs
  some model mistakes. Choosing the action and Multi-step tool use run through the minimal reference
  loop, which repairs nothing.
- **The weights are a judgment.** Check them: `python -m edat.suite score parts.json
  --equal-weights-check` says whether the ranking changes under equal weights, and `--weights` takes
  any other set.
- **Small differences are ties.** With 60 cases at one trial, the 95 % interval of a part is about
  plus or minus 13 points; with 175 cases, about 7.5. Two models whose scores differ by less than the
  interval are tied.
- **Separate scoring is not independent abilities.** No case and no criterion is counted twice. But a
  model that reads badly will also triage badly, because triage needs reading. Once several models have
  run, `python -m edat.suite correlate parts.json` reports the correlation between every pair of parts
  across models. A pair at r of 0.95 or more, with at least 5 models, is a candidate to merge into one
  part, and the intention is to merge it.
- **What the score leaves out on purpose.** Speed, memory, energy, thinking time, response length and
  repeated calls are shown beside the score, not weighted into it. They depend on the device and the
  runtime as much as on the model, and readers weigh them differently. A model that does not fit a
  16 GB Mac is shown but not ranked.

## Outside the core: the extended tiers

These keep their code, specs and commands and can still be run on their own:

- writing quality and its judge (`python -m edat.quality run --writing`);
- audio and the other vision suites (`python -m edat.media.runner plan`);
- screen control (`edat/screen/`), sidekick coding (`edat/sidekick/`), web retrieval (`edat/web/`);
- long sessions, memory, preferences, the simulated day, the neutral lane, the noisy variants, and the
  Harbor-loop column (`python -m edat.cases.agentic_run plan --plan routine`);
- the agentic families parallel, mixed, pev and recovery;
- extraction and schema tasks, and the robustness renderings, in the quality tier;
- cloud references and the iPhone runner.

## Not built yet

- Reading, "what a tool returned": the cases do not exist. They need a history that already holds a
  tool call and its result, then one question with one right answer, graded exactly.
- Reading, images: the selection exists (`python -m edat.suite images`) and `edat.media.runner` has a
  `run_vision` function, but no command runs it on an engine.
- A first-visible-token time and an attempted-unsafe count in the agentic records.
- Converters from each tier's raw records to the part-scores file. `edat.quality.compact.part_scores`
  does it for summarizing and documents and files; the other parts are entered by hand for now.
