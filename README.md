# Intelligent Vehicle Rental System

A web platform for a vehicle rental company with 20 branches in 20 Indian cities, built for a
**Database Management Systems** course project. It runs on the **team dataset** in `data/dataset/`
(8 tables: 20 branches, 5,000 customers, 400 vehicles, 200 drivers, 50,000 bookings, 35,000 trips,
2,000 maintenance records, 25,000 ratings). The importer adds 22 more vehicles per branch (840 in total) so
every search has enough choice (docs/DECISIONS.md).

- **Customers** search, see a dynamic price with an explanation, book, cancel and rate trips.
- **Branch staff** start and complete trips at the counter.
- **Admins** manage the fleet and drivers, approve relocation plans and watch dashboards.
- **Four ML models**: demand forecast, relocation optimizer (integer programming), a profit-maximising
  price model (booking probability) and rating models, each with a fallback if the model file is missing.
- **Hybrid database**: MySQL 8.4 (normalized tables, views, functions, procedures, triggers, row locking)
  plus MongoDB 7 (comments with sentiment, quote events, lost demand, audit log, ML logs).

> **Honesty notes.** The team dataset is **synthetic** (randomly generated), so the ML metrics are **not
> real-world accuracy**, and because the data has few patterns the models are only about as good as simple
> baselines (see [docs/ML.md](docs/ML.md)). Columns the application needs but the dataset does not have were
> filled in a documented way (see "How the dataset is loaded" below). Branch coordinates are approximate city
> centres, every business constant is our own assumption, and **payment is a mock** (nothing is charged).

---

## 1. What you need

| Tool | Version | Check with |
|---|---|---|
| Docker Desktop (or Docker Engine + Compose) | any recent | `docker compose version` |
| Python | 3.12 | `python --version` (Windows: `py -3.12 --version`) |
| Node.js | 20 or newer | `node --version` |

About 3 GB free disk and 8 GB RAM are enough. Internet is only needed to install packages and pull the
two Docker images.

> **Windows tip:** keep the project in a short folder such as `C:\code\vehicle-rental`. Windows cannot load
> Python's native libraries from very long paths (error "The filename or extension is too long").

## 2. Setup and run (one time, about 10 minutes)

**macOS / Linux** (or Windows with Git Bash and `make`):

```bash
make up
```

```bash
make setup
```

```bash
make seed
```

```bash
make dev
```

**Windows PowerShell:**

```powershell
scripts\setup.ps1
```

```powershell
scripts\seed.ps1
```

```powershell
scripts\run.ps1
```

| Step | What it does |
|---|---|
| `make up` | starts MySQL 8.4 (port **3307**) and MongoDB 7 (port **27018**) in Docker |
| `make setup` | creates `.env`, a Python virtual environment, installs Python and npm packages, creates all tables, views, functions, procedures and triggers |
| `make seed` | rebuilds the database, loads the team dataset from `data/dataset/` (≈20 seconds), trains the models, runs the nightly job, prepares the demo scenario and prints a report with sanity checks |
| `make dev` | starts the API on http://localhost:8000 (docs at `/docs`) and the web app on http://localhost:5173 |

Ports 3307/27018 are used instead of 3306/27017 so the containers never clash with a database you may
already have installed. Change them in `.env` if needed.

### Without Docker

Install **MySQL 8.4** and **MongoDB 7** locally, then in `.env` set `MYSQL_HOST`, `MYSQL_PORT=3306`,
`MYSQL_ROOT_PASSWORD` (the init script uses the root account once to create the database and the `rental`
user) and `MONGO_PORT=27017`. Start MySQL with `log_bin_trust_function_creators=1` (needed to create
stored functions as a normal user) and, ideally, `default-time-zone='+00:00'`. The app also sets every
session to UTC itself. Then run the same commands without `make up`.

## 3. Demo accounts

| Role | Login | Password |
|---|---|---|
| Customer | `demo@rental.test` | `Demo@1234` |
| Admin | `admin` | `Admin@1234` |
| Branch staff, one per branch | `staff_<city>`, e.g. `staff_bengaluru`, `staff_chennai`, `staff_thiruvananthapuram` | `Staff@1234` |

Customers log in at http://localhost:5173/login, staff and admins at http://localhost:5173/admin/login.
Each staff login sees and runs trips only for its own branch. Branches added later through the admin
screen get no staff login.
The 5,000 dataset customers have no known password (the dataset has none); they exist as history.

The 10-minute evaluator script is in [docs/DEMO.md](docs/DEMO.md). Reset the demo at any time with
`make demo-reset` (Windows: `scripts\demo_reset.ps1`). To rehearse the core demo flow automatically first (9 steps), run
`scripts/demo_reset.sh --rehearse` (Windows: `scripts\demo_reset.ps1 -Rehearse`).

## 4. Tests

| Command | What it runs |
|---|---|
| `make test` | backend `pytest` (DB, unit, API, ML: 121 tests) + frontend `vitest` |
| `make e2e` | Playwright browser test: register → search → book → staff start/complete → rate (needs the API on :8000) |
| `scripts/verify_all.sh` / `scripts\verify_all.ps1` | everything above on separate `*_verify` databases, plus a dataset import (last 120 days + future bookings), training, nightly job, demo rehearsal and an HTTP smoke test; prints a PASS/FAIL table |

