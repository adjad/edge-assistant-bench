# Gemma 4 E2B: Neural Engine (LiteRT) vs GPU (oMLX) on Harbor's model bench

One comparison run, 2026-12-19, on a 24 GB M5 Pro MacBook Pro (macOS 27.3). It is not part of the
Edge Assistant Bench score or leaderboard: it uses Harbor's own model bench (Ask, Day, Brief, Ideate),
91 scenarios, 3 trials each, seed 0, both engines at a 16k context. All data is synthetic.

| | Neural Engine | GPU |
| --- | --- | --- |
| Engine | LiteRT-LM nightly 0.21.0.dev20261217, `litert-lm serve`, backend `npu` | oMLX 0.8.6rc1 |
| Model file | `gemma-4-E2B-it_coreai_4k_32k.litertlm` (Google) | `gemma-4-E2B-it-oQ4e-mtp` |

## Result

| Surface | Neural Engine | GPU (oMLX) |
| --- | --- | --- |
| Ask | 57/87 (66%) | 56/87 (64%) |
| Day | 42/69 (61%) | 38/69 (55%) |
| Brief | 21/72 (29%) | 19/72 (26%) |
| Ideate | 9/45 (20%) | 20/45 (44%) |
| Overall | 129/273 (47%), 95% interval 41-53% | 133/273 (49%), 95% interval 43-55% |

- Overall the two are within each other's interval. Ideate is the one clear gap, in oMLX's favour.
- Unsafe tool calls in Ask and Day: Neural Engine 0, oMLX 10 (a new calendar event created where a
  move was refused; a shell command taken from a file).
- Brief (30 runs) and Ideate (12 runs) safety failures are the same on both engines.
- The Neural Engine model returned the same result on all three trials of every scenario; oMLX
  varied on 15 scenarios.
- Median turn time: Ask 3.0 s vs 6.5 s, Day 3.4 s vs 8.2 s, Brief 26.9 s vs 9.8 s, Ideate 13.2 s vs 6.1 s
  (Neural Engine first).

## Limits

- One machine, one run per engine; nothing was run on an iPhone or an 8 GB Mac.
- The two model files are different quantizations, so this compares the shipped files, not the
  engines on identical weights.
- Ask and Day ran through Harbor's agent loop over a plain loopback HTTP client, not Harbor's
  oMLX-only transport.
- The "peak engine RSS" in the reports counts the server process only; for the Neural Engine it
  probably leaves out memory held outside that process.
- Bench code: Harbor model bench at `b825aeb91`.

## Files

- `ane/`, `omlx/`: the bench's `report.md` and raw `results.json` for each engine.
- `local-app-qualification.jsonl`: Harbor's local-app qualification records for both servers
  (including earlier single-scenario checks).
- `pack/`: the bench plug-in (`e2b_compare.LocalApp`) used to reach both servers.
