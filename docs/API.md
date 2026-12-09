# API reference

Base URL `http://localhost:8000`. Interactive docs with request/response schemas: **`/docs`** (OpenAPI).

Conventions:
- JSON field names in `snake_case`; datetimes are ISO 8601 UTC ending in `Z` (the UI shows Bengaluru time).
- Lists take `page` and `page_size` (max 100) and return `{items, total, page, page_size}`.
- Auth: `Authorization: Bearer <token>` (JWT, 60 minutes; claims `sub`, `role`, `branch_id` for staff).
- Every error has the same shape: `{"error": {"code": "SOME_CODE", "message": "plain English", ...}}`.

Auth column: `-` public · `C` customer · `S` branch staff (own branch only) · `A` admin.

## Endpoints

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /api/auth/register` | - | `{name, phone, email, password, licence_no, licence_expiry}` → `{token, user}` |
| `POST /api/auth/login` | - | `{email, password}` → `{token, user}` |
| `POST /api/auth/admin/login` | - | `{username, password}` → `{token, user}` |
| `GET /api/auth/me` | C/S/A | current user |
| `PATCH /api/auth/me` | C | `{name?, phone?, email?}` → updated profile. Same rules as registration (name 2–80 characters after trimming, 10-digit mobile starting 6–9, email pattern, lower-cased); another customer's email/phone → 409 `EMAIL_TAKEN` / `PHONE_TAKEN`; any other field (e.g. `licence_no`, which is read-only) → 422; nothing sent → 422 `NOTHING_TO_UPDATE` |
| `GET /api/branches` | - | the 20 branches |
| `GET /api/vehicle-types` | - | rows of `Vehicle_Type`: type, class, seats, base rate |
| `POST /api/recommendations` | C | "Picked for you": `{pickup_branch_id, start, end, est_km, people, luggage: none/light/heavy, budget?}` → up to 6 free cars for that round trip, each a normal search result plus `match` (0-100), `reasons[]`, `warnings[]`, `scores{fit, taste, price, rating}`; also `profile`, `taste_source` (model/popularity), `weights` and the model's test metrics |
| `POST /api/search` | C optional | `{vehicle_class?, vehicle_type?, min_seats, pickup_branch_id, drop_branch_id, start, end, est_km, driver_requested, min_price?, max_price?, sort}` → `{results[], lost_reason, loyalty_rate}`; each result has `price`, `price_breakdown`, `explanation`, `expected_value_score`, `quote_ref` (valid 15 min) |
| `GET /api/quotes/{quote_ref}` | C | stored quote with request and breakdown |
| `POST /api/bookings` | C | `{quote_ref, vehicle_id, driver_requested, accepted_price?}` → booking (201) |
| `GET /api/bookings` · `GET /api/bookings/{id}` | C | my bookings with trip, driver, rating status, cancel-fee preview |
| `POST /api/bookings/{id}/cancel` | C | `sp_cancel_booking`; returns `cancellation_fee` |
| `POST /api/bookings/{id}/return` | C | `sp_request_return`: customer says the car is back (sets `Trip.Return_Requested_At`); staff still complete the trip |
| `POST /api/ratings` | C | `{trip_id, car_score, driver_score?, value_score, comment?}`: comment → MongoDB, scores → MySQL, then rating rules |
| `GET /api/me/stats` | C | previous trips, loyalty discount, next tier |
| `GET /api/admin/bookings` | S/A | filters `branch_id, status, from, to` (staff: own branch) |
| `POST /api/admin/trips/{id}/start` | S/A | `{odometer}` → `sp_start_trip` |
| `GET /api/admin/trips/{id}/price-preview?end_odometer=` | S/A | final price before completing |
| `POST /api/admin/trips/{id}/complete` | S/A | `{end_odometer, drop_branch_id}` → `sp_complete_trip` + rating rules |
| `GET/POST /api/admin/vehicles` · `PATCH /api/admin/vehicles/{id}` | A | list (filters `branch_id, type, status, flagged, q`), create, update (`status='Retired'` is permanent; no DELETE) |
| `GET/POST /api/admin/drivers` · `PATCH /api/admin/drivers/{id}` | A | list with trips/hours this month and scores, create (`phone` and `licence_no` use the customer rules; licence upper-cased), update or suspend |
| `GET /api/admin/branches` | A | branches with stock and driver counts |
| `POST /api/admin/branches` | A | `{branch_name, city, address, contact_no, latitude, longitude, capacity_twowheeler=12, capacity_fourwheeler=30, capacity_driver=15}` → branch (201). `address` is the street only. Duplicate name → 409 `BRANCH_EXISTS`, duplicate contact → 409 `CONTACT_TAKEN` |
| `PATCH /api/admin/branches/{id}` | A | any of `{branch_name, city, address, contact_no, capacity_twowheeler, capacity_fourwheeler, capacity_driver}` (location is fixed once created); same 409s; unknown id → 422 `BRANCH_NOT_FOUND` |
| `GET/POST /api/admin/maintenance` | S/A | list, log a service (`sp_log_service`) |
| `GET /api/admin/flags` · `PATCH /api/admin/flags/{id}` | A | open flags; `{status: Resolved|Dismissed}` |
| `GET /api/admin/audit` | A | recent audit log (MongoDB) |
| `GET /api/admin/relocation-plans` | A | plans + last optimizer summary |
| `POST /api/admin/relocation-plans/generate` | A | run the optimizer (`{days?}`) |
| `POST /api/admin/relocation-plans/{id}/approve` · `/reject` · `/execute` | A | workflow; execute calls `sp_execute_relocation` |
| `GET /api/admin/ml/forecast` | A | 7-day forecast, last 28 days of actuals, metrics |
| `GET /api/admin/ml/runs` | A | model runs, model status, scheduler status |
| `POST /api/admin/ml/retrain` | A | train all models now |
| `GET /api/admin/ml/price-explain` | A | `vehicle_id, start, end, est_km, drop_branch_id?, driver_requested?` → candidate multipliers with probability and expected profit |
| `GET /api/admin/reports/kpi` · `/supply-demand` · `/ratings` | A | dashboards (`from`, `to`, `branch_id`) |
| `POST /api/admin/jobs/nightly` | A | run the nightly job now (7 steps) |
| `GET /api/health` | - | MySQL, MongoDB, model files, scheduler |

## Error codes

Database rules (raised by `SIGNAL SQLSTATE '45000'` in procedures and triggers) and their HTTP status:

| Code | HTTP | Raised by |
|---|---|---|
| `VEHICLE_OVERLAP` | 409 | `trg_booking_no_overlap_*`, or the UNIQUE(Vehicle_ID, Start_Date) key in `sp_create_booking` |
| `VEHICLE_NOT_AVAILABLE` | 409 | `sp_create_booking`, `sp_start_trip`, `sp_execute_relocation` |
| `VEHICLE_NOT_AT_PICKUP` | 409 | `sp_create_booking` (`fn_vehicle_branch_at`), `sp_start_trip` |
| `VEHICLE_RETIRED` | 409 | `trg_vehicle_status_guard`, `sp_log_service` |
| `VEHICLE_HAS_BOOKINGS` / `VEHICLE_NOT_AT_SOURCE` | 409 | `sp_execute_relocation` |
| `DRIVER_NOT_ACTIVE` / `DRIVER_OVERLAP` / `DRIVER_MONTH_LIMIT` / `DRIVER_HOURS_LIMIT` | 409 | `trg_trip_driver_checks_*` |
| `DRIVER_NOT_AT_PICKUP` / `DRIVER_NOT_AVAILABLE` / `DRIVER_HAS_TRIPS` | 409 | `sp_create_booking`, `sp_execute_relocation` |
| `LICENCE_EXPIRED` / `START_IN_PAST` / `SERVICE_DUE` | 422 | `sp_create_booking` |
| `TRIP_NOT_SCHEDULED` / `TOO_EARLY_TO_START` / `TRIP_NOT_IN_PROGRESS` | 409 | `sp_start_trip`, `sp_complete_trip` |
| `ODOMETER_MISMATCH` / `ODOMETER_INVALID` | 422 | `sp_start_trip` (±5 km), `sp_complete_trip`, `sp_log_service` |
| `WRONG_BRANCH` | 403 | `sp_start_trip` and the API's staff checks |
| `NOT_OWNER` / `NOT_CANCELLABLE` | 403 / 409 | `sp_cancel_booking` |
| `RETURN_ALREADY_REQUESTED` | 409 | `sp_request_return` |
| `RATING_NOT_ALLOWED` | 409 | `trg_rating_only_after_completion` |
| `PLAN_NOT_APPROVED` | 409 | `sp_execute_relocation` |

API-level codes: `VALIDATION_ERROR` (422, with `fields`), `NOT_AUTHENTICATED` / `INVALID_TOKEN` /
`TOKEN_EXPIRED` / `BAD_CREDENTIALS` (401), `FORBIDDEN` (403), `START_TOO_SOON`, `END_BEFORE_START`,
`TOO_LONG`, `BRANCH_NOT_FOUND` (422), `QUOTE_EXPIRED`, `QUOTE_USED`, `PRICE_CHANGED` (409, with
`old_price`, `new_price`), `NO_DRIVER_AVAILABLE` (409), `QUOTE_NOT_FOUND` (404), `QUOTE_MISMATCH` (422),
`QUOTE_NOT_YOURS` (403), `ALREADY_RATED` (409), `DRIVER_SCORE_REQUIRED` (422), `EMAIL_TAKEN` /
`PHONE_TAKEN` / `LICENCE_TAKEN` / `ALREADY_REGISTERED` (409), `BRANCH_EXISTS` / `CONTACT_TAKEN` (409),
`NOTHING_TO_UPDATE` (422), `NOT_FOUND` (404), `INTERNAL_ERROR` (500).

## Input rules (browser, API and MySQL)

The browser (zod, `frontend/src/lib/validation.ts`) and the API (pydantic, `backend/app/schemas/api.py`) use the
same rules; `shared/validation-cases.json` is run against both by the tests. MySQL repeats the formats with CHECK
constraints where the stored data allows it.

| Field | Rule (after trimming) | MySQL |
|---|---|---|
| email | lower-cased, at most 120 characters, `^[^@\s]+@[^@\s]+\.[^@\s]+$` | `ck_customer_email` |
| customer phone | spaces removed, `^[6-9]\d{9}$` | `ck_customer_phone` accepts that form **or** `+91` followed by 10 digits (how the dataset stores phones) |
| driver phone | spaces removed, `^[6-9]\d{9}$` | `ck_driver_phone` (NULL allowed: imported drivers have none) |
| licence (customer and driver) | spaces removed, upper-cased, `^[A-Z]{2}[0-9A-Z-]{6,16}$` | `ck_customer_licence`, `ck_driver_licence` |
| branch contact | spaces removed, `^\+?[0-9][0-9-]{5,13}$` | UNIQUE `uq_branch_contact` |
| names, city, street | inner spaces collapsed; name 2–80, branch name 3–60, city 2–40, street 3–200 characters | NOT NULL |

## Example: search → book

```bash
curl -s -X POST localhost:8000/api/search -H "Content-Type: application/json" -d '{"vehicle_class":"FourWheeler","pickup_branch_id":1001,"drop_branch_id":1001,"start":"2026-12-05T04:30:00Z","end":"2026-12-06T04:30:00Z","est_km":150}'
```

Then `POST /api/bookings` with the `quote_ref` and `vehicle_id` of a result, using a customer token. If the
answer is `409 PRICE_CHANGED`, show `new_price` to the customer and repeat the call with
`"accepted_price": <new_price>`.
