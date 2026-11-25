"""Build pandas tables for the models from MySQL and MongoDB.

Important rule against data leakage: every "history" feature (rolling means,
lags) is computed only from rows that happened BEFORE the row it describes
(``shift(1)`` before ``rolling``).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd

from app.db import mongo, mysql
from app.services import policy
from app.util import IST

CONDITION_ORDINAL = {"Poor": 0, "Fair": 1, "Good": 2, "Excellent": 3}


def _local_dates(series: pd.Series) -> pd.Series:
    """Naive-UTC timestamps -> Bengaluru calendar dates."""
    return pd.to_datetime(series).dt.tz_localize("UTC").dt.tz_convert(IST).dt.date


# ------------------------------------------------------------------ demand
def daily_demand(until: date | None = None) -> pd.DataFrame:
    """Requests per local day, branch and class = bookings (any status except future
    reservations) + lost-demand events. Counting lost demand stops the forecast from
    learning "nobody wanted cars" on days when we simply had none."""
    rows = mysql.fetch_all(
        "SELECT b.Start_Date, b.Pickup_Branch_ID AS branch_id, "
        "vt.Vehicle_Class AS vehicle_class "
        "FROM Booking b JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID JOIN Vehicle_Type vt ON vt.Type = v.Type "
        "WHERE b.Status IN ('Completed','Cancelled','Active')")
    book = pd.DataFrame(rows, columns=["Start_Date", "branch_id", "vehicle_class"])
    book["date"] = _local_dates(book["Start_Date"]) if len(book) else []
    frames = [book[["date", "branch_id", "vehicle_class"]]]
    db = mongo.get_db()
    if db is not None:
        lost = list(db.lost_demand.find({}, {"_id": 0, "branch_id": 1, "vehicle_class": 1, "requested_start": 1}))
        if lost:
            ld = pd.DataFrame(lost)
            ld["date"] = pd.to_datetime(ld["requested_start"], utc=True).dt.tz_convert(IST).dt.date
            frames.append(ld[["date", "branch_id", "vehicle_class"]])
    allrows = pd.concat(frames, ignore_index=True)
    if allrows.empty:
        return pd.DataFrame(columns=["date", "branch_id", "vehicle_class", "requests"])
    counts = allrows.groupby(["date", "branch_id", "vehicle_class"]).size().rename("requests").reset_index()
    # full grid so that days with zero requests are present as 0
    branches = [int(r["Branch_ID"]) for r in mysql.fetch_all("SELECT Branch_ID FROM Branch")]
    last = until or max(counts["date"])
    days = pd.date_range(min(counts["date"]), last, freq="D").date
    grid = pd.MultiIndex.from_product([days, branches, ["TwoWheeler", "FourWheeler"]],
                                      names=["date", "branch_id", "vehicle_class"]).to_frame(index=False)
    out = grid.merge(counts, how="left", on=["date", "branch_id", "vehicle_class"])
    out["requests"] = out["requests"].fillna(0).astype(float)
    return out[out["date"] <= last].reset_index(drop=True)


# ------------------------------------------------------------------ quotes
QUOTE_FEATURES_NUM = ["price_ratio", "lead_days", "duration_days", "is_weekend_trip", "is_one_way",
                      "expected_value_score", "loyalty_rate"]
QUOTE_FEATURES_CAT = ["vehicle_class"]


def quote_features(price_ratio: float, start: datetime, end: datetime, created: datetime, pickup: int, drop: int,
                   vehicle_class: str, expected_value_score: float, loyalty_rate: float) -> dict[str, Any]:
    """The feature row for one quote (shared by training and live pricing)."""
    from app.util import is_weekend_trip

    return {
        "price_ratio": float(price_ratio),
        "lead_days": max(0.0, (start - created).total_seconds() / 86400),
        "duration_days": max(1, int(np.ceil((end - start).total_seconds() / 86400))),
        "is_weekend_trip": int(is_weekend_trip(start)),
        "is_one_way": int(pickup != drop),
        "vehicle_class": vehicle_class,
        "expected_value_score": float(expected_value_score),
        "loyalty_rate": float(loyalty_rate),
    }


def quote_frame() -> pd.DataFrame:
    """One row per stored quote with the conversion label."""
    db = mongo.get_db()
    if db is None:
        return pd.DataFrame()
    cursor = db.quote_events.find({}, {"_id": 0, "request": 1, "price_ratio": 1, "expected_value_score": 1,
                                       "loyalty_rate": 1, "converted": 1, "created_at": 1})
    rows = []
    for q in cursor:
        r = q.get("request") or {}
        if q.get("price_ratio") is None or not r.get("start"):
            continue
        start = _naive(r["start"])
        feats = quote_features(q["price_ratio"], start, _naive(r["end"]), _naive(q["created_at"]),
                               r["pickup_branch_id"], r["drop_branch_id"], r["vehicle_class"],
                               q.get("expected_value_score") or 4.0, q.get("loyalty_rate") or 0.0)
        feats["converted"] = int(bool(q.get("converted")))
        feats["created_at"] = _naive(q["created_at"])
        rows.append(feats)
    return pd.DataFrame(rows)


def _naive(dt: Any) -> datetime:
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


# ------------------------------------------------------------------ ratings
RATING_FEATURES = ["age_years", "condition_ord", "km_since_service", "veh_prev_car_mean", "veh_prev_value_mean",
                   "drv_prev_mean", "price_ratio", "distance_km", "duration_days", "is_one_way", "start_hour",
                   "veh_recent_sentiment"]


def market_reference(base_rate: float, billed_km: float, days: int, driver: bool) -> float:
    """Market price of the trip at the type's base rate (used for the value price ratio)."""
    from app.services.pricing_core import duration_factor

    return base_rate * billed_km * duration_factor(days) + (policy.num("DRIVER_CHARGE_PER_DAY") * days if driver else 0)


