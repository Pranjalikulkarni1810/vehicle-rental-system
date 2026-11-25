"""ML tests on the team dataset (subset: last 120 days + future bookings).

The subset is imported once for this module into the TEST databases. The dataset has
no quote history, so the conversion model is tested on quotes built here from a known
logistic curve (the test checks the model recovers it).
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from app.db import mongo, mysql
from app.ml import conversion, forecast, rating_models, registry, relocation
from app.seed.import_dataset import run as import_dataset
from app.services import policy, pricing, rating_rules

pytestmark = pytest.mark.skipif(not mongo.is_up(), reason="ML tests need MongoDB (quotes, lost demand, comments)")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[object]:
    registry.set_models_dir(tmp_path_factory.mktemp("ml_models"))
    policy.clear_cache()
    yield import_dataset(small=True)
    registry.set_models_dir(tmp_path_factory.mktemp("empty_models"))


def timed(fn) -> tuple[dict, float]:  # type: ignore[no-untyped-def]
    t0 = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t0


# ------------------------------------------------------------------ training
def test_forecast_trains_fast_and_compares_with_baseline(world: object) -> None:
    metrics, secs = timed(forecast.train)
    assert secs < 60
    for cls in forecast.CLASSES:
        m = metrics[cls]
        assert m["mae"] >= 0 and 0 <= m["wape"] < 2 and "baseline_wape" in m
        assert m["use_baseline"] == (m["wape"] >= m["baseline_wape"])
    branches = int(mysql.scalar("SELECT COUNT(*) FROM Branch"))
    out = forecast.forecast_next(7)
    assert len(out) == 7 * 2 * branches and (out["Predicted_Bookings"] >= 0).all()
    assert mysql.scalar("SELECT COUNT(*) FROM Demand_Forecast") == 7 * 2 * branches


def add_quote_events(n: int = 3000) -> None:
    """Quotes whose booking chance follows a known curve: P = sigmoid(2.2 - 3 (ratio - 1))."""
    rng = np.random.default_rng(42)
    base = datetime(2026, 6, 1, tzinfo=timezone.utc)
    docs = []
    for i in range(n):
        ratio = float(rng.uniform(0.8, 1.6))
        start = base + timedelta(days=int(rng.integers(0, 120)), hours=4)
        p = 1 / (1 + np.exp(-(2.2 - 3.0 * (ratio - 1.0))))
        docs.append({"request": {"start": start, "end": start + timedelta(days=int(rng.integers(1, 5))),
                                 "pickup_branch_id": 1001, "drop_branch_id": 1001, "vehicle_class": "FourWheeler"},
                     "price_ratio": ratio, "expected_value_score": 4.0, "loyalty_rate": 0.0,
                     "converted": bool(rng.random() < p), "created_at": start - timedelta(days=2, minutes=i)})
    mongo.get_db().quote_events.insert_many(docs)


def test_conversion_skips_without_quotes(world: object) -> None:
    mongo.get_db().quote_events.delete_many({})
    with pytest.raises(registry.NotEnoughData):
        conversion.train()


def test_conversion_trains_and_is_price_sensitive(world: object) -> None:
    add_quote_events()
    metrics, secs = timed(conversion.train)
    assert secs < 60 and metrics["roc_auc"] > 0.6
    base = {"lead_days": 2, "duration_days": 2, "is_weekend_trip": 0, "is_one_way": 0,
            "vehicle_class": "FourWheeler", "expected_value_score": 4.0, "loyalty_rate": 0.0}
    probs = conversion.predict_many([dict(base, price_ratio=r) for r in (0.9, 1.0, 1.2, 1.5)])
    assert probs is not None and all(0 <= p <= 1 for p in probs)
    assert probs == sorted(probs, reverse=True)  # dearer -> less likely to book


def test_rating_models_train_and_clip(world: object) -> None:
    metrics, secs = timed(rating_models.train)
    assert secs < 60
    for key in ("car", "value"):
        assert metrics[key]["mae"] < 1.5
    rows = [{f: 0.0 for f in rating_models.RATING_FEATURES} | {"price_ratio": r} for r in (0.5, 3.0, 10.0)]
    for score in rating_models.expected_value_scores(rows):
        assert 1 <= score <= 5


def test_pricing_uses_model_and_keeps_floor(world: object) -> None:
    if not mongo.get_db().quote_events.count_documents({}):
        add_quote_events()
    conversion.train()
    v = mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Status = 'Available' AND Type = 'Sedan' LIMIT 1")
    start = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(days=2)
    req = pricing.TripRequest(int(v["Branch_ID"]), int(v["Branch_ID"]), start, start + timedelta(days=1), 100, False)
    res, table = pricing.quote(v, req, 0.0, 4.0)
    assert len(table) >= 3 and sum(r["chosen"] for r in table) == 1
    assert all(r["probability"] is not None for r in table)
    assert res.price >= res.cost / (1 - policy.num("TARGET_MARGIN_FLOOR")) - 1e-6
    best = max(table, key=lambda r: r["expected_profit"])
    assert best["chosen"]


# ------------------------------------------------------------------ fallbacks
def test_fallbacks_without_model_files(world: object, tmp_path: Path) -> None:
    previous = registry.models_dir()
    registry.set_models_dir(tmp_path)  # empty folder = all model files "deleted"
    try:
        assert conversion.predict_many([{"price_ratio": 1.0}]) is None
        rows = [{f: None for f in rating_models.RATING_FEATURES} | {"veh_prev_value_mean": 4.2}, {}]
        assert rating_models.expected_value_scores(rows) == [4.2, 3.5]
        out = forecast.forecast_next(2, write=False)
        assert set(out["method"]) == {"seasonal_naive"}
        v = mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Status = 'Available' LIMIT 1")
        start = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(days=2)
        req = pricing.TripRequest(int(v["Branch_ID"]), int(v["Branch_ID"]), start, start + timedelta(days=1), 80, False)
        res, table = pricing.quote(v, req, 0.0, 3.5)
        assert len(table) == 1 and table[0]["probability"] is None  # rule multiplier m0 only
    finally:
        registry.set_models_dir(previous)


# ------------------------------------------------------------------ relocation optimizer
def toy_problem() -> relocation.Problem:
    cost = np.array([[0, 100, 120], [100, 0, 90], [120, 90, 0]], dtype=float)
    return relocation.Problem(branches=[1, 2, 3], supply=np.array([10.0, 0, 2]), demand=np.array([3.0, 5, 6]),
                              total=np.array([12.0, 1, 3]), capacity=np.array([20.0, 4, 30]), cost=cost)


def check_constraints(p: relocation.Problem, x: np.ndarray) -> None:
    out, inn = x.sum(axis=1), x.sum(axis=0)
    assert (np.diag(x) == 0).all()
    assert (x >= 0).all()
    for i in range(len(p.branches)):
        assert out[i] <= max(0, p.supply[i] - p.demand[i])        # never stripped below own demand
        assert inn[i] - out[i] <= max(0, p.capacity[i] - p.total[i])  # never above capacity


@pytest.mark.parametrize("solver", [relocation.solve, relocation.greedy])
def test_optimizer_respects_constraints(solver) -> None:  # type: ignore[no-untyped-def]
    p = toy_problem()
    sol = solver(p, 1500) if solver is relocation.solve else solver(p)
    check_constraints(p, sol.moves)
    # branch 2 has room for only 3 more cars, so 2 of its 5 bookings stay unmet; branch 3 gets 4
    assert sol.moves[0, 1] == 3 and sol.moves[0, 2] == 4
    assert relocation.unmet_of(p, sol.moves) == 2 and relocation.unmet_of(p) == 9


def test_optimizer_does_not_move_when_penalty_is_small() -> None:
    p = toy_problem()
    sol = relocation.solve(p, penalty=10)  # moving costs more than losing the booking
    assert sol.moves.sum() == 0


def test_generate_plans_on_imported_data(world: object) -> None:
    forecast.train()
    forecast.forecast_next(7)
    summary = relocation.generate_plans(days=2)
    assert summary["unmet_after"] <= summary["unmet_before"]
    assert summary["estimated_value"] == pytest.approx(
        (summary["unmet_before"] - summary["unmet_after"]) * policy.num("RELOCATION_UNMET_PENALTY")
        - summary["total_cost"], abs=0.01)
    for row in summary["chart"]:
        moved_out = row["supply_after"] < row["supply_before"]
        if moved_out:
            assert row["supply_after"] >= min(row["supply_before"], row["demand"])
    plans = mysql.fetch_all("SELECT * FROM Relocation_Plan WHERE Status = 'Proposed'")
    assert len(plans) == summary["plans"]
    for p in plans:
        assert p["Reason"] and float(p["Cost"]) > 0 and p["From_Branch_ID"] != p["To_Branch_ID"]
    # each resource appears in at most one plan
    vehicles = [p["Vehicle_ID"] for p in plans if p["Vehicle_ID"]]
    drivers = [p["Driver_ID"] for p in plans if p["Driver_ID"]]
    assert len(vehicles) == len(set(vehicles)) and len(drivers) == len(set(drivers))


# ------------------------------------------------------------------ rule engine on the imported data
def test_rules_flag_exactly_the_low_rated_vehicles(world: object) -> None:
    """Every vehicle whose last 10 car scores average below the threshold gets a NeedsService
    flag, and no other vehicle does (checked independently in SQL)."""
    rating_rules.run_all()
    threshold, window = policy.num("VEHICLE_SERVICE_THRESHOLD"), policy.integer("RATING_WINDOW")
    low = {int(r["Vehicle_ID"]) for r in mysql.fetch_all(
        "SELECT Vehicle_ID FROM (SELECT b.Vehicle_ID, r.Car_Score, ROW_NUMBER() OVER (PARTITION BY b.Vehicle_ID "
        "ORDER BY r.Created_At DESC, r.Rating_ID DESC) rn FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID "
        "JOIN Booking b ON b.Booking_ID = t.Booking_ID) x WHERE rn <= :w GROUP BY Vehicle_ID "
        "HAVING COUNT(*) >= :n AND AVG(Car_Score) < :th",
        {"w": window, "n": policy.integer("RATING_MIN_SAMPLES"), "th": threshold})}
    flagged = {int(r["Entity_ID"]) for r in mysql.fetch_all(
        "SELECT Entity_ID FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Flag_Type = 'NeedsService'")}
    assert flagged == low
    for f in mysql.fetch_all("SELECT Avg_Score, Sample_Size FROM Entity_Flag WHERE Flag_Type = 'NeedsService'"):
        assert float(f["Avg_Score"]) < threshold and int(f["Sample_Size"]) >= policy.integer("RATING_MIN_SAMPLES")


def test_nightly_job_runs_all_seven_steps(world: object) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    tok = client.post("/api/auth/admin/login", json={"username": "admin", "password": "Admin@1234"}).json()["token"]
    r = client.post("/api/admin/jobs/nightly", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    steps = r.json()["steps"]
    assert list(steps) == ["1_rating_rules", "2_retrain", "3_forecast", "4_price_factors", "5_relocation",
                           "6_expire_stale_plans", "7_summary_logged"]
    assert all(s["ok"] for s in steps.values()), steps
    assert mysql.scalar("SELECT COUNT(*) FROM Price_Factor") == 7 * 2 * int(mysql.scalar("SELECT COUNT(*) FROM Branch"))
