#!/usr/bin/env bash
# Shared helpers for the Unix scripts. Sourced, not run directly.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -n "${VR_PYTHON:-}" ]; then
  PY="$VR_PYTHON"                            # override for unusual setups
elif [ -x "$ROOT/backend/.venv/bin/python" ]; then
  PY="$ROOT/backend/.venv/bin/python"
else
  PY="$ROOT/backend/.venv/Scripts/python"   # Git Bash on Windows
fi

wait_healthy() {
  # Wait until both containers report "healthy" (max ~3 minutes).
  for i in $(seq 1 90); do
    m=$(docker inspect -f '{{.State.Health.Status}}' vr_mysql 2>/dev/null || echo none)
    g=$(docker inspect -f '{{.State.Health.Status}}' vr_mongo 2>/dev/null || echo none)
    if [ "$m" = healthy ] && [ "$g" = healthy ]; then echo "Databases healthy."; return 0; fi
    sleep 2
  done
  echo "Databases did not become healthy in time" >&2; return 1
}
