#!/usr/bin/env bash
# One-time setup: .env, Python venv, packages, npm packages, containers, DB objects.
source "$(dirname "$0")/_common.sh"
cd "$ROOT"
[ -f .env ] || cp .env.example .env
if [ ! -d backend/.venv ]; then
  if command -v python3.12 >/dev/null; then python3.12 -m venv backend/.venv; else python3 -m venv backend/.venv; fi
fi
source "$(dirname "$0")/_common.sh"
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -r backend/requirements.txt
(cd frontend && npm install --no-fund --no-audit)
docker compose up -d
wait_healthy
(cd backend && "$PY" -m app.db.init)
echo "Setup complete. Next: scripts/seed.sh  then  scripts/run.sh"
