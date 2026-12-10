# The smart layer: four models

> **Everything here is trained and tested on the team dataset (`data/dataset/`), which is SYNTHETIC**
> (randomly generated). Its bookings, trips and ratings are drawn at random, so there are almost no patterns
> to learn: the models end up about as good as simple baselines, and that is the honest result. The metrics
> say nothing about real-world accuracy. The admin UI repeats this on every page.

Train everything and print the metrics table: `python -m app.ml.train --all` (in `backend/`).
Artifacts: `models/<name>/<version>.joblib` + `models/<name>/latest.json`; each training also writes one
`ML_Model_Run` row (MySQL) and one `ml_run_logs` document (MongoDB). Every random seed is fixed (42).
Splits are always **by time** (older rows train, newer rows test), never random.

## Metrics on the full team dataset (50,000 bookings, 25,000 ratings)

| Model | Metric (time-based test split) | Model | Baseline | Used in the app |
|---|---|---|---|---|
| Forecast, two-wheelers | MAE requests/day (last 8 weeks) | 0.524 | 0.498 (same weekday last week) | baseline |
| | WAPE | 158.5 % | 150.8 % | |
| Forecast, four-wheelers | MAE | 1.208 | 1.213 | model |
| | WAPE | 95.3 % | 95.8 % | |
| Conversion (booking probability) | ROC-AUC | **skipped** | | rule multiplier |
| Rating: car score | MAE (newest 20 % of ratings) | 0.786 | 0.781 (global mean) | model (≈ mean) |
| Rating: driver score | MAE | 0.786 | 0.781 | model (≈ mean) |
| Rating: value score | MAE | 0.786 | 0.781 | model (≈ mean) |

Why the numbers look like this:

- **Forecast:** each branch gets only a few random bookings per day, so the WAPE is high for every method.
  The two-wheeler model is slightly worse than the baseline, so it is saved with `use_baseline = true` and the
  app uses the seasonal-naive rule. The four-wheeler model is a hair better and is used.
- **Conversion:** the dataset has no record of prices shown to customers who then did *not* book, so there is
  nothing to learn from. Training raises `NotEnoughData` and the run is recorded as **skipped**; pricing uses
  the rule multiplier `m0`. Once customers search in the app, `quote_events` fill up and the model trains
  (the tests prove this with generated quotes: `test_conversion_trains_and_is_price_sensitive`).
- **Rating:** the dataset has one random score per trip (copied into car, driver and value score), so nothing
  predicts it better than the average.

Training takes well under a minute on a laptop. The relocation optimizer has no training; it is solved each
time.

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
  seasonal-naive rule is used instead. On the team dataset this happens for two-wheelers.
- **Honest caveat:** the test is one-day-ahead (lags are real past values). The live 7-day forecast is
  recursive (later days use earlier predictions), so days 2–7 are less accurate than the test metric.
- **Output:** `Demand_Forecast` rows for today … today+6, then the nightly job turns them into
  `Price_Factor` rows with the utilization rule `U = forecast × 1.15 / free stock`
  (<0.5 → 0.90, 0.5–0.8 → 1.00, 0.8–1.0 → 1.15, 1.0–1.3 → 1.30, >1.3 → 1.40).
- **Fallback:** no model file → mean of the same weekday over the last 4 weeks.

## 2. Relocation optimizer (`app/ml/relocation.py`)

An integer program per class (two-wheelers, four-wheelers, drivers) and per day of the next `RELOCATION_LOOKAHEAD_DAYS` days (7). Days are
solved in order, and the moves of day 1 are applied before day 2 is solved.

```
minimise   Σ cost[i,j]·x[i,j]  +  5000 · Σ u[j]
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
- The penalty for an unmet booking (`RELOCATION_UNMET_PENALTY`) is **₹5,000**. The 20 branches are in 20
  different cities, so a move is a long drive (Pune → Mumbai, 156 km, costs about ₹8,000 with the driver's
  wage); with the old ₹1,500 no move would ever pay off. ₹5,000 makes moves between nearby cities worthwhile
  and keeps cross-country moves out.
- Moves are turned into concrete cars/drivers: physically at the source now, free all day, not already in a
  plan, enough km before service, and **its next booking at least `RELOCATION_MIN_FREE_DAYS` (3) days away**
  (or starting at the destination). Every car in the dataset already has later bookings, so the car is
  **lent**: `sp_execute_relocation` automatically adds an approved return move for the day before its next
  booking, and search / `sp_create_booking` accept a lent car only if that return plan exists. Each move
  becomes a `Relocation_Plan` row with a reason such as *"Mumbai Central Branch expects 9 four-wheeler
  bookings on 26 Nov but has 2 free; Pune Central Branch has 8 spare"*.
- Summary: `unmet_before`, `unmet_after`, `total_cost`, `estimated_value = (unmet_before − unmet_after) × 5000 − cost`.
  In the demo scenario: Mumbai unmet 54 → 43 with 4 moves costing ₹31,888.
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
- **On the team dataset:** not trained (no quotes; see the metrics above). The tests add quotes generated with
  a known logistic curve and check that the model learns a falling price curve.
- **Fallback:** no model → the rule multiplier `m0` from `Price_Factor` (this is what the demo uses).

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
rules flag exactly the vehicles whose recent ratings are low (checked by
`tests/ml/test_ml.py::test_rules_flag_exactly_the_low_rated_vehicles`). The dataset's random scores average
about 3, so the demo adds a few tagged demo ratings to create clear cases (docs/DEMO.md).

## 5. Recommender for "Picked for you" (`app/ml/recommender.py`, `services/recommendations.py`)

Item-based collaborative filtering on completed trips: a customer x vehicle matrix (each trip weighted by
the car score given: 1★ 0.2 … 5★ 1.3, unrated 1.0), columns scaled to length 1, cosine similarity S = XᵀX.
A customer's taste score for a car is Σ history × S. Trained by `python -m app.ml.recommender` (the seed
scripts and `make train` run it), saved through the registry as `recommender`; without a model the page
uses popularity.

**Check:** hide each customer's latest trip (customers with 3+ trips), train on the rest, and see whether
the hidden car is in their top 10 of all 400 cars. On the team dataset: model **3.0 %**, most-popular
2.05 %, random 2.5 % (4,827 customers). The dataset's customers choose cars, types and branches at random
(their favourite type predicts the next trip 22.5 % of the time vs 24.4 % for the overall most popular
type; car scores of the same car on different trips do not correlate), so no model can learn much.
`tests/unit/test_recommender.py` shows the same code reaching > 70 % when the data has real taste groups,
and ≈ random on random data.

That is why the page does not rank by taste alone:
**match = trip fit × (55 % + 20 % taste + 15 % price + 10 % car rating)**. Trip fit (rules) checks seats,
boot space (suitcases count 3×, and a too-small boot is penalised squared), long-drive comfort vs. city
parking (km per day) and the budget. The candidates and prices come from the normal search, so each pick
has a real quote and "Book this" opens the booking page.

