# The smart layer: four models

> **Everything here is trained and tested on SYNTHETIC data from our own simulator**
> (`backend/app/seed/generate.py`). The metrics show how well each method recovers patterns that **we put
> into the simulator**: weekday/holiday demand, the logistic booking curve, latent vehicle and driver
> quality. They say nothing about real-world accuracy. The admin UI repeats this on every page.

Train everything and print the metrics table: `python -m app.ml.train --all` (in `backend/`).
Artifacts: `models/<name>/<version>.joblib` + `models/<name>/latest.json`; each training also writes one
`ML_Model_Run` row (MySQL) and one `ml_run_logs` document (MongoDB). Every random seed is fixed (42).
Splits are always **by time** (older rows train, newer rows test), never random.

## Metrics on the full seed (seed 42, 18 months, ≈19,000 bookings)

| Model | Metric (time-based test split) | Model | Baseline |
|---|---|---|---|
| Forecast, two-wheelers | MAE requests/day (last 8 weeks) | 1.38 | 1.82 (same weekday last week) |
| | WAPE | 52.0 % | 68.5 % |
| Forecast, four-wheelers | MAE | 1.81 | 2.27 |
| | WAPE | 45.1 % | 56.6 % |
| Conversion (booking probability) | ROC-AUC (newest 20 % of quotes) | 0.853 | 0.5 = random |
| | log-loss | 0.361 | |
| Rating: car score | MAE (newest 20 % of ratings) | 0.519 | 0.583 (global mean) |
| Rating: driver score | MAE | 0.543 | 0.614 |
| Rating: value score | MAE | 0.513 | 0.882 |

Training all three takes about 10 seconds on a laptop. The relocation optimizer has no training; it is
solved each time.

## 1. Demand forecast (`app/ml/forecast.py`)

- **Target:** requests per day, branch and class = bookings starting that day (completed, cancelled or
  active) **plus `lost_demand` events** from MongoDB. Without lost demand, a day with no free cars would
  look like a day nobody wanted cars, and the model would learn to under-forecast exactly where stock is short.
- **Features:** branch (categorical), day of week, month, day of month, Karnataka/India holiday flag, days to
  the next holiday, Diwali week, lags 1/7/14, rolling means 7 and 28, trend index.
- **Leakage guard:** all lags and rolling means are computed with `shift(1)` first, so day *d* only sees days
  before *d*.
- **Model:** `HistGradientBoostingRegressor(loss="poisson")`, one per class. Poisson because counts are
  small non-negative integers.
- **Evaluation:** train on everything except the last 8 weeks; test on those 8 weeks against "same weekday
  last week". If the model is not better on WAPE it is saved but marked `use_baseline = true`, and the
  seasonal-naive rule is used instead. On our data the model wins for both classes.
- **Honest caveat:** the test is one-day-ahead (lags are real past values). The live 7-day forecast is
  recursive (later days use earlier predictions), so days 2–7 are less accurate than the test metric.
- **Output:** `Demand_Forecast` rows for today … today+6, then the nightly job turns them into
  `Price_Factor` rows with the utilization rule `U = forecast × 1.15 / free stock`
  (<0.5 → 0.90, 0.5–0.8 → 1.00, 0.8–1.0 → 1.15, 1.0–1.3 → 1.30, >1.3 → 1.40).
- **Fallback:** no model file → mean of the same weekday over the last 4 weeks.

## 2. Relocation optimizer (`app/ml/relocation.py`)

An integer program per class (two-wheelers, four-wheelers, drivers) and per day of the next 2 days. Days are
solved in order, and the moves of day 1 are applied before day 2 is solved.

```
minimise   Σ cost[i,j]·x[i,j]  +  1500 · Σ u[j]
subject to S[j] + Σ_i x[i,j] − Σ_l x[j,l] + u[j] ≥ Dm[j]        meet demand or pay the penalty
           Σ_l x[i,l] ≤ max(0, S[i] − Dm[i])                    never strip a branch below its own demand
           Σ_i x[i,j] − Σ_l x[j,l] ≤ max(0, Cap[j] − T[j])      never fill a branch above capacity
           x[i,i] = 0,   x, u ≥ 0 and integer
```