The database tests use throw-away databases (`vehicle_rental_test`, `vehicle_rental_logs_test`); they never
touch your demo data. For the browser test run `npx playwright install chromium` once inside `frontend/`.

## 5. How the dataset is loaded (`backend/app/seed/import_dataset.py`)

Everything in the dataset is copied as is. The application needs a few columns the dataset does not have;
each is filled in one documented way:

| Dataset | Application | How it is filled |
|---|---|---|
| `BRANCH.Address` "12 Main Road, Bengaluru" | `Street` + `City` | street part only (the city is already in `City`); see the normalization |
| no coordinates or capacities | `Latitude`, `Longitude`, capacities | approximate city-centre coordinates; 12 two-wheelers, 30 four-wheelers, 15 drivers per branch |
| `VEHICLE.Base_Rate` (₹ per **day**) | `Per_KM_Price_Basic` | Base_Rate ÷ 80, so a day of up to 80 km costs exactly the day rate |
| `VEHICLE.Seating_Cap` | `Vehicle_Type.Seating_Cap` | seats depend on the type (normalization: Type → Seating_Cap) |
| no mileage, year, fuel | `Mileage_KM`, `Year_Mfg`, `Fuel_Type` | mileage = km of the vehicle's trips; year and fuel not recorded (NULL) |
| no service schedule | `Next_Service_KM`, `Last_Service_Date` | the service clock starts at import (maintenance rows are kept as history) |
| `DRIVER` without salary/phone, "On Leave" | `Monthly_Salary`, `Phone`, `Availability` | ₹22,000; NULL; OffDuty |
| `CUSTOMER` without licence expiry or password | `Licence_Expiry`, `Password_Hash` | NULL (not checked); unusable password |
| booking dates without time | `Start_Date`, `End_Date` | completed: the trip's real times; others: 09:00 IST |
| Pending / Confirmed | Reserved | future bookings that overlap an earlier booking of the same car are imported as **Cancelled** (3,248 when imported on 2026-12-07) |
| Pending / Confirmed whose start date has already passed | Cancelled (no-show) | the dataset was generated earlier, so these reservations never became trips; imported as **Cancelled** with payment Refunded. 1,336 bookings when imported on 2026-12-07; the number grows as the import date moves into the dataset's future bookings (it runs to 2027-01-24), and the overlap count above shrinks because no-shows no longer block later bookings |
| `RATING.Score` (one score) | car, driver and value scores | the one score is used for all three |

Two known problems of the dataset's **history** are kept as recorded and reported as warnings by
`python -m app.seed.report`: drivers on two trips at once (25,704 pairs) and driver-months over the hour
cap. They are loaded with the session flag `@legacy_import` (see `db/triggers.sql`); every new trip is
checked by the triggers.

**Vehicle types** (`Vehicle_Type` table; base rate = median day rate of the type ÷ 80; operating cost
40 % and service reserve 8 % of it are our **assumptions**):

| Type | Class | Seats | Base ₹/km | Operating cost ₹/km | Service reserve ₹/km |
|---|---|---|---|---|---|
| Two-Wheeler | TwoWheeler | 2 | 8.75 | 3.50 | 0.70 |
| Hatchback | FourWheeler | 5 | 23.15 | 9.26 | 1.85 |
| Sedan | FourWheeler | 5 | 30.00 | 12.00 | 2.40 |
| MUV | FourWheeler | 7 | 40.55 | 16.22 | 3.24 |
| SUV | FourWheeler | 7 | 44.30 | 17.72 | 3.54 |

All 36 business constants live in the `Policy` table.

## 6. Project map

| Folder | Contents |
|---|---|
| `db/` | `schema.sql`, `views.sql`, `routines.sql`, `triggers.sql`, `seed_policy.sql`, `queries_for_viva.sql` |
| `backend/app/` | FastAPI app: `routers/`, `services/` (pricing, search, booking, drivers, rating rules), `ml/` (models), `seed/` (dataset importer, demo scenario, report), `jobs/` (nightly) |
| `data/dataset/` | the team dataset (8 CSV files), loaded by `python -m app.seed.import_dataset` |
| `backend/tests/` | `db/` triggers + procedures + concurrency, `unit/`, `api/`, `ml/` |
| `frontend/src/` | React app: `pages/customer`, `pages/admin`, `components`, `api/client.ts` |
| `docs/` | decisions, ER diagram, normalization, API, ML, demo script, viva Q&A, acceptance checklist, final report |

## 7. Documentation

- [DECISIONS.md](docs/DECISIONS.md): every choice the specification left open
- [ER.md](docs/ER.md): Mermaid ER diagram · [NORMALIZATION.md](docs/NORMALIZATION.md): UNF → BCNF
- [API.md](docs/API.md): endpoints and error codes · [ML.md](docs/ML.md): the four models and their metrics
- [DEMO.md](docs/DEMO.md): evaluator script · [VIVA_QA.md](docs/VIVA_QA.md): 35 questions with answers
- [ACCEPTANCE.md](docs/ACCEPTANCE.md): the acceptance checklist with evidence · [FINAL_REPORT.md](docs/FINAL_REPORT.md)
