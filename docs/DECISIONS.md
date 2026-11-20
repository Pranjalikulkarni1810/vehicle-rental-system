# Decisions log

One line per decision that the specification left open, or where we chose a specific way to do something.

## Phase 0 – setup
- Host ports are **3307** (MySQL) and **27018** (MongoDB) instead of the defaults, so the containers never clash with a MySQL/MongoDB already installed on a student laptop. Change them in `.env` if needed.
- The MySQL server runs with `--default-time-zone=+00:00`, so `NOW()` and `CURDATE()` are UTC. This keeps the rule "store everything in UTC" true inside stored procedures and triggers too.
- `--log-bin-trust-function-creators=1` lets a non-root user create stored functions (MySQL needs this when binary logging is on).
- MySQL buffer pool 256 MB and Mongo cache 0.25 GB to stay comfortable on an 8 GB laptop.
- The Python virtual environment lives in `backend/.venv`. Scripts find `bin/python` (Unix) or `Scripts/python.exe` (Windows) automatically.
- `make` is not installed on Windows by default, so every Makefile target has a PowerShell script equivalent; the README shows both.
- Added `pydantic-settings` (reads `.env` into a typed settings object; it is the official Pydantic v2 split-out of `BaseSettings`), `email-validator` (needed by Pydantic's `EmailStr`), `cryptography` (PyMySQL needs it for MySQL 8's default `caching_sha2_password` login) and `tzdata` (Windows has no system time-zone database for `Asia/Kolkata`).
- `bcrypt` is pinned to 4.0.1 because newer versions break `passlib`'s version check.

## Phase 1–2 – database
- Apply order is schema → seed_policy → routines → views → triggers, because the views call stored functions (e.g. `fn_loyalty_discount`) and MySQL checks them when a view is created.
- SQL files are applied by a small Python runner (`app/db/init.py`) that understands `DELIMITER $$`, so no MySQL command-line client is needed on Windows.
- `Vehicle_Type_Cost` got an extra `Default_Seats` column so `GET /api/vehicle-types` can list seats from one table.
- `Entity_Flag` has a generated column `Open_Key` with a UNIQUE index: it is filled only while a flag is Open, so the database itself allows one Open flag per entity and type.
- `fn_booking_driver_hours`: a booking uses at most `MAX_DRIVER_HOURS_PER_DAY` driver hours per booked day (a 3-day trip is 30 hours, not 72). The trigger, the view and Python all use this rule.
- `sp_create_booking` also refuses a booking whose drop branch differs from where the vehicle's NEXT booking starts (otherwise a one-way trip would strand a later customer). Same idea for drivers in the assignment service.
- A UNIQUE(Vehicle_ID, Start_Date) clash inside `sp_create_booking` is reported as `VEHICLE_OVERLAP`. Because that key also covers cancelled bookings, search hides a vehicle that has any booking with exactly the same start.
- `sp_start_trip` also checks the staff member's branch (`WRONG_BRANCH`), that the vehicle is still Available and physically at the pickup branch.
- `sp_complete_trip` stores the ACTUAL drop branch in `Booking.Drop_Branch_ID`, and if the car comes back early it shortens `Booking.End_Date` to the return time, so `fn_vehicle_branch_at` stays correct.
- The Trip UPDATE trigger re-checks driver rules only when the driver changes or a cancelled trip is revived; starting or completing a trip with the same driver is never blocked.
- The vehicle status trigger blocks ANY change away from Retired (not only to Available).
- `sp_execute_relocation` refuses a vehicle/driver with any live booking ending after 06:00 of the planned day (the spec's ±6 h rule plus later bookings, which a move would break).
- `v_profit_monthly` simplifications: driver salaries are charged to the driver's CURRENT branch for every month since they joined; maintenance is charged to the vehicle's current branch (Maintenance has no branch column).
- `JSON_TABLE` cannot take a subquery as input, so the loyalty function first reads the JSON into a variable.
- Development note: this project was built in a folder with a very long Windows path; Windows cannot load native Python libraries (numpy, cryptography) from paths over 260 characters. If you see "The filename or extension is too long", move the project to a short folder such as `C:\code\vehicle-rental`.

## Phase 3 – synthetic data
- The pricing formula lives in `services/pricing_core.py` as pure functions (no database access); `services/pricing.py` (Phase 4) only gathers inputs from MySQL. So the generator used the REAL pricing formula from the start instead of a temporary per-km stub, and no re-seed was needed after Phase 4.
- Within each simulated day, requests are handled in time order, and a (vehicle, start) slot used by a cancelled booking is not reused, because UNIQUE(Vehicle_ID, Start_Date) covers cancelled rows too.
- Without any rebalancing the deliberate one-way imbalance would empty Electronic City within weeks, so the simulation includes a historical "weekly manual rebalancing" every Monday (stored as Executed `Relocation_Plan` rows with no model run). This also gives the profit view real relocation costs.
- A one-way drop is turned into a round trip if the drop branch is already at vehicle (or driver) capacity, so no branch ever exceeds capacity.
- Ground truth for conversion: each request is shown a price and the customer books with probability `sigmoid(2.2 − 3.0·(price_ratio − 1) − 0.15·one_way + 0.4·weekend + noise)`; requests that do not book stay as non-converted quotes. Each booking also gets 3–5 extra non-converted "browsing" quotes at a higher price ratio, as the spec asks; these make the learned curve somewhat steeper than the formula alone.
- `value_score` uses price paid ÷ MARKET reference price (type base rate × billed km × duration factor + driver charge). Over-priced vehicles have a per-km price 33 % above their type's base rate; using `Per_KM_Price_Basic` itself as the reference would hide the over-pricing.
- Synthetic customers get a bcrypt hash of a random secret that is thrown away, so they cannot log in; only the documented demo accounts have known passwords.
- Trips still running "today" are stored as Active bookings with an InProgress trip, so staff can complete them in the admin UI.
- Determinism: the same `--seed` and `--end-date` give the same rows (checked by checksum on two runs). Which trips count as "still Active" depends on the current clock time.
- `--small` = 120 days and 300 customers (used by tests and `verify_all`).
