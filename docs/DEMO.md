# 10-minute demo script

**Before the demo (once):** `make seed`, then shortly before you present run `make demo-reset`
(Windows: `scripts\demo_reset.ps1`). It prints the names you need, for example:

```
Demo scenario ready (see docs/DEMO.md):
  demo day (stock-out, busy prices) : 2026-11-21   quiet day: 2026-11-24
  customer login                    : demo@rental.test / Demo@1234 (2 completed trips, 0% loyalty)
  bad sedan at Indiranagar          : KA53KK1846 (trips to rate: [...])
  Airport four-wheelers free        : Sedan #83, Sedan #85 (14 others already reserved)
  over-priced hatchback             : KA05AW3927 (multiplier reset to 1.000)
  poor driver                       : Udarsh Mall at Indiranagar, priority 0.50
```

- The **demo day is tomorrow** (the relocation planner looks 2 days ahead), so it is not always a Saturday.
  The quiet day is 3 days later.
- Rehearse automatically first: `scripts/demo_reset.sh --rehearse` runs all 7 steps through the API,
  prints PASS/FAIL for each and resets again. Then start the app with `make dev`.
- Open two browser windows: **customer** at http://localhost:5173 and **admin** at
  http://localhost:5173/admin/login (use a private window for one of them, since both share one login token).

---

## 1. Stock-out and relocation (2 min)

1. Customer (not logged in is fine): search **Kempegowda Airport → same branch**, type *Any*, on the
   **demo day 10:00–18:00**. Only **2 sedans** appear.
2. Admin → **Relocation** → **Generate plan**. Point at the cards: *Unmet bookings before 10 → after 0*,
   the cost of the moves and the estimated value. Show the bar chart (Airport needs 9, has 2) and read
   one **reason**: "Kempegowda Airport expects 9 four-wheeler bookings … Majestic has … spare".
3. **Approve** and **Execute** the Majestic → Airport moves (each execute calls `sp_execute_relocation`).
4. Repeat the customer search: now **9 vehicles**. Explain: MILP with `scipy.optimize.milp`, constraints
   "never strip a branch below its own demand" and "never above capacity" (docs/ML.md §2).

## 2. Dynamic price (1.5 min)

1. Customer search at the Airport on the **quiet day**, then the same search on the **demo day**. The same
   car costs more on the demo day (e.g. ₹1,020 vs ₹1,470).
2. Open **Why this price?**: "Price is 30% higher because Kempegowda Airport is expected to be busy…",
   with the multiplier line ×1.30 and the breakdown.
3. Admin → **Price explain**: choose the same car and the demo day. The table lists each candidate
   multiplier with its price, P(book) and expected profit, with the chosen row highlighted.
   Point out the margin floor (cost / 0.88).

## 3. Loyalty (1.5 min)

1. Log in as `demo@rental.test` / `Demo@1234` → **Profile**: 2 completed trips, 0%, "1 more trip to unlock 3%".
2. Search **Indiranagar**, start **about 70 minutes from now**, 3 hours; book any car (demo payment, any
   16 digits).
3. Admin window: log in as `staff_indiranagar` / `Staff@1234` → **Bookings & trips** → **Start trip**
   (odometer is pre-filled), then **Complete trip** (shows the price preview).
4. Customer: search again. A green banner shows *"returning-customer discount of 3%"*, and the breakdown
   has the loyalty line.

## 4. Bad vehicle (1.5 min)

1. Customer → **My bookings → Past**: two trips in the bad sedan wait for a rating.
2. Rate the first: car **1 star** → still in service (the last-10 average is still ≥ 3.0). Rate the second:
   car **1 star** → the last 10 are now the 8 earlier scores (average 3.25) plus 1 + 1 = 28 / 10 = **2.8 < 3.0**.
3. Admin → **Ratings & flags**: new **NeedsService** flag; **Fleet**: the sedan is in **Maintenance** and
   its condition dropped one step; a customer sedan search at Indiranagar no longer shows it.
4. **Fleet → Log service** on that car → it is **Available** again and the flag is **Resolved**
   (`sp_log_service`).

## 5. Over-priced vehicle (1 min)

1. Admin → **ML models → Run nightly job** (step 1 runs the rating rules for every car and driver).
2. **Fleet**, search the hatchback's registration: its price multiplier is now **×0.95** ("value cut") and
   **Ratings & flags** shows a **PriceReduction** flag ("Value score … over … ratings: 1.000 → 0.950").
3. Run the job again: **no further cut**, because no new ratings arrived since the cut. Any price is still
   bounded by the margin floor of the pricing engine.

## 6. Driver (1 min)

1. Admin → **Drivers**: the poor driver (printed by demo-reset) has **priority 0.50** and a ReducedTrips flag.
2. Customer: search Indiranagar four-wheelers **with a driver**. A different driver is named on the results
   (driver choice = priority weight × predicted score, minimum-trip bonus and load; written to the audit log).

## 7. Integrity in SQL (1.5 min)

Open a MySQL console:

```bash
docker exec -it vr_mysql mysql -urental -prentalpass vehicle_rental
```

```sql
-- double booking: the second call fails
SET @s = UTC_TIMESTAMP() + INTERVAL 3 DAY, @e = @s + INTERVAL 6 HOUR;
CALL sp_create_booking(1, 1, fn_vehicle_branch_at(1, @s), fn_vehicle_branch_at(1, @s), @s, @e, 50, 0, NULL, 900, NULL, @id);
CALL sp_create_booking(2, 1, fn_vehicle_branch_at(1, @s), fn_vehicle_branch_at(1, @s), @s, @e, 50, 0, NULL, 900, NULL, @id);
-- ERROR 1644 (45000): VEHICLE_OVERLAP

-- rating a trip that is not completed
INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score)
SELECT t.Trip_ID, b.Customer_ID, 5, 5 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
 WHERE t.Status = 'Scheduled' LIMIT 1;
-- ERROR 1644 (45000): RATING_NOT_ALLOWED
```

(If vehicle 1 happens to be busy at that time, the first call already fails with `VEHICLE_OVERLAP` or
`SERVICE_DUE`; then use another `Vehicle_ID`.) Mention the concurrency test: 20 threads book the same car
at once, exactly one wins (`backend/tests/db/test_concurrency.py`, `SELECT … FOR UPDATE` in
`sp_create_booking`).

**After the demo:** `make demo-reset` puts everything back.