def rating_frame() -> pd.DataFrame:
    """Ratings joined with trip, vehicle and driver facts, plus leakage-free history features."""
    rows = mysql.fetch_all(
        "SELECT r.Rating_ID, r.Created_At, r.Car_Score, r.Driver_Score, r.Value_Score, r.Comment_Ref, "
        "t.Driver_ID, t.Distance_KM, t.Final_Price, t.Start_Odometer, b.Start_Date, b.End_Date, b.Est_KM, "
        "b.Pickup_Branch_ID, b.Drop_Branch_ID, b.Driver_Requested, v.Vehicle_ID, v.Year_Mfg, v.Vehicle_Condition, "
        "vtc.Base_Rate FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID JOIN Booking b ON b.Booking_ID = t.Booking_ID "
        "JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID JOIN Vehicle_Type vtc ON vtc.Type = v.Type "
        "ORDER BY r.Created_At, r.Rating_ID")
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for c in ("Distance_KM", "Final_Price", "Est_KM", "Base_Rate"):
        df[c] = df[c].astype(float)
    df["days"] = np.maximum(1, np.ceil((df["End_Date"] - df["Start_Date"]).dt.total_seconds() / 86400)).astype(int)
    min_km = policy.num("MIN_KM_PER_DAY_BILLED")
    df["billed_km"] = np.maximum(df["Est_KM"], min_km * df["days"])
    df["price_ratio"] = [p / market_reference(br, km, d, bool(dr)) for p, br, km, d, dr in
                         zip(df["Final_Price"], df["Base_Rate"], df["billed_km"], df["days"], df["Driver_Requested"],
                             strict=True)]
    df["age_years"] = df["Start_Date"].dt.year - pd.to_numeric(df["Year_Mfg"], errors="coerce")  # NaN if unknown
    df["condition_ord"] = df["Vehicle_Condition"].map(CONDITION_ORDINAL)
    df["distance_km"] = df["Distance_KM"]
    df["duration_days"] = df["days"]
    df["is_one_way"] = (df["Pickup_Branch_ID"] != df["Drop_Branch_ID"]).astype(int)
    df["start_hour"] = pd.to_datetime(df["Start_Date"]).dt.tz_localize("UTC").dt.tz_convert(IST).dt.hour
    df["km_since_service"] = _km_since_service(df)
    df["sentiment"] = _comment_sentiment(df)
    # history features: previous ratings only (shift(1)), last 10
    g = df.groupby("Vehicle_ID")
    df["veh_prev_car_mean"] = g["Car_Score"].transform(lambda s: s.shift(1).rolling(10, min_periods=1).mean())
    df["veh_prev_value_mean"] = g["Value_Score"].transform(lambda s: s.shift(1).rolling(10, min_periods=1).mean())
    df["veh_recent_sentiment"] = g["sentiment"].transform(
        lambda s: s.shift(1).rolling(10, min_periods=1).mean()).fillna(0.0)
    df["drv_prev_mean"] = np.nan
    has_drv = df["Driver_ID"].notna()
    df.loc[has_drv, "drv_prev_mean"] = df[has_drv].groupby("Driver_ID")["Driver_Score"].transform(
        lambda s: s.astype(float).shift(1).rolling(10, min_periods=1).mean())
    return df


def _km_since_service(df: pd.DataFrame) -> pd.Series:
    maint = pd.DataFrame(mysql.fetch_all(
        "SELECT Vehicle_ID, Service_Date, Odometer_At_Service FROM Maintenance WHERE Odometer_At_Service IS NOT NULL"))
    if maint.empty:
        return pd.Series(np.nan, index=df.index)
    maint["Service_Date"] = pd.to_datetime(maint["Service_Date"])
    left = df[["Vehicle_ID", "Start_Date", "Start_Odometer"]].copy()
    left["Start_Date"] = pd.to_datetime(left["Start_Date"])
    left["_order"] = np.arange(len(left))
    merged = pd.merge_asof(left.sort_values("Start_Date"), maint.sort_values("Service_Date"),
                           left_on="Start_Date", right_on="Service_Date", by="Vehicle_ID", direction="backward")
    merged = merged.sort_values("_order")
    km = merged["Start_Odometer"].astype(float) - merged["Odometer_At_Service"].astype(float)
    return pd.Series(km.to_numpy(), index=df.index)


def _comment_sentiment(df: pd.DataFrame) -> pd.Series:
    db = mongo.get_db()
    if db is None:
        return pd.Series(np.nan, index=df.index)
    docs = db.rating_comments.find({}, {"_id": 0, "rating_id": 1, "sentiment.compound": 1})
    by_rating = {d["rating_id"]: d.get("sentiment", {}).get("compound") for d in docs}
    return df["Rating_ID"].map(by_rating).astype(float)


def time_split(df: pd.DataFrame, time_col: str, test_share: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Older rows for training, newest rows for testing (never a random split on time data)."""
    df = df.sort_values(time_col)
    cut = int(len(df) * (1 - test_share))
    return df.iloc[:cut], df.iloc[cut:]


def today_local() -> date:
    return datetime.now(timezone.utc).astimezone(IST).date()


def yesterday_local() -> date:
    return today_local() - timedelta(days=1)
