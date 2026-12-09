# Viva: likely questions and short answers

Each answer points to the file where you can show it.

## Database design

**1. Why a hybrid MySQL + MongoDB design?**
MySQL holds data that must be consistent and related: bookings, trips, vehicles, money. It gives us keys,
constraints, transactions and joins. MongoDB holds append-only data whose shape varies or grows: free-text
comments with sentiment, every quote shown (its breakdown changes as pricing evolves), lost demand, audit
logs with arbitrary before/after values, and nested ML metrics. MySQL is the source of truth: if Mongo is
down the app still works in degraded mode. *(docs/ER.md, `app/db/mongo.py`)*

**2. Why normalize to BCNF?**
To remove update, insertion and deletion anomalies. In BCNF every determinant is a candidate key, so each
fact is stored once. Example: a branch address lives only in Branch, not in every booking. *(docs/NORMALIZATION.md)*

**3. Show a normal-form violation you fixed.**
In the team dataset VEHICLE stored `Seating_Cap`, but `Type → Seating_Cap` (every Sedan has 5 seats): a
transitive dependency `Vehicle_ID → Type → Seating_Cap`, so the table was not in 3NF ("Sedan = 5 seats" was
stored 102 times). Seats moved to `Vehicle_Type(Type PK, Seating_Cap, …)`. The second fix: `BRANCH.Address`
repeated the city (1NF, non-atomic), so it now holds only the street. *(docs/NORMALIZATION.md)*

**4. What are the candidate keys of Booking?**
`Booking_ID` (surrogate) and `(Vehicle_ID, Start_Date)` (enforced by `UNIQUE`): one car cannot start two
bookings at the same moment.

**5. Why are age, km-to-service and previous trips not stored?**
They are derived. Age changes every year, days-to-service every day, previous trips after every trip.
Stored copies would go stale and duplicate facts. Views compute them when read: `v_vehicle_status`,
`v_customer_stats`, `v_driver_month_load`. *(db/views.sql)*

**6. Difference between a view and a table?**
A table stores rows. A (non-materialized) view stores only a query that runs when you select from it, so its
result is always current. We use views for derived values and for the monthly profit report.

**7. Which constraints did you use?**
PRIMARY KEY on every table, FOREIGN KEY with `ON DELETE RESTRICT` (never cascade-delete history), UNIQUE
(email, phone, licence, reg no, `(Vehicle_ID, Start_Date)`, one rating per trip), CHECK (`End_Date > Start_Date`,
scores 1–5, capacities ≥ 0, a relocation plan has exactly one of vehicle/driver, from ≠ to). *(db/schema.sql)*

**8. How do you guarantee only one open flag of a type per entity?**
A generated column `Open_Key` that is non-NULL only while the flag is Open, plus a UNIQUE index on it.
MySQL allows many NULLs in a UNIQUE index, so closed flags never clash. *(db/schema.sql, Entity_Flag)*

**9. Which indexes did you add and why?**
`Booking(Vehicle_ID, Start_Date, End_Date)` for the overlap check, `Booking(Customer_ID, Status)` for "my
bookings", `Booking(Pickup_Branch_ID, Start_Date)` for branch lists and demand, `Vehicle(Branch_ID, Status)`
for search, and indexes for trips by driver, ratings by customer, maintenance by vehicle, plans by status and
flags by entity. Q11 in `db/queries_for_viva.sql` runs `EXPLAIN` on the overlap check.

## Procedures, triggers, transactions

**10. What is a trigger? Which ones did you write?**
Code the database runs automatically before or after a row change, whatever program made the change.
`trg_booking_no_overlap_ins/_upd` (no overlapping live bookings), `trg_trip_driver_checks_ins/_upd`
(driver active, no overlap, monthly trip and hour caps), `trg_rating_only_after_completion` and
`trg_vehicle_status_guard` (retirement is permanent). *(db/triggers.sql)*

**11. Why put rules in triggers instead of only in Python?**
Data can also come from the seed script, a SQL console or a future second app. Triggers make the rule hold
for all of them. The Python code checks the same rules earlier only to give nicer messages.

**12. How does locking prevent double booking?**
`sp_create_booking` starts a transaction and runs `SELECT … FROM Vehicle WHERE Vehicle_ID = ? FOR UPDATE`
first. A second customer booking the same car waits on that row lock. When it continues, the first booking
is committed, so the overlap trigger refuses it (`VEHICLE_OVERLAP`). The concurrency test fires 20 threads
and exactly one wins. *(db/routines.sql, backend/tests/db/test_concurrency.py)*

**13. What does a stored procedure do in a transaction here?**
For example `sp_complete_trip` updates Trip, Booking, Vehicle (mileage, branch), Driver, the customer's
loyalty flag and possibly a service flag. All of it commits together or not at all
(`DECLARE EXIT HANDLER FOR SQLEXCEPTION … ROLLBACK; RESIGNAL`).

**14. How do errors from the database reach the user?**
`SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'SERVICE_DUE'` → MySQL error 1644 → `DbRuleError` in Python →
HTTP 409/422 with `{"error": {"code", "message"}}` → a toast in the UI. *(app/errors.py)*

**15. What does `fn_vehicle_branch_at` do, and what did you change?**
It answers "where will this car be at time t?": the drop branch of its latest live booking ending before t,
otherwise its current branch. The spec's version also read completed bookings, which ignored a later
relocation; we use live bookings only, because completed trips already update `Vehicle.Branch_ID`. There is a
regression test. *(db/routines.sql, docs/DECISIONS.md)*

