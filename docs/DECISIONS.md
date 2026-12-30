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
- (Superseded by the dataset switch below: `Vehicle_Type_Cost` became `Vehicle_Type`, which also holds `Seating_Cap` and `Vehicle_Class`.)
- `Entity_Flag` has a generated column `Open_Key` with a UNIQUE index: it is filled only while a flag is Open, so the database itself allows one Open flag per entity and type.
- `fn_booking_driver_hours`: a booking uses at most `MAX_DRIVER_HOURS_PER_DAY` driver hours per booked day (a 3-day trip is 30 hours, not 72). The trigger, the view and Python all use this rule.
- `sp_create_booking` also refuses a booking whose drop branch differs from where the vehicle's NEXT booking starts (otherwise a one-way trip would strand a later customer). Same idea for drivers in the assignment service. *Changed later:* a one-way trip IS allowed when the next booking starts at or after 18:00 of the day after the trip ends (`fn_return_ready_by`), and the booking then inserts an Approved `Relocation_Plan` return move (drop branch → next booking's branch) for that day, linked by `Relocation_Plan.Booking_ID`, costed at road km × (type running cost + `DRIVER_TRAVEL_COST_PER_KM`). Cancelling the booking marks the move Rejected. With the old rule no one-way search ever returned a car, because every car has a later booking from its home branch. Drivers keep the old rule.
- A UNIQUE(Vehicle_ID, Start_Date) clash inside `sp_create_booking` is reported as `VEHICLE_OVERLAP`. Because that key also covers cancelled bookings, search hides a vehicle that has any booking with exactly the same start.
- `sp_start_trip` also checks the staff member's branch (`WRONG_BRANCH`), that the vehicle is still Available and physically at the pickup branch.
- `sp_complete_trip` stores the ACTUAL drop branch in `Booking.Drop_Branch_ID`, and if the car comes back early it shortens `Booking.End_Date` to the return time, so `fn_vehicle_branch_at` stays correct.
- The Trip UPDATE trigger re-checks driver rules only when the driver changes or a cancelled trip is revived; starting or completing a trip with the same driver is never blocked.
- The vehicle status trigger blocks ANY change away from Retired (not only to Available).
- `sp_execute_relocation` refuses a vehicle/driver with any live booking ending after 06:00 of the planned day (the spec's ±6 h rule plus later bookings, which a move would break).
- `v_profit_monthly` simplifications: driver salaries are charged to the driver's CURRENT branch for every month since they joined; maintenance is charged to the vehicle's current branch (Maintenance has no branch column).
- `JSON_TABLE` cannot take a subquery as input, so the loyalty function first reads the JSON into a variable.
- Development note: this project was built in a folder with a very long Windows path; Windows cannot load native Python libraries (numpy, cryptography) from paths over 260 characters. If you see "The filename or extension is too long", move the project to a short folder such as `C:\code\vehicle-rental`.

## Phase 3 – synthetic data (replaced by the team dataset, see the last section)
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

## Phase 4 – backend
- The ML modules (`app/ml/*`) were written together with Phase 4 because pricing, search and driver assignment call them. Every call has a fallback (rule multiplier m0, rolling averages, 3.5), so Phase 4 works and is tested with an EMPTY models folder.
- `POST /api/bookings` accepts an optional `accepted_price`. After a `409 PRICE_CHANGED` (which returns `new_price`), the UI sends the new price back to confirm; without it the booking is refused.
- A quote can be used for one booking only (`409 QUOTE_USED`).
- If MongoDB is down, search returns a signed, 15-minute JWT (`quote_ref` starting with `jwt:`) instead of a Mongo id, so customers can still book (degraded mode). `Booking.Quote_Ref` stays NULL in that case.
- Extra validation codes beyond the spec: `START_TOO_SOON`, `END_BEFORE_START`, `TOO_LONG`, `BAD_KM`, `NO_DRIVER_FOR_TWO_WHEELER`, `QUOTE_NOT_FOUND`, `QUOTE_MISMATCH`, `QUOTE_NOT_YOURS`, `ALREADY_RATED`, `DRIVER_SCORE_REQUIRED`.
- Search masks the middle of the registration number (`KA03****21`); staff screens show it in full.
- Staff of the pickup OR the drop branch may complete a trip (the car is returned at the drop counter); only pickup-branch staff may start it.
- Extra endpoints: `GET /api/admin/trips/{id}/price-preview` (completion price before confirming) and `GET /api/admin/audit` (recent audit log).
- Rating rules use a "fresh start" window: a rule only counts ratings given after the company last acted on the same problem (resolved flag, last price change, service date). Otherwise one bad streak would fire again right after a service.
- A price RESTORE (value score back ≥ 3.8) is recorded as an already-Resolved `PriceReduction` flag, so the rule knows when the price last changed.
- Rating comments go to MongoDB first with a placeholder `rating_id` ("pending-trip-N", unique per trip), because the real `Rating_ID` only exists after the MySQL insert; the document is updated right after. If the MySQL insert fails, the comment document is deleted again.
- `LOKY_MAX_CPU_COUNT` is set in `app/__init__.py` to silence a harmless joblib warning on Windows 11 (no `wmic` tool).

## Phases 5–6 – ML, relocation, nightly job
- Forecast evaluation is ONE-day-ahead on the 8-week test window (lags come from real past values), which is the fair comparison with the "same weekday last week" baseline. The live 7-day forecast is recursive (later days use earlier predictions), so its real accuracy for days 2–7 is lower than the reported test metric.
- Forecast dates are today … today+6 (Bengaluru calendar). Prices for later dates use m0 = 1.00 (no `Price_Factor` row).
- Rating models use the vehicle's CURRENT condition (we do not keep condition history), a small known leak, written in ML.md.
- Value-score "price ratio" for the rating model = price ÷ market reference (type base rate), the same definition the simulator used.
- Relocation: the capacity constraint is `inflow − outflow ≤ max(0, capacity − units already at the branch)`. If a branch is already over capacity, nothing more may arrive, but it is not forced to send cars away. Generating a new plan marks older `Proposed` plans for the same days as `Expired` (they are replaced). Resources already in a Proposed/Approved plan are never picked twice.
- Relocation runs are recorded in `ML_Model_Run` (model name `relocation`, no artifact) so every plan row can point to the run that created it.
- Driver demand per branch = four-wheeler forecast × that branch's historical driver-request share × 1.2, as specified.
- The nightly job's step 7 records whether the summary could be written to MongoDB (it reports "not stored" in degraded mode).

## Phases 7–8 – frontend
- Phases 7 and 8 are one commit: `App.tsx` lazily imports the admin pages, so the customer half alone would not build.
- No toast library: a 40-line `components/Toast.tsx` is enough and avoids a dependency.
- The login token is kept in `localStorage` (one token at a time; logging in as staff replaces a customer login). Every storage access is wrapped in try/catch.
- Dates are typed in `<input type="datetime-local">` and treated as Bengaluru time (`date-fns-tz` converts them to UTC for the API); all times are shown in IST.
- Search parameters live in the URL (`/results?pickup=…`), so a results page can be reloaded or shared.
- Price range: one "maximum price" slider (the API also accepts `min_price`; a minimum is rarely useful to a renter).
- Demo payment: the card fields are validated in the browser only and are never sent to the API.
- Branch staff see only "Bookings & trips" (the fleet and ML endpoints are admin-only in the API too).
- The relocation table hides Expired/Rejected plans unless "Show expired and rejected plans" is ticked.
- Email validation uses a simple pattern on both sides. Pydantic's `EmailStr` was replaced because it refuses reserved domains like `.test`, which would have blocked the documented demo login `demo@rental.test` (found while testing the UI; covered by a regression test).
- Development note: on this machine the project folder path is very long, so `node_modules` was installed in a short-path mirror for building and testing. Nothing in the project depends on that; `npm install` inside `frontend/` is the normal path.

## Phase 9 – demo, E2E, fixes found while testing (demo numbers below are from the old generator; see the last section)
- **Deviation from the spec's exact SQL:** `fn_vehicle_branch_at` and `fn_driver_branch_at` now look only at LIVE bookings/trips (Reserved/Active, Scheduled/InProgress) and otherwise return the current `Branch_ID`. The spec's version also read Completed bookings, so it ignored any move after the last trip (an executed relocation, an admin branch edit): a car relocated Majestic → Airport was still reported at Majestic and never appeared in Airport searches. Completed trips already update `Branch_ID` in `sp_complete_trip`, so nothing is lost. Regression test: `test_branch_at_follows_executed_relocation`.
- Relocation only picks cars/drivers that are physically at the source branch now (the optimizer may count returning cars as supply, but the plan must be executable).
- The demo "Saturday" is the **demo day = tomorrow** (Bengaluru date), because the relocation planning window is 2 days (`RELOCATION_LOOKAHEAD_DAYS`). The quiet comparison day is 3 days later. The weekday therefore depends on when `make demo-reset` is run; DEMO.md explains this.
- Demo forecast numbers: Airport forecast 7 (×1.15 safety → 9 cars needed) against 2 free sedans; Majestic forecast 1.7 (needs 2) with about 9+ free. This produces 7 moves Majestic → Airport, unmet 10 → 0.
- Demo bad sedan: its last 8 car scores average **3.25** (spec: 2.7). With 2.7 over 8 ratings the rule (≥ 5 ratings, average < 3.0) would already have fired before the demo. 3.25 × 8 + 1 + 1 = 28 over 10 ratings = 2.8 < 3.0, so the SECOND low rating in the demo moves it to Maintenance.
- Over-priced hatchback: the demo resets its multiplier to 1.000; the next rule run cuts it to 0.950 and a second run does not cut again (no new ratings since the cut). The margin floor in the price formula still applies on top.
- `make demo-reset` also undoes a rehearsal: it removes all of the demo customer's bookings (so loyalty is back to 2 trips), and the flags raised on the demo sedan, and expires open relocation plans.
- `python -m app.seed.demo_rehearsal` runs all 7 demo steps through the API, checks the expected outcome of each and resets the scenario. Used by `verify_all`.
- UI bug found by the Playwright test: with vehicle type "Any", react-hook-form submits `null` for the unchecked radio group and the zod rule only allowed `undefined`, so the search silently did nothing. Fixed (`.nullish()`) with a unit test.

## Switch to the team dataset
The synthetic generator was replaced by the team's dataset (`data/dataset/`, 8 CSV files). The importer is
`backend/app/seed/import_dataset.py`; README §5 lists how every missing column is filled. Decisions:
- **Normalization applied to the schema:** `Type → Seating_Cap` moved seats into the new table `Vehicle_Type`
  (which replaces `Vehicle_Type_Cost` and also holds `Vehicle_Class`, base rate and cost assumptions);
  `Branch.Address` keeps only the street. `Vehicle.Type` is now a foreign key instead of an ENUM, so a new
  type is one row in `Vehicle_Type`, not a schema change. `Rating.Customer_ID` stays as a controlled
  redundancy guarded by `trg_rating_only_after_completion` (docs/NORMALIZATION.md §4).
- **Nullable columns** for facts the dataset does not record: `Vehicle.Fuel_Type`, `Vehicle.Year_Mfg`,
  `Customer.Licence_Expiry` (not checked when NULL), `Driver.Phone`. Age-based pricing treats an unknown age
  as 0.
- **Prices:** `VEHICLE.Base_Rate` is a day rate; `Per_KM_Price_Basic = Base_Rate ÷ 80`. Type base rate =
  median of the type ÷ 80; operating cost 40 % and service reserve 8 % of it (assumptions).
- **Overlapping future bookings** are imported as Cancelled so the overlap rule holds for live data
  (4,067 originally; 3,248 since the no-show rule below, on an import of 2026-12-07).
- **No-shows:** a Pending/Confirmed booking whose start is already in the past at import time never became a trip
  (the dataset was generated earlier), so it is imported as Cancelled/Refunded before the overlap check
  (1,336 on 2026-12-07; the count depends on the import date). Without this, stale reservations kept cars "busy".
  **Historical driver overlaps** (25,704 pairs) and monthly-cap excesses are kept as recorded: the trip
  trigger skips its checks only while the session variable `@legacy_import = 1` is set by the importer, and
  `app.seed.report` lists them as warnings (not failures).
- **Relocation in a 20-city network:** `RELOCATION_UNMET_PENALTY` raised from 1,500 to 5,000 (moves between
  cities cost thousands of rupees). Every dataset car has later bookings, so the "no later booking" rule
  would forbid every move; it became the **lending rule**: a car may move if its next booking is at least
  `RELOCATION_MIN_FREE_DAYS` (3) days away or starts at the destination, and `sp_execute_relocation` then
  adds an approved return plan for the day before that booking. Search and `sp_create_booking` accept a lent
  car only when that return plan exists and lands before the requested booking.
- **ML without signal:** training raises `NotEnoughData` when there is nothing to learn (no quote events for
  the conversion model) and the run is recorded as *skipped*; the app then uses the rule fallback. All
  trained models are deleted on import, so a model from earlier data is never used.
- **Demo scenario** (`app.seed.scenario_demo`, superseded by the scope cut below): Mumbai = stock-out,
  Pune = spare cars, Bengaluru = customer, staff and ratings. The dataset's ratings are random, so the demo
  added a few ratings tagged `DEMO-SCENARIO` to create the bad car, over-priced hatchback and poor driver.
  `demo-reset` also undid relocations executed since the last reset.
- **Admin bookings list** is ordered by distance from now (`ABS(TIMESTAMPDIFF(...))`), because the dataset
  has thousands of future reservations and today's bookings were otherwise on a late page.

## Front-end redesign (ROVE design system)
- The UI follows the team's Stitch design "ROVE" (warm ivory, forest green, Crimson Pro / Commissioner /
  Spline Sans Mono). `tailwind.config.js` remaps Tailwind's indigo/slate/emerald/amber/rose scales to that
  palette, so every page changed from one place; the header, home page (hero + branch map from real
  coordinates), auth pages and result cards were rebuilt in the editorial layout. Stock photos from the
  design were not used (no external images).
