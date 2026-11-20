"""Dashboards for the admin (Section 8.7): KPIs, supply vs demand, ratings."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.db import mongo, mysql
from app.ml import rating_models, relocation
from app.ml.data import today_local
from app.security import CurrentUser, require_admin
from app.util import IST, ser, to_naive_utc

router = APIRouter(prefix="/api/admin/reports", tags=["admin: reports"])


def _range(d_from: date | None, d_to: date | None) -> tuple[date, date, datetime, datetime]:
    d_to = d_to or today_local()
    d_from = d_from or (d_to.replace(day=1) - timedelta(days=365)).replace(day=1)
    start = to_naive_utc(datetime.combine(d_from, time.min).replace(tzinfo=IST))
    end = to_naive_utc(datetime.combine(d_to + timedelta(days=1), time.min).replace(tzinfo=IST))
    return d_from, d_to, start, end


@router.get("/kpi")
def kpi(d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
        branch_id: int | None = None, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    d_from, d_to, start, end = _range(d_from, d_to)
    monthly = mysql.fetch_all(
        "SELECT Month, SUM(Revenue) AS revenue, SUM(Operating_Cost) AS operating_cost, SUM(Driver_Cost) AS driver_cost, "
        "SUM(Maintenance_Cost) AS maintenance_cost, SUM(Relocation_Cost) AS relocation_cost, SUM(Profit) AS profit "
        "FROM v_profit_monthly WHERE Month BETWEEN :mf AND :mt AND (:b IS NULL OR Branch_ID = :b) "
        "GROUP BY Month ORDER BY Month",
        {"mf": d_from.strftime("%Y-%m"), "mt": d_to.strftime("%Y-%m"), "b": branch_id})
    for m in monthly:
        rev = float(m["revenue"] or 0)
        m["margin_pct"] = round(100 * float(m["profit"] or 0) / rev, 2) if rev else None
    revenue = sum(float(m["revenue"] or 0) for m in monthly)
    profit = sum(float(m["profit"] or 0) for m in monthly)
    params = {"s": start, "e": end, "b": branch_id}
    counts = mysql.fetch_one(
        "SELECT COUNT(*) AS bookings, SUM(Status = 'Cancelled') AS cancelled, SUM(Status = 'Completed') AS completed "
        "FROM Booking WHERE Start_Date >= :s AND Start_Date < :e AND (:b IS NULL OR Pickup_Branch_ID = :b)", params) or {}
    by_branch = mysql.fetch_all(
        "SELECT br.Branch_ID AS branch_id, br.Branch_Name AS branch_name, COUNT(b.Booking_ID) AS bookings "
        "FROM Branch br LEFT JOIN Booking b ON b.Pickup_Branch_ID = br.Branch_ID AND b.Start_Date >= :s "
        "AND b.Start_Date < :e AND b.Status <> 'Cancelled' GROUP BY br.Branch_ID, br.Branch_Name ORDER BY br.Branch_ID",
        params)
    # utilization = rented vehicle-hours / available vehicle-hours in the period
    rented = mysql.scalar(
        "SELECT COALESCE(SUM(TIMESTAMPDIFF(MINUTE, GREATEST(Start_Date, :s), LEAST(End_Date, :e))), 0) / 60 "
        "FROM Booking WHERE Status IN ('Completed','Active') AND Start_Date < :e AND End_Date > :s "
        "AND (:b IS NULL OR Pickup_Branch_ID = :b)", params)
    fleet = mysql.scalar("SELECT COUNT(*) FROM Vehicle WHERE Status <> 'Retired' AND (:b IS NULL OR Branch_ID = :b)",
                         {"b": branch_id})
    hours = (end - start).total_seconds() / 3600
    lost = None
    db = mongo.get_db()
    if db is not None:
        q: dict[str, Any] = {"requested_start": {"$gte": start.replace(tzinfo=timezone.utc),
                                                 "$lt": end.replace(tzinfo=timezone.utc)}}
        if branch_id is not None:
            q["branch_id"] = branch_id
        lost = db.lost_demand.count_documents(q)
    return ser({
        "from": d_from, "to": d_to, "branch_id": branch_id,
        "revenue": round(revenue, 2), "profit": round(profit, 2),
        "margin_pct": round(100 * profit / revenue, 2) if revenue else None,
        "utilization_pct": round(100 * float(rented or 0) / (int(fleet) * hours), 2) if fleet and hours else None,
        "bookings": int(counts.get("bookings") or 0), "completed": int(counts.get("completed") or 0),
        "cancelled": int(counts.get("cancelled") or 0), "lost_demand": lost,
        "monthly": monthly, "bookings_by_branch": by_branch, "synthetic_data": True,
    })


@router.get("/supply-demand")
def supply_demand(branch_id: int | None = None, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    stock = mysql.fetch_all(
        "SELECT s.Branch_ID AS branch_id, br.Branch_Name AS branch_name, s.Vehicle_Class AS vehicle_class, "
        "s.Total AS total, s.Available_Now AS available_now, "
        "IF(s.Vehicle_Class = 'TwoWheeler', br.Capacity_TwoWheeler, br.Capacity_FourWheeler) AS capacity "
        "FROM v_branch_stock s JOIN Branch br ON br.Branch_ID = s.Branch_ID WHERE (:b IS NULL OR s.Branch_ID = :b) "
        "ORDER BY s.Branch_ID, s.Vehicle_Class", {"b": branch_id})
    fc = mysql.fetch_all(
        "SELECT Branch_ID AS branch_id, Vehicle_Class AS vehicle_class, Forecast_Date AS date, "
        "Predicted_Bookings AS predicted FROM Demand_Forecast WHERE Forecast_Date >= :d "
        "AND (:b IS NULL OR Branch_ID = :b) ORDER BY Forecast_Date", {"d": today_local(), "b": branch_id})
    tomorrow = today_local() + timedelta(days=1)
    for s in stock:
        s["forecast_tomorrow"] = next((float(f["predicted"]) for f in fc if f["branch_id"] == s["branch_id"]
                                       and f["vehicle_class"] == s["vehicle_class"] and f["date"] == tomorrow), None)
    drivers = mysql.fetch_all(
        "SELECT br.Branch_ID AS branch_id, br.Branch_Name AS branch_name, br.Capacity_Driver AS capacity, "
        "SUM(d.Status = 'Active') AS active, SUM(d.Status = 'Active' AND d.Availability = 'Available') AS available "
        "FROM Branch br LEFT JOIN Driver d ON d.Branch_ID = br.Branch_ID GROUP BY br.Branch_ID ORDER BY br.Branch_ID")
    return ser({"stock": stock, "forecast": fc, "drivers": drivers, "relocation": relocation.latest_summary()})


@router.get("/ratings")
def ratings(vehicle_id: int | None = None, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    monthly = mysql.fetch_all(
        "SELECT DATE_FORMAT(r.Created_At, '%Y-%m') AS month, ROUND(AVG(r.Car_Score), 2) AS car, "
        "ROUND(AVG(r.Driver_Score), 2) AS driver, ROUND(AVG(r.Value_Score), 2) AS value, COUNT(*) AS n "
        "FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID JOIN Booking b ON b.Booking_ID = t.Booking_ID "
        "WHERE (:v IS NULL OR b.Vehicle_ID = :v) GROUP BY month ORDER BY month", {"v": vehicle_id})
    worst = mysql.fetch_all(
        "SELECT b.Vehicle_ID AS vehicle_id, v.Reg_No AS reg_no, v.Type AS type, v.Status AS status, "
        "ROUND(AVG(r.Car_Score), 2) AS avg_car, ROUND(AVG(r.Value_Score), 2) AS avg_value, COUNT(*) AS n "
        "FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID JOIN Booking b ON b.Booking_ID = t.Booking_ID "
        "JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID GROUP BY b.Vehicle_ID, v.Reg_No, v.Type, v.Status "
        "HAVING COUNT(*) >= 5 ORDER BY avg_car LIMIT 10")
    flags = mysql.fetch_all("SELECT Flag_Type AS flag_type, Status AS status, COUNT(*) AS n FROM Entity_Flag "
                            "GROUP BY Flag_Type, Status ORDER BY Flag_Type")
    comments = []
    db = mongo.get_db()
    if db is not None:
        q = {"vehicle_id": vehicle_id} if vehicle_id else {}
        comments = [ser(d) for d in db.rating_comments.find(q, {"_id": 0}).sort("created_at", -1).limit(10)]
    return ser({"monthly": monthly, "lowest_vehicles": worst, "flags": flags,
                "predicted_vs_actual": rating_models.predicted_vs_actual(250), "recent_comments": comments,
                "note": "Predicted scores come from a model trained on synthetic data."})
