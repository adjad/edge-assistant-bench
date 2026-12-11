# Leaderboard: on-device models under 9B (screening, 1 trial)

Models under 9 billion parameters that fit a 16 GB Mac, ranked by the Edge Assistant Bench
capability score (0 to 100, six parts). [How it is scored](docs/SCOPE.md).

Updated 2026-12-09. Measured on a MacBook Pro (M5 Pro, 24 GB) through oMLX. Written by `scripts/leaderboard.py`; do not edit by hand.

No model has all six parts scored yet.

## Not scored yet

Gemma 4 E4B, assistant-tuned (r5) (4-bit), Gemma 4 E4B (4-bit), LFM3 1.7B (6-bit), LFM3 Omni 2B (8-bit), Qwen3.5 4B (4-bit), Spark X2.6 4B (6-bit), Nanbeige 4.3 3B (6-bit), Gemma 4 E2B (4-bit), Ling 3.0 tiny (4-bit), Gemma 4 E2B (6-bit), Nemotron 3.5 Bolt E4B (4-bit), Gemma 4 E4B, Neon fine-tune (4-bit).

## Reading the table

- **One trial per case** (the screening pass). Scores a few points apart are ties: a part with 60
  cases has a 95 % interval of about plus or minus 13 points.
- **Score** counts images as part of Reading, so a text-only model scores 0 there. **Text only**
  leaves images out for every model.
- The six part columns are 0 to 100.
- **First token** and **Per task** are means over the tool-use cases. Models that think before
  answering take longer per task.
- **Peak memory** is the engine process's largest footprint seen during the run. A model is ranked
  if that is at most 10 GB. This is an estimate made on a 24 GB Mac, not the
  dedicated 16 GB fit test.
- **Reused** results come from an earlier run with identical weights and cases, re-scored with the
  current scorer.
- The assistant-tuned baseline was trained on data from the assistant that Triage and Planning run
  inside, so it has a home advantage on those two parts.
