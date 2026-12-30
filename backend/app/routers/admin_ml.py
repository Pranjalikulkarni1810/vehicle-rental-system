"""Machine-learning admin: forecasts, model runs, retraining, price explanation, nightly job."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.config import settings
from app.db import mysql
from app.errors import ApiError
from app.jobs import nightly
from app.ml import data, forecast, rating_models, registry
from app.ml.train import train_all
from app.security import CurrentUser, require_admin
from app.services import policy, pricing
from app.util import ser, to_naive_utc

router = APIRouter(prefix="/api/admin", tags=["admin: machine learning"])
FORECAST_DAYS = 7


@router.get("/ml/forecast")
def get_forecast(branch_id: int | None = None, vehicle_class: str | None = None, history_days: int = Query(28, le=90),
                 _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    # The nightly job may not have run (e.g. the laptop was off): never show an expired or half-expired forecast.
    newest = mysql.scalar("SELECT MAX(Forecast_Date) FROM Demand_Forecast")
    if newest is None or newest < data.today_local() + timedelta(days=FORECAST_DAYS - 1):
        forecast.forecast_next(FORECAST_DAYS)
    fc = forecast.stored_forecast(branch_id, vehicle_class)
    hist = data.daily_demand(until=data.yesterday_local())
    if len(hist):
        since = data.yesterday_local() - timedelta(days=history_days - 1)
        hist = hist[hist["date"] >= since]
        if branch_id is not None:
            hist = hist[hist["branch_id"] == branch_id]
        if vehicle_class:
            hist = hist[hist["vehicle_class"] == vehicle_class]
    info = registry.latest_info("forecast")
    return ser({
        "forecast": [{k.lower(): v for k, v in r.items()} for r in fc],
        "actuals": hist.to_dict("records") if len(hist) else [],
        "metrics": info["metrics"] if info else None, "trained_at": info["trained_at"] if info else None,
        "synthetic_data": True,
    })


@router.get("/ml/runs")
def runs(model: str | None = None, limit: int = Query(30, le=200), _: CurrentUser = Depends(require_admin)
         ) -> dict[str, Any]:
    rows = mysql.fetch_all("SELECT * FROM ML_Model_Run WHERE (:m IS NULL OR Model_Name = :m) "
                           "ORDER BY Trained_At DESC, Run_ID DESC LIMIT :l", {"m": model, "l": limit})
    for r in rows:
        r["Metrics"] = json.loads(r["Metrics"]) if isinstance(r["Metrics"], str) else r["Metrics"]
    return ser({"items": [{k.lower(): v for k, v in r.items()} for r in rows], "models": registry.status(),
                "scheduler": scheduler_status(), "synthetic_data": True})


@router.post("/ml/retrain")
def retrain(_: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser(train_all())


@router.get("/ml/price-explain")
def price_explain(vehicle_id: int, start: datetime, end: datetime, est_km: float = Query(..., gt=0),
                  pickup_branch_id: int | None = None, drop_branch_id: int | None = None,
                  driver_requested: bool = False, customer_id: int | None = None,
                  _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    """Show the profit maximisation: every candidate multiplier with its price,
    booking probability and expected profit, and which one was chosen."""
    vehicle = mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": vehicle_id})
    if vehicle is None:
        raise ApiError(404, "VEHICLE_NOT_FOUND", "Vehicle not found.")
    s, e = to_naive_utc(start), to_naive_utc(end)
    if e <= s:
        raise ApiError(422, "END_BEFORE_START", "The end time must be after the start time.")
    pickup = pickup_branch_id or int(vehicle["Branch_ID"])
    req = pricing.TripRequest(pickup, drop_branch_id or pickup, s, e, est_km, driver_requested)
    prev, loyalty = pricing.loyalty_for(customer_id)
    stats = rating_models.vehicle_stats([vehicle_id])[vehicle_id]
    evs = stats["value"] or rating_models.DEFAULT_SCORE
    res, table = pricing.quote(vehicle, req, loyalty, evs)
    return ser({"vehicle": {"id": vehicle_id, "reg_no": vehicle["Reg_No"], "type": vehicle["Type"]},
                "request": {"pickup_branch_id": req.pickup, "drop_branch_id": req.drop, "start": s, "end": e,
                            "est_km": est_km, "driver_requested": driver_requested},
                "loyalty": {"previous_trips": prev, "rate": loyalty}, "expected_value_score": evs,
                "conversion_model_available": registry.load("conversion") is not None,
                "table": table, "chosen": res.as_dict(), "margin_floor": policy.num("TARGET_MARGIN_FLOOR")})


@router.post("/jobs/nightly")
def run_nightly(force: bool = False, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser(nightly.run(force=force, actor_id=user.id))


def scheduler_status() -> dict[str, Any]:
    from app import scheduler

    return {"enabled": settings.scheduler_enabled, "running": scheduler.is_running(),
            "next_run": scheduler.next_run(), "schedule": "daily at 02:00 Asia/Kolkata"}
