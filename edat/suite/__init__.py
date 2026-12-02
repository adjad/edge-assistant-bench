"""Edge Assistant Bench: agents for edge devices, tested on assistant tasks.

The compact core (docs/SCOPE.md): six scored parts that never share a case or a criterion, one
capability number out of 100, and unscored measures reported beside it. `manifest.yaml` holds the core
as data; this package reads it.

    python -m edat.suite plan [--pass screening|confirm] [--models N]
    python -m edat.suite commands --model ID [--pass screening|confirm]
    python -m edat.suite score PARTS.json [...] [--weights part=w,...] [--equal-weights-check]
    python -m edat.suite correlate PARTS.json [...]
    python -m edat.suite images [run ...]            # Reading, images
    python -m edat.suite toolread plan|show|init-heldout-seed|run ...   # Reading, what a tool returned
    python -m edat.suite collect RUN_DIR --out PARTS.json [--model ID] [--pass P]

The package name `edat` is short for "edge-device assistant tasks".
"""
