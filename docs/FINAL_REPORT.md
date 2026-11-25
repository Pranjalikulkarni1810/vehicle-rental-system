# Final report

Built and verified on 20 Nov 2026 (Windows 11, Docker Desktop, Python 3.12.6, Node 24.11); switched to the
team dataset and re-verified on 25 Nov 2026. Everything marked "verified" below was actually run; the
commands and outputs are quoted.

## 0. Update: the team dataset (25 Nov 2026)

The project now runs on the team dataset (`data/dataset/`: 20 branches, 5,000 customers, 400 vehicles,
200 drivers, 50,000 bookings, 35,000 trips, 2,000 maintenance rows, 25,000 ratings) instead of our own
generator. Changes, all listed in DECISIONS.md ("Switch to the team dataset"):

- the dataset's normalization (Type → Seating_Cap) is applied: new table `Vehicle_Type`; nullable columns for
  facts the dataset does not record; branch address keeps only the street;
- `backend/app/seed/import_dataset.py` loads the CSVs (≈20 s) and fills each missing column in one documented
  way (README §5); 4,067 overlapping future bookings are imported as Cancelled; historical driver overlaps are
  kept and reported as warnings;
- relocation works across 20 cities (penalty ₹5,000, the lending rule with automatic return plans);
- ML trains on the dataset; with no signal in random data the models only match the baselines, and the
  conversion model is skipped (no quote history). This is reported, not hidden;
- the demo uses Mumbai (stock-out), Pune (spare cars) and Bengaluru (customer, staff, ratings).

The phase table below describes the original build; section 3 shows the dataset's metrics.

## 1. What was built, per phase

| Phase | Delivered | Verified with |
|---|---|---|
| 0 | Repo skeleton, `docker-compose.yml` (MySQL 8.4 + MongoDB 7, healthchecks, named volumes), `.env.example`, Makefile, `scripts/*.sh` + `*.ps1`, `docs/DECISIONS.md` | `docker compose ps` → both `healthy` |
| 1 | `db/schema.sql` (8 BCNF tables + 8 support tables, all constraints and indexes), `seed_policy.sql`, `views.sql`, idempotent Python init runner, Mongo collections + indexes | `python -m app.db.init` twice → 68 then 59 statements (existing indexes skipped), 16 tables / 5 views / 12 routines / 6 triggers |
| 2 | `routines.sql` (5 functions + 7 procedures), `triggers.sql` (6 triggers), `queries_for_viva.sql` (20 queries), DB tests | `pytest tests/db` → 50 passed (every error code, 20-thread concurrency test, all 20 viva queries) |
| 3 | Day-by-day synthetic generator (seed 42), seed report, pure pricing core used by the generator | generate + report: 18,975 bookings, 11,799 ratings, 98,295 quotes, 5,466 lost-demand events; all 10 sanity checks OK; two runs give identical checksums |
| 4 | Services (geo, availability, pricing, driver assignment, booking, ratings, rating rules, audit), every endpoint of 8.7, unified errors | `pytest tests/unit tests/api` → all passed; OpenAPI test checks all 39 paths |
| 5 | ML data, registry, forecast, conversion, rating models, fallbacks, `python -m app.ml.train --all` | metrics table below; forecast beats its baseline for both classes |
| 6 | Relocation MILP + greedy fallback, plan workflow, nightly job (7 steps) + APScheduler | `pytest tests/ml` → 11 passed; nightly: 7 × OK |
| 7–8 | React app: 8 customer routes, 9 admin routes, typed API client, toasts, loading/empty/error states | `tsc -b`, `vite build`, ESLint clean; 16 Vitest tests; manual browser test of every admin route and of search → book → admin |
| 9 | Deterministic demo scenario + automatic rehearsal, Playwright test, all docs, `verify_all` (sh + ps1) | rehearsal 7/7 PASS (twice); Playwright 1 passed; verify_all 13/13 PASS on bash and PowerShell |

