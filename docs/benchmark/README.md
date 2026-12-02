# Edge Assistant Bench design specs

Edge Assistant Bench: agents for edge devices, tested on assistant tasks. The compact core is
described in [../SCOPE.md](../SCOPE.md), which overrides these specs where they disagree on scope,
sizes or scoring. The specs below remain the reference for how each tier works.

"Core" means the compact core uses part of the spec. "Extended" means the tier is outside the core:
its code and spec remain and it runs with its own commands.

| Spec | Subject | Core or extended | Used by the core for |
| --- | --- | --- | --- |
| [01-benchmark-sites](01-benchmark-sites.md) | What other benchmark sites do | Background | |
| [02-agentic-spec](02-agentic-spec.md) | Agentic and tool calling | Core, in part | Choosing the action (select, abstain, restraint) and multi-step tool use (sequential), assistant lane, reference loop. The other families, the neutral lane, the noisy variants, long sessions and the Harbor-loop column are extended. |
| [03-output-quality-spec](03-output-quality-spec.md) | Output quality and text understanding | Core, in part | Summarizing; reading documents and files. Writing, the judge, extraction, schema and robustness renderings are extended. |
| [04-perf-energy-memory-spec](04-perf-energy-memory-spec.md) | Speed, energy and memory | Core, in part | Speed and memory at 2K, 8K, 16K and 32K tokens, load time, the 16 GB fit (unscored). Energy, sustained runs and the simulated day are extended. |
| [05-vision-audio-spec](05-vision-audio-spec.md) | Vision and audio | Core, in part | Reading images (V1 synthetic families). Audio and the other vision suites are extended. |
| [06-ui-design](06-ui-design.md) | Website design | Background | |
| [07-harness-review](07-harness-review.md) | Toolbench fairness review | Background | |
| [08-product-eval-design](08-product-eval-design.md) | In-assistant evaluation | Core | Triage (Brief) and planning (Day); Ask reported beside the score in the confirm pass. Long sessions and the simulated day are extended. |
| [09-profile-schema](09-profile-schema.md) | The three synthetic profiles | Core | The profiles the in-assistant runs use |
| [10-iphone-runner-design](10-iphone-runner-design.md) | iPhone runner | Extended | |
| [11-screen-control-spec](11-screen-control-spec.md) | On-screen app control | Extended | |
| [12-sidekick-coding-spec](12-sidekick-coding-spec.md) | Light coding and terminal tasks | Extended | |
| [13-case-audit](13-case-audit.md) | Case audit | Background | |
| [14-standing-preferences](14-standing-preferences.md) | Standing preferences | Extended | |
| [15-web-retrieval-spec](15-web-retrieval-spec.md) | Web retrieval | Extended | |
| [agent-loop](agent-loop.md) | The minimal reference loop | Core | The loop parts 1 and 2 run through |
| [model-adapter](model-adapter.md) | Model adapters | Core | Every tier's model calls |
| [results-record](results-record.md) | The results record | Core | Every tier's records |