- `S` = free units at 06:00 (vehicles: Available, at that branch by `fn_vehicle_branch_at`, no booking that
  day; drivers: active, under the monthly caps, at that branch by `fn_driver_branch_at`).
- `Dm` = ⌈forecast × 1.15⌉ (drivers: four-wheeler forecast × branch driver-request share × 1.2).
- `cost` = road km × class-average running cost per km + hours × hourly wage of the person who drives it
  (drivers: road km × ₹6 + hours × hourly wage). Empty trips are paid by the company.
- Solved with `scipy.optimize.milp` (HiGHS). If it fails: greedy fallback (largest deficit first, nearest
  surplus first).
- Moves are turned into concrete cars/drivers: physically at the source now, free all day, no later bookings,
  not already in a plan, enough km before service. Each becomes a `Relocation_Plan` row with a reason
  such as *"Kempegowda Airport expects 9 four-wheeler bookings on 21 Nov but has 2 free; Majestic has 13 spare"*.
- Summary: `unmet_before`, `unmet_after`, `total_cost`, `estimated_value = (unmet_before − unmet_after) × 1500 − cost`.
- Tests check the constraints on a hand-made problem (`tests/ml/test_ml.py`), including a case where
  capacity binds and some demand must stay unmet.

## 3. Conversion model and profit-maximising price (`app/ml/conversion.py`, `services/pricing*.py`)

- **Data:** every quote shown (`quote_events`), labelled `converted`.
- **Features:** `price_ratio = price / list price`, lead days, duration days, weekend trip, one-way, vehicle
  class, expected value score, loyalty rate.
- **Model:** `Pipeline(ColumnTransformer(StandardScaler + OneHotEncoder), LogisticRegression)`; reports
  ROC-AUC, log-loss and a calibration table (predicted vs observed conversion per decile).
- **Use:** for each quote the pricing engine tries every demand multiplier in `[m0−0.10, m0+0.10]` (inside
  0.85–1.40, step 0.05) and keeps the one with the highest **expected profit = P(book) × (price − cost)**.
  The margin floor `price ≥ cost / (1 − 0.12)` is applied inside every candidate, so the chosen price can
  never be below it. `/admin/pricing` shows the whole table.
- **Ground truth in the simulator:** `P(book) = sigmoid(2.2 − 3.0·(ratio − 1) − 0.15·one_way + 0.4·weekend + noise)`.
  The extra "browsing" quotes (3–5 non-converted, more expensive quotes per booking, as the spec asks)
  make the learned curve somewhat steeper than this formula.
- **Fallback:** no model → the rule multiplier `m0` from `Price_Factor`.

## 4. Rating models (`app/ml/rating_models.py`)

- **Targets:** car, driver and value score (three `HistGradientBoostingRegressor`s), predictions clipped to 1–5.
- **Features:** vehicle age, condition (ordinal), km since the last service, the vehicle's rolling mean car and
  value score (**previous ratings only**), the driver's rolling mean (previous only), price ratio against
  the market rate, distance, duration, one-way, start hour, mean VADER sentiment of the vehicle's last 10
  comments (previous only).
- **Known small leak:** the vehicle's *current* condition is used for old ratings (condition history is not
  stored). The rule engine changes condition, so this slightly flatters the car-score metric.
- **Uses:** `expected_value_score` on search results and in "best value" ranking; the predicted driver score
  in driver assignment; the "predicted vs actual" scatter in the admin UI (labelled *predicted*).
- **Fallback:** rolling average of the last 10 ratings, else 3.5.

## Rating rules (not ML, but they act on ratings): `services/rating_rules.py`

Last 10 ratings, at least 5 needed, only counting ratings given since the company last acted on the same
problem. Car average < 3.0 → `NeedsService`, vehicle to Maintenance, condition one step down. Below 2.5
after a recent service → `RetireReview`. Value average < 3.0 → price multiplier −0.05 (floor 0.85),
recovers at ≥ 3.8. Driver average < 3.0 → priority weight 0.5 (`ReducedTrips`), restored at ≥ 3.5; below
2.5 over 10 ratings → `TerminationReview`. Every change goes to the audit log. On the seeded data the
rules find all 9 planted problem cases (checked by `tests/ml/test_ml.py::test_planted_problems_are_flagged`).