### How to run

```bash
make up && make setup && make seed && make dev
```

Windows: `scripts\setup.ps1`, `scripts\seed.ps1`, `scripts\run.ps1`. Then open http://localhost:5173
(admin: http://localhost:5173/admin/login). Demo accounts are in the README. Everything checked at once:
`scripts/verify_all.sh --e2e` or `scripts\verify_all.ps1 -E2E`.

## 2. Test results (run in this session)

| Suite | Result |
|---|---|
| Backend pytest (db, unit, api, ml) | **121 passed** |
| Frontend Vitest | **16 passed** |
| Playwright E2E (register → search → book → staff start/complete → rate) | **1 passed** |
| Demo rehearsal (`python -m app.seed.demo_rehearsal`) | **7/7 steps PASS** |
| `scripts/verify_all.sh --e2e` and `scripts\verify_all.ps1 -E2E` | **13/13 PASS** each |
| ruff / mypy (backend), ESLint / tsc (frontend) | clean |

`verify_all` output (bash, last run):

```
================ RESULT ================
  PASS  docker containers up
  PASS  databases healthy
  PASS  create schema (verify DB)
  PASS  import team dataset (subset)
  PASS  train ML models
  PASS  nightly job (7 steps)
  PASS  seed report sanity checks
  PASS  demo scenario rehearsal
  PASS  backend tests (pytest)
  PASS  frontend unit tests (vitest)
  PASS  frontend build (tsc + vite)
  PASS  API smoke: health + search
  PASS  browser E2E (playwright)
ALL PASS        (4 min 16 s)
```

## 3. ML metrics (full team dataset, time-based test splits; SYNTHETIC random data)

| Model | Metric | Model | Baseline |
|---|---|---|---|
| Forecast, two-wheelers | MAE / WAPE (last 8 weeks) | 0.524 / 158.5 % | 0.498 / 150.8 % (baseline used) |
| Forecast, four-wheelers | MAE / WAPE | 1.208 / 95.3 % | 1.213 / 95.8 % |
| Conversion | ROC-AUC | skipped: no quote history in the dataset | rule multiplier used |
| Rating: car / driver / value | MAE (newest 20 %) | 0.786 each | 0.781 (global mean) |
| Relocation (demo scenario) | Mumbai four-wheeler results / unmet | 2 → 6 cars; unmet 54 → 43 for ₹31,888 (4 moves Pune → Mumbai) | — |

Why: the dataset's bookings and scores are random, so nothing beats the average by much. docs/ML.md explains
each row.

## 4. Honest limitations

- **The team dataset is synthetic** (randomly generated). The ML models find almost no signal in it and are
  only about as good as simple baselines; the metrics say nothing about real-world performance.
- Columns the app needs but the dataset lacks (coordinates, capacities, odometers, salary, service schedule,
  times of day) are filled by documented rules (README §5).
- The dataset's history contains 25,704 pairs of overlapping driver trips; they are kept as recorded and
  reported as warnings. Every new trip is checked.
- Branch coordinates are approximate city centres.
- All business constants (rates, costs, thresholds, penalties) are our assumptions.
- **Payment is a mock**: the card fields never leave the browser, and a completed trip is simply marked Paid.
- The forecast test is one-day-ahead; the live 7-day forecast is recursive and less accurate for later days.
- The rating models use each vehicle's *current* condition for old ratings (no condition history).
- `v_profit_monthly` charges driver salaries and maintenance to the *current* branch (simplification).
- Only the specification's three demo accounts can log in; dataset customers have unknown random passwords.

## 5. How this was verified, and what was not

- **Windows path length.** This session's project folder has a ~200-character path. Windows cannot load
  native Python or Node libraries (numpy, cryptography, esbuild) from paths over 260 characters, so I ran
  Python from a virtual environment at a short path and the frontend from a short-path mirror
  (`VR_PYTHON` / `VR_FRONTEND_DIR` variables in the scripts). The project's own `backend/.venv` and
  `frontend/node_modules` path (`scripts/setup.*`) was therefore **not exercised end to end** here. On a normal
  short folder (e.g. `C:\code\vehicle-rental`) this does not apply.
- **Not verified:** a fresh clone on a second, clean machine; macOS/Linux (the `.sh` scripts were run in Git
  Bash on Windows); running `make` (not installed here; the targets call the same commands as the scripts);
  the 02:00 scheduler firing on its own (the job was run manually and through the API; the scheduler start and
  next-run time were checked).
- Everything else in sections 2–3 was run in this session.

## 6. Deviations from the specification (details in DECISIONS.md)

1. **`fn_vehicle_branch_at` / `fn_driver_branch_at` use live bookings only.** The spec's exact SQL also read
   completed bookings and so ignored later relocations (a relocated car stayed "at" its old branch).
   Regression test included.
2. **Demo "Saturday" is the next day** (whatever weekday), because the relocation window is 2 days. The quiet
   comparison day is 3 days later.
3. **Demo bad sedan averages 3.25 over its last 8 ratings** instead of 2.7: with 2.7 the rule would already
   have fired before the demo. Two low ratings then give 2.8 < 3.0 on the second rating. (These demo
   ratings are added on top of the dataset and tagged `DEMO-SCENARIO`.)
4. Booking accepts an optional `accepted_price` to confirm after `PRICE_CHANGED`.
5. If MongoDB is down, quotes are signed JWT tokens so booking still works.
6. Extra columns/endpoints: `Vehicle_Type` (class, rates and costs per type), `Entity_Flag.Open_Key` (generated, for the
   one-open-flag rule), `GET /api/admin/trips/{id}/price-preview`, `GET /api/admin/audit`.
7. Extra integrity rules: a one-way booking may not strand the car's next booking; staff branch check and
   physical location check in `sp_start_trip`; early return shortens `End_Date`; relocation lends a car only if its next booking is
   at least 3 days away and plans its return automatically; a retired vehicle can never change status again.
8. `EmailStr` replaced by a simple pattern because it rejects `.test` (the demo account's domain).
9. The pricing formula is split into `pricing_core.py` (pure arithmetic) and `pricing.py` (database inputs), so
   the generator priced history with the real formula; no re-seed was needed after Phase 4.
10. Phases 7 and 8 share one commit (the router imports both halves).

## 7. The 10 things a lecturer is most likely to ask, and where the answer lives

| Question | File |
|---|---|
| Show the normalization to BCNF | `docs/NORMALIZATION.md`, `db/schema.sql` |
| How do you prevent double booking? | `db/routines.sql` (`sp_create_booking`, `FOR UPDATE`), `db/triggers.sql`, `backend/tests/db/test_concurrency.py` |
| Show a trigger and a stored procedure | `db/triggers.sql`, `db/routines.sql` |
| Why MySQL + MongoDB? | `docs/ER.md` (Mongo section), `backend/app/db/mongo.py`, `docs/VIVA_QA.md` Q1 |
| How is the price calculated, and why never below the margin? | `backend/app/services/pricing_core.py`, `backend/tests/unit/test_pricing.py` |
| How does the profit model choose a price? | `backend/app/ml/conversion.py`, `/admin/pricing`, `docs/ML.md` §3 |
| How does relocation optimization work? | `backend/app/ml/relocation.py`, `docs/ML.md` §2 |
| How did you avoid data leakage? | `backend/app/ml/data.py`, `backend/app/ml/forecast.py` (`shift(1)`, time splits) |
| Why are derived values views? | `db/views.sql`, `docs/NORMALIZATION.md` Step 5 |
| How do you know it works? | this report, `docs/ACCEPTANCE.md`, `scripts/verify_all.*`, `docs/DEMO.md` |
