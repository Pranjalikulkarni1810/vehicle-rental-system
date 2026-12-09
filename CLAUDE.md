# CLAUDE.md

## Current scope (read first)

For now only the **core DBMS features** are being demoed. The **ML and recommendation features are out of
scope**: demand forecast, relocation optimizer, ML/dynamic pricing (price factors, conversion model), rating
models, the rating rules they drive (auto-maintenance, price cuts, driver priority) and the nightly job.

- Do not fix, test, improve or refactor them, and leave their code alone. Keep their **fallbacks** working
  (the app must run with an empty `models/` folder). If an ML test fails, report it; do not fix it.
- Core features (in scope): customer registration and login with validation; vehicle search with a price
  quote (rule-based pricing is fine); booking with the overlap check; optional driver assignment; staff
  starting and completing a trip with the final bill; cancelling a booking; rating after a completed trip
  with the comment saved in MongoDB; admin management of vehicles, branches, drivers and maintenance;
  branch-restricted staff access; and the MySQL constraints, triggers, procedures and views behind these.
- Also in scope (added later at the team's request): the customer **"Picked for you"** page
  (`/for-you`, `POST /api/recommendations`, `app/services/recommendations.py`) and its own model
  `app/ml/recommender.py` (item-based collaborative filtering, trained by `python -m app.ml.recommender`,
  popularity fallback). It is separate from the out-of-scope ML code above, which stays untouched.
- The demo (`app/seed/scenario_demo.py`, `app/seed/demo_rehearsal.py`, `docs/DEMO.md`) covers only that
  core flow.

Intelligent Vehicle Rental System ("ROVE"): a DBMS course project. FastAPI + MySQL 8.4 + MongoDB 7 backend,
React/Vite frontend, four ML models. It runs on the team dataset in `data/dataset/` (8 CSV files, synthetic).
The project report is in `docs/report/*.pdf`. Decisions the spec left open are logged in `docs/DECISIONS.md`:
read it before changing behaviour, and add a line when you make a new decision.

## Prerequisites

- Docker with Compose (on this Mac: Colima + Homebrew `docker`/`docker-compose`; run `colima start` first)
- Python 3.12 (venv in `backend/.venv`, created by `make setup`)
- Node 20+

## Setup and run (macOS / Linux)

```bash
make up        # MySQL on :3307, MongoDB on :27018 (containers vr_mysql, vr_mongo)
make setup     # .env from .env.example, venv + pip, npm install, apply db/*.sql
make seed      # DROP + rebuild DB, import dataset, train models, nightly job, demo scenario, report
make dev       # API http://localhost:8000 (docs at /docs), web app http://localhost:5173
```

Other targets: `make db` (re-apply `db/*.sql`, safe to re-run), `make train`, `make nightly`,
`make demo-reset` (rebuild the demo scenario of `docs/DEMO.md`), `make down`, `make ps`.
Windows uses `scripts/*.ps1` instead of make. Keep the `.sh` and `.ps1` scripts in step.

Demo logins: customer `demo@rental.test` / `Demo@1234`; admin `admin` / `Admin@1234`;
staff `staff_<city>` / `Staff@1234` for every branch (e.g. `staff_bengaluru`, `staff_chennai`).

## Tests and checks

```bash
make test            # backend pytest (121 tests) + frontend vitest
make test-backend    # cd backend && .venv/bin/python -m pytest -q
make test-frontend   # cd frontend && npm run test
make e2e             # Playwright; needs the API on :8000 and `npx playwright install chromium` once
make verify          # scripts/verify_all.sh: everything on separate *_verify databases, PASS/FAIL table
```

- DB tests create and drop `vehicle_rental_test` / `vehicle_rental_logs_test`; they never touch demo data.
- Single test: `cd backend && .venv/bin/python -m pytest tests/db/test_x.py::test_name -q`
- Lint/types: `cd backend && .venv/bin/ruff check . && .venv/bin/mypy app` (config in `backend/pyproject.toml`);
  frontend `npm run lint`, `npm run build` (runs `tsc -b`).

## Layout

| Path | Contents |
|---|---|
| `db/` | `schema.sql`, `seed_policy.sql`, `routines.sql`, `views.sql`, `triggers.sql` (applied in that order by `backend/app/db/init.py`, which handles `DELIMITER $$`), `queries_for_viva.sql` |
| `backend/app/main.py` | FastAPI app; `routers/` (auth, search, customers, admin_*, reports), `schemas/api.py` |
| `backend/app/services/` | pricing (`pricing_core.py` is pure; `pricing.py` reads MySQL), availability, booking, driver_assignment, rating rules, policy (business constants from the `Policy` table) |
| `backend/app/ml/` | forecast, conversion, rating models, MILP relocation, `train.py`, `registry.py`; each has a fallback if no model file |
| `backend/app/seed/` | `import_dataset.py` (dataset → DB), `scenario_demo.py`, `demo_rehearsal.py`, `report.py` |
| `backend/app/jobs/nightly.py` | nightly job (rating rules, retrain, forecast, price factors, relocation) |
| `backend/app/db/` | `mysql.py`, `mongo.py` helpers, `init.py` |
| `backend/tests/` | `db/`, `unit/`, `api/`, `ml/` |
| `frontend/src/` | `pages/customer`, `pages/admin`, `components`, `api/client.ts`, `auth`, `lib`; `frontend/e2e/` Playwright |
| `models/` | trained model files (git-ignored) |
| `scripts/` | setup/seed/run/demo_reset/verify_all, `.sh` + `.ps1` |
| `docs/` | DECISIONS, ER, NORMALIZATION, API, ML, DEMO, VIVA_QA, ACCEPTANCE, FINAL_REPORT, `report/` |

## Gotchas

- Everything is stored in UTC (MySQL runs at `+00:00`); the UI shows IST (Asia/Kolkata).
- `make seed` drops and rebuilds the `vehicle_rental` database.
- The dataset has future bookings (to Jan 2027). The importer cancels reservations whose start has passed
  (no-shows), thins the rest to 35 % of fleet hours per month (`thin_future`), and `scenario_demo.py` frees its own demo cars by cancelling their reservations in the demo
  window (tagged `Quote_Ref = 'DEMO-FREED'`, restored on reset). Never let the demo depend on cars being idle;
  `tests/seed/test_demo_dates.py` runs import + core-flow rehearsal with the clock moved 1 and 6 months ahead.
- One-way trips: allowed only if the car's next booking starts at the drop branch or at/after
  `fn_return_ready_by(end)`; then `sp_create_booking` adds an Approved return `Relocation_Plan` (with
  `Booking_ID`). The search SQL in `services/availability.py` must keep the same rule.
- `UNIQUE(Vehicle_ID, Start_Date)` also covers cancelled bookings: pick an unused start time when inserting.
- Input rules live in three places that must stay identical: `backend/app/schemas/api.py` (pydantic),
  `frontend/src/lib/validation.ts` (zod) and the CHECK constraints in `db/schema.sql`. Add cases to
  `shared/validation-cases.json` when a rule changes; both test suites read it. The customer phone CHECK
  accepts both `+91` + 10 digits (imported) and 10 digits starting 6-9 (API).
- Historical driver overlaps and monthly-cap excesses in the dataset are kept and only reported as warnings;
  triggers skip checks only while `@legacy_import = 1`.