- Forms mark invalid fields with `aria-invalid` + `aria-describedby`, and show the server's refusal
  (code and status) inside the form. The staff login now uses a zod schema like the other forms.
- `frontend/e2e/validation-screenshots.mjs` re-creates the Component 8 screenshots in
  `docs/screenshots/component8/` (PDF built by `make_pdf.py` there).

## Scope cut: core DBMS demo (Dec 2026)
- For now only the core DBMS features are demoed (CLAUDE.md "Current scope"). The ML and recommendation
  features (forecast, relocation, dynamic/ML pricing, rating models, rating rules, nightly job) are out of scope:
  their code is unchanged and still runs with its fallbacks, but the demo no longer shows them.
- **Demo scenario** now prepares only the core flow at Bengaluru: `demo@rental.test` with no bookings and 2
  four-wheelers that are free for the next 8 days. The Mumbai stock-out, relocation, price factors and the
  rating-rule cars/driver were removed from the scenario (their code paths are not deleted from the app).
- **Demo makes its own room (date-independent):** the dataset has reservations for almost every car, so once the
  real date reached them (Dec 2026) no Bengaluru sedan was free and `make seed` stopped. The scenario picks its
  cars deterministically (previous run's cars first, then lowest Vehicle_ID) and cancels the dataset reservations
  of those cars in the 8-day window. Only plain imported reservations (Reserved, no Quote_Ref, Scheduled trip
  without driver) are touched; each is tagged `Quote_Ref = 'DEMO-FREED'` and the next reset restores exactly
  those rows (one transaction per row; a row whose slot was booked meanwhile stays tagged and is reported).
  Reset also removes all of the demo customer's bookings, ratings and their MongoDB comments.
- **Rehearsal** (`python -m app.seed.demo_rehearsal`, 9 steps): registration validation and the three logins,
  search with quote and driver, booking with driver, staff start/complete with the final bill, rating with a
  MongoDB comment, cancellation, branch-restricted staff (403 `WRONG_BRANCH`), and the SQL refusals
  `VEHICLE_OVERLAP` / `RATING_NOT_ALLOWED`, and the profile update. Step 7 books a car at another branch for
  the demo customer itself, so it does not depend on dataset reservations; it also edits a branch's contact
  and puts it back.
- `tests/seed/test_demo_dates.py` imports the dataset and runs scenario + rehearsal with the clock 1 and 6 months
  later (`time-machine` for Python, MySQL `SET timestamp` on every connection checkout).
- Free past slots for inserted rows avoid any start already used, because `UNIQUE(Vehicle_ID, Start_Date)` also
  covers cancelled bookings (the no-show rule creates many such rows).

## Report-gap fixes (Dec 2026, docs/REPORT_GAP.md)
- **Branch management (D5):** `POST /api/admin/branches` and a wider `PATCH` (name, street, city, contact,
  capacities) plus an admin Branches page. Latitude/longitude are set when a branch is created and are not editable
  afterwards, because distances, relocation costs and one-way prices are computed from them.
- **Profile update (DFD 1.4):** `PATCH /api/auth/me` for name, phone and email with the registration rules; the
  model forbids other fields, so `licence_no` is read-only (422). The Profile form sends only changed fields and
  shows imported `+91` phones without the prefix, so a customer can change their name without touching the phone.
  `demo-reset` finds the demo customer by email or licence and restores name, phone and email.
- **Candidate keys (A9):** `UNIQUE (Branch.Contact_No)` and `UNIQUE (Rating.Comment_Ref)` (NULLs allowed). The
  imported data had no duplicates (20 distinct contacts; all dataset Comment_Refs are NULL).
- **CHECK constraints (E3, D20):** email and licence format for customers, phone (NULL allowed) and licence for
  drivers, with `REGEXP_LIKE(..., 'c')` (case-sensitive; the default collation is case-insensitive). Every
  imported row passed before they were added. Customer phone: all 5,001 stored phones are `+91` followed by 10
  digits (dataset format) while the API stores 10 digits starting with 6–9, so `ck_customer_phone` accepts
  **both** forms; the data was not changed, and new input through the browser and API is still 10 digits.
- **One rule set:** pydantic validators are shared (`Phone`, `Licence`, `Contact`, name/street lengths) by
  registration, profile, drivers and branches; zod uses the same steps (trim, lower-case email, max 120, same
  regex) and `shared/validation-cases.json` is run against both.
- Test branches get distinct contact numbers (`tests/helpers.py`) because of the new UNIQUE key.


- Import thins the dataset's future reservations: per month it cancels (Refunded) future Reserved bookings, chosen by a fixed hash of Booking_ID, until their vehicle-hours are at most `FUTURE_BOOKED_SHARE` = 35 % of the fleet (about the share of past months; the dataset had ~67 % for December 2026, so most searches found nothing). Counted in the import report as `future_bookings_cancelled_to_free_cars`.
- Import seeds one branch-staff login per branch, `staff_<city>` (letters/digits of the city; `_<Branch_ID>` added if a city has two branches), all with the demo password `Staff@1234`. `staff_bengaluru` keeps Admin_ID 2. Branches added later through the admin screen get no login.
- Customers can say "I've returned it" on an Active trip (`sp_request_return`, sets `Trip.Return_Requested_At`). It does not end the trip: the odometer reading and final bill still need staff, who see a "Return requested" badge and get those trips first in Bookings & trips. An existing database needs `ALTER TABLE Trip ADD COLUMN Return_Requested_At DATETIME NULL AFTER Final_Price` (or `make seed`) and `make db`.
- One-way quotes count the full return move in the cost (road km from the drop branch to where the car's next booking starts, or back to the pickup if it has none; × (running cost + `DRIVER_TRAVEL_COST_PER_KM`), the same formula as the planned `Relocation_Plan`). Before, only half the running cost of pickup→drop was counted, so e.g. Chennai → Hyderabad was quoted ₹4,790 against a ₹10,221 return. The minimum-margin floor now keeps the price above the return cost; the ≤ 1.25 one-way factor is unchanged. Trips that move a car to a short branch (relocation discount) keep the old half share, since that car is not driven back.
- Added a customer "Picked for you" page (team request) with its own collaborative-filtering model (`app/ml/recommender.py`). The team dataset has no customer preferences to learn (model 3.0 % vs random 2.5 % hit rate @ 10, see docs/ML.md §5), so the match score is trip fit × (55 % + 20 % taste + 15 % price + 10 % rating) and the page shows the model's test numbers honestly. Round trips only (pickup = drop). The new model is not listed by `registry.status()`/the admin ML page and is not deleted by `registry.remove_all()`, to leave the out-of-scope ML code untouched; the seed scripts retrain it after every import.
- Admin ML page fixes (team request, an exception to the scope note in CLAUDE.md): the Demand forecast page opens on the first real branch (it asked for branch 8; ids are 1001-1020); the Relocation page explains a run with no moves and shows the real unmet-booking penalty (the relocation summary now includes `unmet_penalty`) instead of a hard-coded ₹1,500; the ML models page shows the recommender's hit rate@10 as its headline metric.
- Relocation: a lent car cannot be returned before its planned return date (`sp_execute_relocation` raises `RETURN_NOT_DUE`). Executing the automatic return straight away had undone the move, so the optimizer kept proposing it again. `RELOCATION_LOOKAHEAD_DAYS` raised from 2 to 7 (team request): with 2 days only one branch was ever short; 7 days matches the demand forecast's horizon (days 2-7 of the forecast are less accurate).
- More vehicles (team request): the dataset has 20 vehicles per branch, so a search showed 6-10 cars. The importer adds 22 new vehicles per branch (8 two-wheelers, 4 hatchbacks, 4 sedans, 3 SUVs, 3 MUVs; `EXTRA_PER_BRANCH`), priced from the dataset's own rates for the type, fixed seed 2026: 840 vehicles in total, about 30 results per search. Branch capacities raised to 20 two-wheelers / 45 four-wheelers / 20 drivers. Search returns up to 40 results. With this much spare stock every branch is above its forecast, so the demand multiplier is 0.90 and relocation proposes no moves on the current data; both are the correct answer, not a fault.
- Picked for you: a budget is a hard line. Every car within it ranks above every car over it; over-budget cars only fill the list (cheapest first, flagged), and the page says when nothing fits.
- Branch map outline: replaced the hand-traced India outline with the official Survey of India boundary (DataMeet `india-composite` GeoJSON, CC BY 2.5 IN), simplified with Ramer-Douglas-Peucker (~3 km) to 1,295 mainland points plus the Andaman & Nicobar Islands. It shows all of Jammu & Kashmir and Ladakh as in India's official map. Sri Lanka is no longer drawn.
- Novelty features (team request for "novelty", an exception to the scope note in CLAUDE.md; they reuse the forecast and sentiment code but do not change it):
  - Relocation Deals: a planned car move (`Relocation_Plan`, Approved or Proposed, vehicle only) can go by company driver (`sp_execute_relocation`, unchanged) or be offered to customers as a one-way trip at 10-90 % off (`Relocation_Deal`; default 60 %, priced by the normal quote, rounded up to ₹10). The pickup is 09:00 IST on the planned day, drop within 24 h. `sp_take_relocation_deal` books it through `sp_create_booking` (same overlap rules) and marks the plan Executed with cost 0; a stored generated `Open_Key` + UNIQUE allows one open deal per plan and stops two customers taking one deal. Cancelling the booking reopens the deal (`trg_deal_reopen_on_cancel`); executing the move by driver withdraws it. Admins can also plan a move by hand (`POST /api/admin/relocation-plans/manual`), because with today's spare stock the optimizer proposes none.
  - Smart No: when `sp_create_booking` or driver assignment refuses a booking (overlap, car not there, service due, no driver), the 409 carries `alternatives`: the same car shifted to the nearest free slot (within 2 days), the same car without a driver, other cars of the same type, then the cheapest other type. Each comes from the normal search, so it has a real quote and the database will accept it.
  - Review complaints to service requests: each comment is split into clauses; a fixed lexicon finds the car part (AC, brakes, tyres, engine, electrical, interior, steering) and VADER scores the clause, with negation rules ("no issues with" is fine, "not cooling" is a complaint). 2 complaints about the same part of the same car since its last service (90 days at most) open a `Service_Request` (one open per car and part, generated-column UNIQUE). `sp_log_service` closes them. The dataset has no comment texts, so `python -m app.seed.demo_novelty` adds 10 sample comments (marked `demo_seed` in MongoDB) and 8 sample deals for the demo.
- Demand forecast page (team request, an exception to the scope note in CLAUDE.md): `GET /api/admin/ml/forecast` makes a new 7-day forecast when the stored one does not reach today + 6 days, because the nightly job does not run while the laptop is off and the page then showed no forecast. Only `Demand_Forecast` is refreshed; prices, rating rules and relocation still wait for the nightly job.
