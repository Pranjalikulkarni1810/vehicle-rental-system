"""Model 1: booking requests per branch and vehicle class for the next 7 days.

Target = bookings starting that day + lost-demand events (so stock-outs do not
look like "no demand"). One HistGradientBoostingRegressor with a Poisson loss
per vehicle class; the branch is a categorical feature.

Evaluation: train on everything except the last 8 weeks, test on those 8
weeks, and compare with the baseline "same weekday last week". If the model
does not beat the baseline on WAPE we still save it but mark
``use_baseline = true`` and forecast with the seasonal-naive rule instead.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import holidays
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from app.db import mysql
from app.ml import registry
from app.ml.data import daily_demand, today_local, yesterday_local

NAME = "forecast"
CLASSES = ("TwoWheeler", "FourWheeler")
FEATURES = ["branch_id", "dow", "month", "dom", "is_holiday", "days_to_holiday", "diwali_week",
            "lag1", "lag7", "lag14", "roll7", "roll28", "trend"]
TEST_DAYS = 56


@lru_cache(maxsize=8)
def _holiday_info(first_year: int, last_year: int) -> tuple[frozenset[date], frozenset[date], tuple[date, ...]]:
    hol = holidays.country_holidays("IN", subdiv="KA", years=list(range(first_year, last_year + 2)))
    diwali: set[date] = set()
    for d, name in hol.items():
        if any(k in name for k in ("Diwali", "Deepavali", "Naraka")):
            diwali.update(d + timedelta(days=k) for k in range(-3, 4))
    return frozenset(hol), frozenset(diwali), tuple(sorted(hol))


def calendar_features(days: pd.Series, origin: date) -> pd.DataFrame:
    hol, diwali, ordered = _holiday_info(min(days).year, max(days).year)
    arr = np.array(ordered, dtype="datetime64[D]")

    def to_next(d: date) -> int:
        i = np.searchsorted(arr, np.datetime64(d, "D"))
        return int((arr[i] - np.datetime64(d, "D")).astype(int)) if i < len(arr) else 60

    return pd.DataFrame({
        "dow": [d.weekday() for d in days], "month": [d.month for d in days], "dom": [d.day for d in days],
        "is_holiday": [int(d in hol) for d in days], "days_to_holiday": [min(60, to_next(d)) for d in days],
        "diwali_week": [int(d in diwali) for d in days], "trend": [(d - origin).days for d in days],
    }, index=days.index)


def add_history_features(df: pd.DataFrame) -> pd.DataFrame:
    """Lags and rolling means per branch/class, computed ONLY from earlier days (shift first)."""
    df = df.sort_values(["vehicle_class", "branch_id", "date"]).copy()
    g = df.groupby(["vehicle_class", "branch_id"])["requests"]
    df["lag1"] = g.shift(1)
    df["lag7"] = g.shift(7)
    df["lag14"] = g.shift(14)
    df["roll7"] = g.transform(lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    df["roll28"] = g.transform(lambda s: s.shift(1).rolling(28, min_periods=1).mean())
    return df


def build_frame(df: pd.DataFrame, origin: date) -> pd.DataFrame:
    df = add_history_features(df)
    cal = calendar_features(df["date"], origin)
    return pd.concat([df, cal], axis=1)


def wape(y: np.ndarray, p: np.ndarray) -> float:
    total = float(np.sum(np.abs(y)))
    return float(np.sum(np.abs(y - p)) / total) if total else 0.0


def make_model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                         categorical_features=[0], random_state=42)


def train(df: pd.DataFrame | None = None) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    df = daily_demand(until=yesterday_local()) if df is None else df
    if df.empty:
        raise registry.NotEnoughData("no demand history to train the forecast")
    origin = min(df["date"])
    frame = build_frame(df, origin).dropna(subset=["lag14"])
    cutoff = max(frame["date"]) - timedelta(days=TEST_DAYS)
    models: dict[str, Any] = {}
    use_baseline: dict[str, bool] = {}
    metrics: dict[str, Any] = {"test_window_days": TEST_DAYS, "split": f"train before {cutoff}, test after"}
    for cls in CLASSES:
        part = frame[frame["vehicle_class"] == cls]
        tr, te = part[part["date"] <= cutoff], part[part["date"] > cutoff]
        model = make_model().fit(tr[FEATURES], tr["requests"])
        pred = model.predict(te[FEATURES])
        base = te["lag7"].to_numpy()  # same weekday last week
        y = te["requests"].to_numpy()
        m = {"mae": round(float(np.mean(np.abs(y - pred))), 4), "wape": round(wape(y, pred), 4),
             "baseline_mae": round(float(np.mean(np.abs(y - base))), 4), "baseline_wape": round(wape(y, base), 4),
             "train_rows": int(len(tr)), "test_rows": int(len(te))}
        use_baseline[cls] = m["wape"] >= m["baseline_wape"]
        m["use_baseline"] = use_baseline[cls]
        metrics[cls] = m
        models[cls] = model
    artifact = {"models": models, "use_baseline": use_baseline, "origin": origin}
    registry.save(NAME, artifact, metrics, int(len(frame)), params={"features": FEATURES, "loss": "poisson"},
                  started_at=started)
    return metrics


def seasonal_naive(hist: pd.DataFrame, branch: int, cls: str, day: date) -> float:
    """Fallback: mean of the same weekday over the last 4 weeks."""
    same = [day - timedelta(days=7 * k) for k in range(1, 5)]
    sel = hist[(hist["branch_id"] == branch) & (hist["vehicle_class"] == cls) & (hist["date"].isin(same))]
    return float(sel["requests"].mean()) if len(sel) else 0.0


def forecast_next(days: int = 7, write: bool = True) -> pd.DataFrame:
    """Forecast today .. today+days-1 recursively and (optionally) store Demand_Forecast rows."""
    hist = daily_demand(until=yesterday_local())
    branches = [int(r["Branch_ID"]) for r in mysql.fetch_all("SELECT Branch_ID FROM Branch ORDER BY Branch_ID")]
    if hist.empty:
        hist = pd.DataFrame(columns=["date", "branch_id", "vehicle_class", "requests"])
    art = registry.load(NAME)
    info = registry.latest_info(NAME)
    rows: list[dict[str, Any]] = []
    first = today_local()
    for i in range(days):
        day = first + timedelta(days=i)
        # Fill any gap between the end of history and `day` (e.g. today) with zeros first.
        for cls in CLASSES:
            new = pd.DataFrame({"date": [day] * len(branches), "branch_id": branches,
                                "vehicle_class": [cls] * len(branches), "requests": [np.nan] * len(branches)})
            work = pd.concat([hist, new], ignore_index=True)
            if art is not None and not art["use_baseline"].get(cls, True) and len(hist):
                feats = build_frame(work, art["origin"])
                today_rows = feats[(feats["date"] == day) & (feats["vehicle_class"] == cls)].sort_values("branch_id")
                preds = np.maximum(0, art["models"][cls].predict(today_rows[FEATURES]))
                method = "model"
            else:
                preds = np.array([seasonal_naive(hist, b, cls, day) for b in branches])
                method = "seasonal_naive"
            new["requests"] = preds
            hist = pd.concat([hist, new], ignore_index=True)  # recursive: later days use these predictions
            for b, p in zip(branches, preds, strict=True):
                rows.append({"Branch_ID": b, "Vehicle_Class": cls, "Forecast_Date": day,
                             "Predicted_Bookings": round(float(p), 2), "method": method})
    out = pd.DataFrame(rows)
    if write and len(out):
        run_id = info["run_id"] if info and art is not None else None
        with mysql.connect() as c:
            from sqlalchemy import text

            c.execute(text(
                "REPLACE INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, "
                "Model_Run_ID, Generated_At) VALUES (:Branch_ID, :Vehicle_Class, :Forecast_Date, "
                ":Predicted_Bookings, :run, UTC_TIMESTAMP())"), [dict(r, run=run_id) for r in rows])
    return out


def stored_forecast(branch_id: int | None, cls: str | None) -> list[dict[str, Any]]:
    return mysql.fetch_all(
        "SELECT Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings FROM Demand_Forecast "
        "WHERE Forecast_Date >= :d AND (:b IS NULL OR Branch_ID = :b) AND (:c IS NULL OR Vehicle_Class = :c) "
        "ORDER BY Forecast_Date, Branch_ID, Vehicle_Class", {"d": today_local(), "b": branch_id, "c": cls})
