"""Model 4: predict the car, driver and value-for-money scores of a trip.

Three gradient-boosting regressors (one per score). Uses:
  * expected_value_score on search results (and in ranking),
  * the predicted driver score in driver assignment,
  * "predicted vs actual" on the admin ratings page.
These are PREDICTIONS, not facts; the UI labels them "predicted".
Fallback without a model: the rolling average of past ratings, or 3.5.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

from app.db import mongo, mysql
from app.ml import registry
from app.ml.data import RATING_FEATURES, rating_frame, time_split
from app.services import policy

NAME = "rating"
TARGETS = {"car": "Car_Score", "driver": "Driver_Score", "value": "Value_Score"}
DEFAULT_SCORE = 3.5


def train(df: pd.DataFrame | None = None) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    df = rating_frame() if df is None else df
    if len(df) < 50:
        raise registry.NotEnoughData("not enough ratings to train the rating models")
    tr, te = time_split(df, "Created_At")
    models: dict[str, HistGradientBoostingRegressor] = {}
    metrics: dict[str, Any] = {"split": "time-based: oldest 80% train, newest 20% test"}
    for key, col in TARGETS.items():
        trk, tek = tr[tr[col].notna()], te[te[col].notna()]
        if len(trk) < 30 or len(tek) < 5:
            continue
        m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.06, max_leaf_nodes=24, random_state=42)
        m.fit(trk[RATING_FEATURES], trk[col].astype(float))
        pred = np.clip(m.predict(tek[RATING_FEATURES]), 1, 5)
        base = np.full(len(tek), trk[col].astype(float).mean())
        mae, mae_base = mean_absolute_error(tek[col], pred), mean_absolute_error(tek[col], base)
        metrics[key] = {"mae": round(float(mae), 4), "baseline_global_mean_mae": round(float(mae_base), 4),
                        "improvement_pct": round(100 * (1 - mae / mae_base), 1) if mae_base else None,
                        "train_rows": int(len(trk)), "test_rows": int(len(tek))}
        models[key] = m
    medians = {f: (float(df[f].median()) if df[f].notna().any() else 0.0) for f in RATING_FEATURES}
    registry.save(NAME, {"models": models, "medians": medians}, metrics, len(df),
                  params={"model": "HistGradientBoostingRegressor", "features": RATING_FEATURES}, started_at=started)
    return metrics


def _predict(key: str, rows: list[dict[str, Any]]) -> list[float] | None:
    art = registry.load(NAME)
    if art is None or key not in art["models"] or not rows:
        return None
    frame = pd.DataFrame(rows).reindex(columns=RATING_FEATURES).astype(float)
    return [float(x) for x in np.clip(art["models"][key].predict(frame), 1, 5)]


# ------------------------------------------------------------------ live feature helpers
def vehicle_stats(vehicle_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Per vehicle: mean of its last 10 car/value scores, count, recent comment sentiment."""
    if not vehicle_ids:
        return {}
    window = policy.integer("RATING_WINDOW")
    ids = sorted(set(int(v) for v in vehicle_ids))
    params = {f"v{i}": v for i, v in enumerate(ids)}
    rows = mysql.fetch_all(
        "SELECT Vehicle_ID, AVG(Car_Score) AS car, AVG(Value_Score) AS val, COUNT(*) AS n FROM ("
        "  SELECT b.Vehicle_ID, r.Car_Score, r.Value_Score, "
        "         ROW_NUMBER() OVER (PARTITION BY b.Vehicle_ID ORDER BY r.Created_At DESC, r.Rating_ID DESC) AS rn"
        "    FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID JOIN Booking b ON b.Booking_ID = t.Booking_ID"
        f"  WHERE b.Vehicle_ID IN ({', '.join(':' + k for k in params)})) x "
        "WHERE rn <= :w GROUP BY Vehicle_ID", {**params, "w": window})
    out: dict[int, dict[str, Any]] = {v: {"car": None, "value": None, "n": 0, "sentiment": 0.0} for v in ids}
    for r in rows:
        out[int(r["Vehicle_ID"])].update(car=float(r["car"]), value=float(r["val"]), n=int(r["n"]))
    db = mongo.get_db()
    if db is not None:
        pipeline: list[dict[str, Any]] = [{"$match": {"vehicle_id": {"$in": ids}}}, {"$sort": {"created_at": -1}},
                    {"$group": {"_id": "$vehicle_id", "s": {"$push": "$sentiment.compound"}}}]
        for d in db.rating_comments.aggregate(pipeline):
            vals = [x for x in d["s"][:window] if x is not None]
            if vals:
                out[int(d["_id"])]["sentiment"] = float(np.mean(vals))
    return out


