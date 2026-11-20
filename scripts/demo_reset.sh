#!/usr/bin/env bash
# Rebuild the deterministic demo scenario of docs/DEMO.md (safe to run any time).
# --rehearse: first run all 7 demo steps automatically and check them, then reset again.
source "$(dirname "$0")/_common.sh"
cd "$ROOT/backend"
if [ "${1:-}" = "--rehearse" ]; then "$PY" -m app.seed.demo_rehearsal; fi
"$PY" -m app.seed.scenario_demo
