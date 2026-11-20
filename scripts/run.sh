#!/usr/bin/env bash
# Start the API on :8000 and the web app on :5173. Ctrl+C stops both.
source "$(dirname "$0")/_common.sh"
cd "$ROOT"
docker compose up -d
wait_healthy
(cd backend && "$PY" -m uvicorn app.main:app --port 8000) &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
cd frontend && npm run dev
