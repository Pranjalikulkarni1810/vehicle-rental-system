#!/usr/bin/env bash
# Generate the synthetic dataset (same data every time for the same seed),
# train the models, run the nightly job, build the demo scenario, print the report.
# Usage: scripts/seed.sh [--small]
source "$(dirname "$0")/_common.sh"
cd "$ROOT/backend"
SIZE_ARGS=""
if [ "${1:-}" = "--small" ]; then SIZE_ARGS="--small"; fi
"$PY" -m app.db.init
"$PY" -m app.seed.generate --seed 42 $SIZE_ARGS
"$PY" -m app.ml.train --all
"$PY" -m app.jobs.nightly
"$PY" -m app.seed.scenario_demo
"$PY" -m app.seed.report
