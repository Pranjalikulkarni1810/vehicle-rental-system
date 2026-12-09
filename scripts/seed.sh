#!/usr/bin/env bash
# Load the team dataset (data/dataset/*.csv), train the models, run the nightly job,
# build the demo scenario and print the report. The database is rebuilt from scratch.
# Usage: scripts/seed.sh [--small]
source "$(dirname "$0")/_common.sh"
cd "$ROOT/backend"
SIZE_ARGS=""
if [ "${1:-}" = "--small" ]; then SIZE_ARGS="--small"; fi
"$PY" -m app.db.init --drop
"$PY" -m app.seed.import_dataset $SIZE_ARGS
"$PY" -m app.ml.train --all
"$PY" -m app.ml.recommender
"$PY" -m app.jobs.nightly
"$PY" -m app.seed.scenario_demo
"$PY" -m app.seed.report
