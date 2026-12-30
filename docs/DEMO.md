# 10-minute demo script (core DBMS features)

> Scope: only the core DBMS features are demoed for now (see CLAUDE.md "Current scope"). The ML and
> recommendation features (forecast, relocation, dynamic pricing, rating models and rules, nightly job) are
> not part of this demo; the app still runs them with their fallbacks.

**Before the demo (once):** `make seed` (Windows: `scripts\seed.ps1`), then shortly before you present run
`make demo-reset` (Windows: `scripts\demo_reset.ps1`). It prints what you need, for example:

```
Demo scenario ready (core flow, see docs/DEMO.md):
  customer login       : demo@rental.test / Demo@1234 (no bookings yet)
  staff login          : staff_bengaluru / Staff@1234   admin login: admin / Admin@1234
  Bengaluru cars free for 8 days: MUV KA27GZ4878, Hatchback KA16FB4887; 7 drivers available
  dataset reservations freed: 3 (tagged DEMO-FREED, restored on reset)
```

- The data is the **team dataset** (20 branches in 20 cities). The demo uses **Bengaluru Central Branch**.
- The dataset has future reservations for almost every car, so demo-reset keeps 2 Bengaluru four-wheelers free
  for 8 days by cancelling their dataset reservations in that window (tagged `DEMO-FREED`). The next reset
  restores exactly those reservations and removes everything the demo customer did.
- Rehearse automatically first: `scripts/demo_reset.sh --rehearse` (Windows: `scripts\demo_reset.ps1 -Rehearse`)
  runs the steps below (9 checks) through the API, prints PASS/FAIL for each and resets again. Then start the app with
  `make dev`.
- Use two browser windows: **customer** at http://localhost:5173 and **staff/admin** at
  http://localhost:5173/admin/login (use a private window for one of them, since both share one login token).

---

## 1. Registration and login with validation (1 min)

1. Customer → **Create account**: submit with a bad email, a 5-digit phone and a short password. Each field is
   marked and the server's `422 VALIDATION_ERROR` is shown. (Pydantic validates on the server too.)
2. Log in with a wrong password (`401 BAD_CREDENTIALS`), then as `demo@rental.test` / `Demo@1234`.
3. **Profile → Edit profile**: change the name, phone or email (same rules as registration; another customer's
   email → `409 EMAIL_TAKEN`). The licence number is read-only. `make demo-reset` puts the demo profile back.

## 2. Search with a price quote (1 min)

1. Search **Bengaluru Central Branch → same branch**, four-wheeler, start **about 70 minutes from now**,
   3 hours, **with a driver**. The demo cars appear with a price and the driver who would be assigned.
2. Open **Why this price?**: the rule-based breakdown (per-km base, duration, condition, driver charge, margin
   floor). The quote is stored in MongoDB (`quote_events`) and is valid for 15 minutes.

## 3. Booking with a driver (1 min)

1. Book one of the demo cars with the demo payment (any 16 digits). The booking is **Reserved** with a driver.
2. Explain `sp_create_booking`: `SELECT … FOR UPDATE` on the vehicle row, the overlap check, driver hour limits
   (`sp_check_driver_for_trip`), all in one transaction.

## 4. Staff start and complete the trip (1.5 min)

1. Staff window: `staff_bengaluru` / `Staff@1234` → **Bookings & trips** (today's bookings are at the top) →
   **Start trip** (odometer pre-filled, `sp_start_trip`).
2. **Complete trip**: enter an end odometer, see the **price preview**, confirm. `sp_complete_trip` stores the
   distance and **final bill**, completes the booking and frees the car and driver.

## 5. Rating with a comment in MongoDB (1 min)

1. Customer → **My bookings → Past** → rate the trip (car, driver, value) with a comment.
2. Show the two stores: the scores in MySQL `Rating` (`trg_rating_only_after_completion` allows it only for a
   completed trip by the same customer) and the comment in MongoDB `rating_comments` (with its sentiment), linked
   by `Rating.Comment_Ref`.

## 6. Cancelling a booking (0.5 min)

1. Book a demo car again for a day later, then **Cancel** it in **My bookings** (`sp_cancel_booking`; free until
   the policy cut-off, then a fee).

## 7. Admin management and branch-restricted staff (2 min)

1. Admin (`admin` / `Admin@1234`): **Fleet** (edit a vehicle's condition or retire it), **Drivers** (change a
   driver's status) and **Fleet → Log service** on a car (`sp_log_service` writes a `Maintenance` row and resets
   the service clock). **Branches**: add a branch, or edit a branch's name, street, city, contact number and
   capacities; a contact number already used by another branch is refused (`409 CONTACT_TAKEN`, backed by a
   UNIQUE constraint). Adding vehicles or drivers has no screen yet: show `POST /api/admin/vehicles` and
   `POST /api/admin/drivers` in the API docs at http://localhost:8000/docs with the admin token. A branch added
   in the demo stays until the next `make seed`.
2. Staff (`staff_bengaluru`) only sees Bengaluru bookings; starting a trip of another branch through the API is
   refused with `403 WRONG_BRANCH`.

## 8. Integrity in SQL (1.5 min)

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

The SQL booking above is made for a dataset customer, so `make demo-reset` does not remove it; run `make seed`
to rebuild from scratch. Mention the concurrency test: 20 threads book the same car at once and exactly one wins
(`backend/tests/db/test_concurrency.py`, `SELECT … FOR UPDATE` in `sp_create_booking`). The views behind the
admin screens are `v_vehicle_status`, `v_branch_stock`, `v_customer_stats` and `v_driver_month_load`.

**After the demo:** `make demo-reset` removes the demo customer's bookings, ratings and comments and restores the
freed dataset reservations.

## 9. Novelty features (3 min)

Run `cd backend && .venv/Scripts/python -m app.seed.demo_novelty` once before the demo (safe to re-run).

1. **Relocation Deals.** Customer → *Deals*: cheap one-way trips, each with "Why so cheap?". Take one; it shows in
   *My bookings*. Admin → *Relocation deals*: every planned move has **Offer to customers** and **Company driver**;
   *Plan a move* creates one by hand. Cancel the customer's booking and the deal is open again (trigger).
2. **Smart No.** Get two quotes for the same car (search twice), book one, then pay for the other: the database
   refuses it (`VEHICLE_OVERLAP`) and the page lists the closest bookings it will accept.
3. **Review insights.** Admin → *Review insights*: type a review in the analyser (e.g. "no issues with the engine, but
   the AC was not cooling") to see the part-by-part reading; below, service requests opened by repeated complaints,
   with the comments as evidence. *Log service* closes one (inside `sp_log_service`).
