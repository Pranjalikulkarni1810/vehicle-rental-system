#!/usr/bin/env bash
# One-command check of the whole project. Prints a PASS/FAIL table; exit code 1 on any failure.
#
# It uses SEPARATE databases (vehicle_rental_verify, vehicle_rental_logs_verify) and a separate
# models folder, so your full demo data set is not touched.
#   scripts/verify_all.sh            # everything except the browser test
#   scripts/verify_all.sh --e2e      # also run the Playwright test (needs: npx playwright install chromium)
set -uo pipefail
source "$(dirname "$0")/_common.sh"
set +e
cd "$ROOT"
FRONTEND="${VR_FRONTEND_DIR:-$ROOT/frontend}"
export MYSQL_DATABASE=vehicle_rental_verify MONGO_DATABASE=vehicle_rental_logs_verify
export MODELS_DIR=../models/verify SCHEDULER_ENABLED=false
API_PORT=8001
RESULTS=()
FAILED=0

step() {  # step "name" command...
  local name="$1"; shift
  local log="$ROOT/.verify_${name//[^A-Za-z0-9]/_}.log"   # safe file name on every OS
  printf '%-34s ... ' "$name"
  local t0=$SECONDS
  if "$@" >"$log" 2>&1; then
    echo "PASS ($((SECONDS - t0))s)"; RESULTS+=("PASS  $name"); rm -f "$log"
  else
    echo "FAIL ($((SECONDS - t0))s) - see $log"; RESULTS+=("FAIL  $name"); FAILED=1
  fi
}

smoke() {
  (cd backend && "$PY" -m uvicorn app.main:app --port $API_PORT >"$ROOT/.verify_api.log" 2>&1) &
  local pid=$! ok=0
  for _ in $(seq 1 40); do curl -sf "http://127.0.0.1:$API_PORT/api/health" >/dev/null && break; sleep 1; done
  if curl -sf "http://127.0.0.1:$API_PORT/api/health" | grep -q '"mysql":true'; then ok=1; fi
  local start end
  start=$("$PY" -c "from datetime import datetime,timedelta,timezone as t; print((datetime.now(t.utc)+timedelta(days=2)).strftime('%Y-%m-%dT05:00:00Z'))")
  end=$("$PY" -c "from datetime import datetime,timedelta,timezone as t; print((datetime.now(t.utc)+timedelta(days=3)).strftime('%Y-%m-%dT05:00:00Z'))")
  # try the branches in turn until one has a free car on that date (busy branches may have none)
  local ids b
  ids=$(curl -sf "http://127.0.0.1:$API_PORT/api/branches" | "$PY" -c "import json,sys; print(' '.join(str(x['id']) for x in json.load(sys.stdin)))")
  for b in $ids; do
    if [ $ok -eq 1 ] && curl -sf -X POST "http://127.0.0.1:$API_PORT/api/search" -H 'Content-Type: application/json' \
      -d "{\"vehicle_class\":\"FourWheeler\",\"pickup_branch_id\":$b,\"drop_branch_id\":$b,\"start\":\"$start\",\"end\":\"$end\",\"est_km\":120}" \
      | grep -q '"quote_ref"'; then ok=2; break; fi
  done
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  [ $ok -eq 2 ]
}

e2e() {
  (cd backend && "$PY" -m uvicorn app.main:app --port 8000 >"$ROOT/.verify_api8000.log" 2>&1) &
  local pid=$! rc
  sleep 5
  (cd "$FRONTEND" && npx playwright test --reporter=line); rc=$?
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  return $rc
}

step "docker containers up"            docker compose up -d
step "databases healthy"               wait_healthy
step "create schema (verify DB)"       bash -c "cd backend && '$PY' -m app.db.init --drop"
step "import team dataset (subset)"    bash -c "cd backend && '$PY' -m app.seed.import_dataset --small"
step "train ML models"                 bash -c "cd backend && '$PY' -m app.ml.train --all"
step "nightly job (7 steps)"           bash -c "cd backend && '$PY' -m app.jobs.nightly"
step "seed report sanity checks"       bash -c "cd backend && '$PY' -m app.seed.report"
step "demo scenario rehearsal"         bash -c "cd backend && '$PY' -m app.seed.demo_rehearsal"
step "backend tests (pytest)"          bash -c "cd backend && '$PY' -m pytest -q"
step "frontend unit tests (vitest)"    bash -c "cd '$FRONTEND' && npm run test"
step "frontend build (tsc + vite)"     bash -c "cd '$FRONTEND' && npm run build"
step "API smoke: health + search"      smoke
if [ "${1:-}" = "--e2e" ]; then
  step "browser E2E (playwright)"      e2e
fi

echo
echo "================ RESULT ================"
for r in "${RESULTS[@]}"; do echo "  $r"; done
if [ $FAILED -eq 0 ]; then echo "ALL PASS"; else echo "SOME STEPS FAILED"; fi
exit $FAILED
