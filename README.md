# Intelligent Vehicle Rental System (Bengaluru)

A web platform for a vehicle rental company with 8 branches in Bengaluru, built for a
**Database Management Systems** course project.

- **Customers** search, see a dynamic price with an explanation, book, cancel and rate trips.
- **Branch staff** start and complete trips at the counter.
- **Admins** manage the fleet and drivers, approve relocation plans and watch dashboards.
- **Four ML models**: demand forecast, relocation optimizer (integer programming), a profit-maximising
  price model (booking probability) and rating models, each with a fallback if the model file is missing.
- **Hybrid database**: MySQL 8.4 (normalized tables, views, functions, procedures, triggers, row locking)
  plus MongoDB 7 (comments with sentiment, quote events, lost demand, audit log, ML logs).

> **Honesty notes.** All data is **synthetic**, produced by our own simulator (`backend/app/seed/generate.py`).
> The ML metrics only show how well the models recover the patterns we put into that simulator; they are
> **not real-world accuracy**. Branch coordinates are approximate, street addresses and phone numbers are
> made up, every business constant is our own assumption, and **payment is a mock** (nothing is charged).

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
| `make seed` | generates ~18 months of synthetic history (≈19,000 bookings), trains the models, runs the nightly job, prepares the demo scenario and prints a report with sanity checks |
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
| Branch staff (Indiranagar) | `staff_indiranagar` | `Staff@1234` |

Customers log in at http://localhost:5173/login, staff and admins at http://localhost:5173/admin/login.
The 1,200 synthetic customers have random passwords that nobody knows; they exist only as history.

The 10-minute evaluator script is in [docs/DEMO.md](docs/DEMO.md). Reset the demo at any time with
`make demo-reset` (Windows: `scripts\demo_reset.ps1`). To rehearse all 7 steps automatically first, run
`scripts/demo_reset.sh --rehearse` (Windows: `scripts\demo_reset.ps1 -Rehearse`).

## 4. Tests

| Command | What it runs |
|---|---|
| `make test` | backend `pytest` (DB, unit, API, ML: 120 tests) + frontend `vitest` |
| `make e2e` | Playwright browser test: register → search → book → staff start/complete → rate (needs the API on :8000) |
| `scripts/verify_all.sh` / `scripts\verify_all.ps1` | everything above on separate `*_verify` databases, plus seed, training, nightly job, demo rehearsal and an HTTP smoke test; prints a PASS/FAIL table |

The database tests use throw-away databases (`vehicle_rental_test`, `vehicle_rental_logs_test`); they never
touch your demo data. For the browser test run `npx playwright install chromium` once inside `frontend/`.

## 5. Reference data (seeded; see `db/seed_policy.sql`)

**Vehicle types** (`Vehicle_Type_Cost` table; operating cost and service reserve are our **assumptions**):

| Type | Seats | Base ₹/km | Operating cost ₹/km | Service reserve ₹/km |
|---|---|---|---|---|
| Scooter | 2 | 4 | 1.5 | 0.4 |
| Bike | 2 | 5 | 2.0 | 0.5 |
| Hatchback | 5 | 9 | 4.0 | 0.8 |
| Sedan | 5 | 11 | 4.8 | 0.9 |
| SUV | 7 | 15 | 7.0 | 1.3 |
| Jeep | 5 | 16 | 7.5 | 1.4 |

**Branches** (coordinates approximate, addresses invented): Indiranagar, Koramangala, Whitefield,
Electronic City, Jayanagar, Hebbal, Majestic (City Railway Station), Kempegowda Airport, with the
capacities of the specification. All 35 business constants live in the `Policy` table.

## 6. Project map

| Folder | Contents |
|---|---|
| `db/` | `schema.sql`, `views.sql`, `routines.sql`, `triggers.sql`, `seed_policy.sql`, `queries_for_viva.sql` |
| `backend/app/` | FastAPI app: `routers/`, `services/` (pricing, search, booking, drivers, rating rules), `ml/` (models), `seed/` (generator, demo), `jobs/` (nightly) |
| `backend/tests/` | `db/` triggers + procedures + concurrency, `unit/`, `api/`, `ml/` |
| `frontend/src/` | React app: `pages/customer`, `pages/admin`, `components`, `api/client.ts` |
| `docs/` | decisions, ER diagram, normalization, API, ML, demo script, viva Q&A, acceptance checklist, final report |

## 7. Documentation

- [DECISIONS.md](docs/DECISIONS.md): every choice the specification left open
- [ER.md](docs/ER.md): Mermaid ER diagram · [NORMALIZATION.md](docs/NORMALIZATION.md): UNF → BCNF
- [API.md](docs/API.md): endpoints and error codes · [ML.md](docs/ML.md): the four models and their metrics
- [DEMO.md](docs/DEMO.md): evaluator script · [VIVA_QA.md](docs/VIVA_QA.md): 35 questions with answers
- [ACCEPTANCE.md](docs/ACCEPTANCE.md): the acceptance checklist with evidence · [FINAL_REPORT.md](docs/FINAL_REPORT.md)
