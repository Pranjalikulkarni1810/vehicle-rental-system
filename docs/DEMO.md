# 10-minute demo script

**Before the demo (once):** `make seed` (Windows: `scripts\seed.ps1`), then shortly before you present run
`make demo-reset` (Windows: `scripts\demo_reset.ps1`). It prints the names you need, for example:

```
Demo scenario ready (see docs/DEMO.md):
  demo day (stock-out, busy prices) : 2026-11-26   quiet day: 2026-11-29
  customer login                    : demo@rental.test / Demo@1234 (2 completed trips, 0% loyalty)
  bad sedan in Bengaluru            : KA06HY6180
  Mumbai four-wheelers free         : Sedan #30048, Sedan #30208 (11 others already reserved); Pune has 10 free
  over-priced hatchback             : KA16FB4887 (multiplier reset to 1.000)
  poor driver                       : Sai Iyer at Bengaluru Central Branch, priority 0.50
```

- The data is the **team dataset** (20 branches in 20 cities). The demo uses three of them:
  **Mumbai** (stock-out), **Pune** (spare cars, 156 km away) and **Bengaluru** (customer, staff, ratings).
- The **demo day is tomorrow** (the relocation planner looks 2 days ahead). The quiet day is 3 days later.
- The dataset's ratings are random, so there is no naturally "bad" car or driver. demo-reset adds a few
  demo ratings (tagged `DEMO-SCENARIO`, removed again on the next reset) to show the rules.
  It also cancels the dataset reservations of the demo cars during the demo window (tagged `DEMO-FREED`);
  the next reset restores exactly those reservations.
- Rehearse automatically first: `scripts/demo_reset.sh --rehearse` (Windows: `scripts\demo_reset.ps1 -Rehearse`)
  runs all 7 steps through the API, prints PASS/FAIL for each and resets again. Then start the app with `make dev`.
- Use two browser windows: **customer** at http://localhost:5173 and **admin** at
  http://localhost:5173/admin/login (use a private window for one of them, since both share one login token).

---

## 1. Stock-out and relocation (2 min)

1. Customer (not logged in is fine): search **Mumbai Central Branch → same branch**, type *Any*, on the
   **demo day 10:00–18:00**. Only **2 sedans** appear (the other cars are already reserved).
2. Admin → **Relocation** → **Generate plan**. Show the four-wheeler moves **Pune → Mumbai** and read a reason:
   "Mumbai Central Branch expects 9 four-wheeler bookings on … but has 2 free; Pune Central Branch has 8 spare".
   The bar chart shows Mumbai's supply against its need.
3. **Approve** and **Execute** the Pune → Mumbai moves (each Execute calls `sp_execute_relocation`).
   Every car in the dataset already has a later booking at Pune, so each car is **lent**. The procedure
   automatically adds an approved **return move** for the day before that booking (it appears in the table).
4. Repeat the customer search: now **6 cars**. Explain: integer program with `scipy.optimize.milp`,
   "never strip a branch below its own demand", "never above capacity", and a car is only lent if its next
   booking is at least 3 days away (docs/ML.md §2).

## 2. Dynamic price (1.5 min)

1. Customer: search Mumbai four-wheelers on the **quiet day**, then on the **demo day**. The same car costs
   about 55% more on the demo day (e.g. ₹3,240 vs ₹5,040).
2. Open **Why this price?**: "Price is 40% higher because Mumbai Central Branch is expected to be busy…",
   with the ×1.40 line and the full breakdown.
3. Admin → **Price explain**: choose the same car and the demo day. Point out the margin floor (cost ÷ 0.88).
   The dataset has no shown-price history, so the booking-probability model is not trained and the table
   shows the rule multiplier only; mention that the model trains once customers have searched in the app.

## 3. Loyalty (1.5 min)

1. Log in as `demo@rental.test` / `Demo@1234` → **Profile**: 2 completed trips, 0%, "1 more trip to unlock 3%".
2. Search **Bengaluru Central Branch**, start **about 70 minutes from now**, 3 hours; book a car (not the
   demo sedan) with the demo payment (any 16 digits).
3. Admin window: log in as `staff_bengaluru` / `Staff@1234` → **Bookings & trips** (today's bookings are at
   the top) → **Start trip** (odometer pre-filled) → **Complete trip** (shows the price preview).
4. Customer: search again. A green banner shows *"returning-customer discount of 3%"*.

## 4. Bad vehicle (1.5 min)

1. Customer → **My bookings → Past**: two trips in the demo sedan wait for a rating.
2. Rate the first: car **1 star** → still in service. Rate the second: car **1 star** → the last 10 car scores
   are now 3.25 × 8 + 1 + 1 = 28 / 10 = **2.8 < 3.0**.
3. Admin → **Ratings & flags**: new **NeedsService** flag; **Fleet**: the sedan is in **Maintenance**; a sedan
   search in Bengaluru no longer shows it.
4. **Fleet → Log service** on that car → **Available** again, flag **Resolved** (`sp_log_service`).

## 5. Over-priced vehicle (1 min)

1. Admin → **ML models → Run nightly job** (step 1 runs the rating rules for every car and driver).
2. **Fleet**, search the hatchback's registration: its price multiplier is now **×0.95** ("value cut") and
   **Ratings & flags** shows a **PriceReduction** flag.
3. Run the job again: **no further cut** (no new ratings since the cut).

## 6. Driver (1 min)

1. Admin → **Drivers**, branch Bengaluru: the demo driver has **priority 0.50** and a ReducedTrips flag.
2. Customer: search Bengaluru four-wheelers **with a driver**. Another driver is named on the results.

## 7. Integrity in SQL (1.5 min)

```bash
docker exec -it vr_mysql mysql -urental -prentalpass vehicle_rental
```

```sql
-- double booking: pick a car that is free in the window, book it, then try the same booking again
SET @s = TIMESTAMP(UTC_DATE() + INTERVAL 3 DAY, '04:00:00');
SET @e = @s + INTERVAL 6 HOUR;
SELECT v.Vehicle_ID, fn_vehicle_branch_at(v.Vehicle_ID, @s) INTO @v, @b FROM v_vehicle_status v
 WHERE v.Status = 'Available' AND v.KMs_To_Service > 200
   AND NOT EXISTS (SELECT 1 FROM Booking k WHERE k.Vehicle_ID = v.Vehicle_ID AND k.Status IN ('Reserved','Active')
                   AND k.Start_Date < @e AND k.End_Date > @s)
 ORDER BY v.Vehicle_ID LIMIT 1;
CALL sp_create_booking(20001, @v, @b, @b, @s, @e, 50, 0, NULL, 2000, NULL, @id);   -- succeeds
CALL sp_create_booking(20002, @v, @b, @b, @s, @e, 50, 0, NULL, 2000, NULL, @id);   -- same car, same time
-- ERROR 1644 (45000): VEHICLE_OVERLAP

-- rating a trip that is not completed
INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score)
SELECT t.Trip_ID, b.Customer_ID, 5, 5 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
 WHERE t.Status = 'Scheduled' LIMIT 1;
-- ERROR 1644 (45000): RATING_NOT_ALLOWED
```

(Tested on the dataset: the first call succeeds, the second is refused.) Mention the concurrency test: 20 threads book the same car at once and exactly one wins
(`backend/tests/db/test_concurrency.py`, `SELECT … FOR UPDATE` in `sp_create_booking`).

**After the demo:** `make demo-reset` puts everything back (bookings, ratings, flags, executed moves).