def driver_stats(driver_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not driver_ids:
        return {}
    ids = sorted(set(int(d) for d in driver_ids))
    params = {f"d{i}": d for i, d in enumerate(ids)}
    rows = mysql.fetch_all(
        "SELECT Driver_ID, AVG(Driver_Score) AS s, COUNT(*) AS n FROM ("
        "  SELECT t.Driver_ID, r.Driver_Score, "
        "         ROW_NUMBER() OVER (PARTITION BY t.Driver_ID ORDER BY r.Created_At DESC, r.Rating_ID DESC) AS rn"
        "    FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID"
        f"  WHERE r.Driver_Score IS NOT NULL AND t.Driver_ID IN ({', '.join(':' + k for k in params)})) x "
        "WHERE rn <= :w GROUP BY Driver_ID", {**params, "w": policy.integer("RATING_WINDOW")})
    out: dict[int, dict[str, Any]] = {d: {"mean": None, "n": 0} for d in ids}
    for r in rows:
        out[int(r["Driver_ID"])] = {"mean": float(r["s"]), "n": int(r["n"])}
    return out


def trip_feature_row(vehicle: dict[str, Any], vstats: dict[str, Any], price_ratio: float, est_km: float,
                     days: int, one_way: bool, start_hour: int, driver_mean: float | None = None) -> dict[str, Any]:
    """The feature row for a planned trip (same columns as training)."""
    from app.ml.data import CONDITION_ORDINAL

    interval = policy.num("SERVICE_INTERVAL_KM")
    return {
        # NaN when the year of manufacture is unknown; the boosting model handles missing values
        "age_years": float(vehicle["Age_Years"]) if vehicle.get("Age_Years") is not None else float("nan"), "condition_ord": CONDITION_ORDINAL[vehicle["Vehicle_Condition"]],
        "km_since_service": float(vehicle["Mileage_KM"]) - (float(vehicle["Next_Service_KM"]) - interval),
        "veh_prev_car_mean": vstats.get("car"), "veh_prev_value_mean": vstats.get("value"),
        "drv_prev_mean": driver_mean, "price_ratio": float(price_ratio), "distance_km": float(est_km),
        "duration_days": int(days), "is_one_way": int(one_way), "start_hour": int(start_hour),
        "veh_recent_sentiment": float(vstats.get("sentiment") or 0.0),
    }


def expected_value_scores(rows: list[dict[str, Any]]) -> list[float]:
    """Predicted value-for-money score per row; fallback = recent average or 3.5."""
    pred = _predict("value", rows)
    if pred is not None:
        return [round(p, 2) for p in pred]
    return [round(r["veh_prev_value_mean"], 2) if r.get("veh_prev_value_mean") else DEFAULT_SCORE for r in rows]


def predicted_car_scores(rows: list[dict[str, Any]]) -> list[float]:
    pred = _predict("car", rows)
    if pred is not None:
        return [round(p, 2) for p in pred]
    return [round(r["veh_prev_car_mean"], 2) if r.get("veh_prev_car_mean") else DEFAULT_SCORE for r in rows]


def predicted_driver_scores(driver_ids: list[int]) -> dict[int, float]:
    """Predicted driver score for a typical trip, using each driver's own history."""
    stats = driver_stats(driver_ids)
    art = registry.load(NAME)
    if art is None or "driver" not in art["models"]:
        return {d: round(s["mean"], 2) if s["mean"] else DEFAULT_SCORE for d, s in stats.items()}
    rows = [dict(art["medians"], drv_prev_mean=s["mean"]) for s in stats.values()]
    preds = _predict("driver", rows) or []
    return {d: round(p, 2) for d, p in zip(stats.keys(), preds, strict=True)}


def predicted_vs_actual(limit: int = 300) -> list[dict[str, Any]]:
    """Predictions for the most recent ratings, to plot against what customers actually gave."""
    df = rating_frame()
    if df.empty:
        return []
    recent = df.tail(limit)
    out = []
    car = _predict("car", recent[RATING_FEATURES].to_dict("records"))
    val = _predict("value", recent[RATING_FEATURES].to_dict("records"))
    for i, (_, r) in enumerate(recent.iterrows()):
        out.append({"rating_id": int(r["Rating_ID"]), "vehicle_id": int(r["Vehicle_ID"]),
                    "actual_car": int(r["Car_Score"]), "predicted_car": round(car[i], 2) if car else None,
                    "actual_value": int(r["Value_Score"]), "predicted_value": round(val[i], 2) if val else None})
    return out