**16. How do you stop a one-way trip from stranding a later customer?**
Search and `sp_create_booking` require that the car's next booking (if any) starts at this trip's drop branch,
or at/after 18:00 the day after the trip ends (`fn_return_ready_by`). In that case the booking inserts an
Approved return `Relocation_Plan`, and the quote already counts that move's cost (road km × (running cost +
driver travel)), so the price always covers it.

**17. Show a correlated subquery / window function / CTE.**
`db/queries_for_viva.sql`: Q4 correlated subquery, Q6 `RANK() OVER (PARTITION BY branch)`, Q7 CTE, Q8
recursive CTE, Q18 `LAG`. All 20 queries are run by `tests/db/test_viva_queries.py`.

## Pricing and ML

**18. How is a price computed?**
Base = km rate × billed km (at least 80 km/day) → duration factor → condition, age, rating and one-way
factors → × demand multiplier → minus loyalty → plus driver charge → never below cost / 0.88 → rounded up
to ₹10. For a one-way trip the cost includes driving the car back, so long one-way trips hit that floor. A test re-does a worked example by hand. *(app/services/pricing_core.py, tests/unit/test_pricing.py)*

**19. What is the "profit model"?**
A logistic regression predicts P(book) from the price ratio and context. For each candidate multiplier we
compute P(book) × (price − cost) and choose the maximum. `/admin/pricing` shows the table.

**20. How do you guarantee a minimum margin?**
`price_floor = cost / (1 − TARGET_MARGIN_FLOOR)` is applied inside every candidate price, so the optimizer
cannot pick a price below it. Unit-tested for many multipliers and per-km prices.

**21. How is demand forecast?**
Gradient boosting with a Poisson loss on calendar features, holidays and lags, one model per vehicle class,
compared with "same weekday last week" on the last 8 weeks. *(docs/ML.md §1)*

**22. Why add lost demand to the forecast target?**
Otherwise days with no free cars look like low-demand days, and the model learns to under-stock exactly
where we run out.

**23. How do you avoid data leakage in time-series models?**
Time-based splits only, and every lag or rolling feature uses `shift(1)` so a day never sees itself or the
future. Rating features use previous ratings only.

**24. How is relocation optimized?**
An integer program per class and day: minimise move cost + ₹5,000 per unmet booking, subject to meeting
demand, never stripping a source below its own demand, and never exceeding capacity. Solved with
`scipy.optimize.milp`, with a greedy fallback. *(app/ml/relocation.py)*

**25. Why integer and not plain linear programming?**
You cannot move half a car. With integrality the solver returns whole moves that we can turn into
concrete vehicles.

**26. What happens if a model file is missing?**
Forecast → seasonal-naive mean; pricing → the rule multiplier from `Price_Factor`; ratings → recent
averages or 3.5. `/api/health` reports which models are loaded. Tests delete the models and check this.

**27. What do the rating rules do?**
Last 10 ratings, at least 5: a low car score sends the car to Maintenance; still bad after a service →
retirement review; low value-for-money → price multiplier −5% (floor 0.85); a low driver score → priority
halved; very low over 10 ratings → termination review. Every change is audited. *(app/services/rating_rules.py)*

**28. How is sentiment computed?**
VADER (a rule-based lexicon model) gives each comment a compound score from −1 to +1. The mean of a
vehicle's last 10 comments is a rating-model feature.

**29. Why are your ML metrics only as good as the baselines?**
The team dataset is synthetic and random: bookings and ratings were drawn without patterns, so there is
nothing for a model to learn beyond the average. We report that honestly (docs/ML.md): the two-wheeler
forecast falls back to the baseline, the conversion model is skipped (the dataset has no record of prices
shown to customers who did not book), and the rating models match the global mean. The tests show the same
code does learn when a signal exists (generated quotes with a known price curve). Branch coordinates are
approximate city centres and the cost numbers are assumptions.

**30. Why time-based instead of random splits?**
In deployment we predict the future from the past. A random split would let the model see later days while
predicting earlier ones, which inflates the metrics.

## Application

**31. How is authentication done?**
bcrypt password hashes, JWT tokens (60 minutes) with `role` and `branch_id`; FastAPI dependencies check the
role on every route, and staff can only touch their own branch (`WRONG_BRANCH`). *(app/security.py)*

**32. How are time zones handled?**
Everything is stored in UTC (the MySQL server and every session are set to `+00:00`); the API sends ISO
times ending in `Z`; the UI shows Asia/Kolkata. *(app/util.py, frontend/src/lib/format.ts)*

**33. How do you prevent SQL injection?**
Every query uses bound parameters (`:name` with SQLAlchemy `text()`); no user value is pasted into SQL.
The only dynamic column names come from fixed whitelists in the code.

**34. What if two customers get a quote for the same car?**
Both can get quotes, but only one booking succeeds (row lock + overlap trigger). The other gets
`VEHICLE_OVERLAP` and the UI asks them to pick another car. A quote is valid 15 minutes, and booking
re-prices it: if the price moved more than 2% the customer must confirm (`PRICE_CHANGED`).

**35. How did you test the system?**
121 backend tests (every trigger and procedure error code, the concurrency test, pricing worked by hand, rules,
API flows, ML training and fallbacks, MILP constraints), 16 frontend unit tests, one Playwright browser test
of the whole customer journey, an automatic rehearsal of the demo, and `scripts/verify_all` to run it all.
