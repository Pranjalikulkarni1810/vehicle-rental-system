"""Relocation Deals: a planned car move offered to customers as a cheap one-way trip.

A Relocation_Plan says "car X must go from branch A to branch B on day D" (the optimizer plans it from the
demand forecast, an admin plans it by hand, or a one-way booking needs the car back). The company can
move it with its own driver (sp_execute_relocation) OR offer it here: a customer drives it from A to B at
a discount. The company saves the driver's cost, the customer gets a cheap trip, the car still arrives.
"""
from __future__ import annotations

import math
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.db import mysql
from app.db.mysql import DbRuleError, call_proc
from app.errors import ApiError, from_db_code
from app.services import audit, availability, booking, pricing
from app.util import IST, now_utc

DEFAULT_DISCOUNT = 60   # % off the normal one-way price
DEAL_HOURS = 24         # the customer has a day to drive the car over
PICKUP_HOUR_IST = 9

DEAL_SELECT = """
SELECT d.*, rp.Vehicle_ID, rp.From_Branch_ID, rp.To_Branch_ID, rp.Planned_Date, rp.Distance_KM, rp.Reason,
       rp.Status AS Plan_Status, fb.City AS From_City, fb.Branch_Name AS From_Branch_Name, tb.City AS To_City,
       tb.Branch_Name AS To_Branch_Name, v.Reg_No, v.Type, vt.Seating_Cap, v.Fuel_Type, v.Vehicle_Condition,
       c.Name AS Customer_Name
  FROM Relocation_Deal d
  JOIN Relocation_Plan rp ON rp.Plan_ID = d.Plan_ID
  JOIN Branch fb ON fb.Branch_ID = rp.From_Branch_ID
  JOIN Branch tb ON tb.Branch_ID = rp.To_Branch_ID
  JOIN Vehicle v ON v.Vehicle_ID = rp.Vehicle_ID
  JOIN Vehicle_Type vt ON vt.Type = v.Type
  LEFT JOIN Booking b ON b.Booking_ID = d.Booking_ID
  LEFT JOIN Customer c ON c.Customer_ID = b.Customer_ID
"""


def deal_window(planned: Any) -> tuple[datetime, datetime]:
    """Pick-up at 09:00 IST on the planned day (or 2 h from now if that has passed); one day to drive."""
    local = datetime.combine(planned, time(PICKUP_HOUR_IST)).replace(tzinfo=IST)
    start = local.astimezone(timezone.utc).replace(tzinfo=None)
    earliest = now_utc() + timedelta(hours=2)
    if start < earliest:
        start = earliest.replace(minute=0, second=0) + timedelta(hours=1)
    return start, start + timedelta(hours=DEAL_HOURS)


def _round10(x: float) -> float:
    return float(math.ceil(x / 10.0) * 10)


def view(row: dict[str, Any], *, admin: bool = False) -> dict[str, Any]:
    out = {
        "deal_id": int(row["Deal_ID"]), "plan_id": int(row["Plan_ID"]), "status": row["Status"],
        "discount_pct": int(row["Discount_Pct"]), "normal_price": float(row["Normal_Price"]),
        "deal_price": float(row["Deal_Price"]), "you_save": round(float(row["Normal_Price"]) - float(row["Deal_Price"]), 2),
        "pickup_at": row["Pickup_At"], "drop_by": row["Drop_By"], "distance_km": float(row["Distance_KM"]),
        "from": {"id": int(row["From_Branch_ID"]), "city": row["From_City"], "name": row["From_Branch_Name"]},
        "to": {"id": int(row["To_Branch_ID"]), "city": row["To_City"], "name": row["To_Branch_Name"]},
        "vehicle": {"id": int(row["Vehicle_ID"]), "type": row["Type"], "seats": int(row["Seating_Cap"]),
                    "fuel": row["Fuel_Type"], "condition": row["Vehicle_Condition"],
                    "reg_no": row["Reg_No"] if admin else availability.mask_reg(row["Reg_No"])},
        "why": row["Reason"],
    }
    if admin:
        out.update({"plan_cost": float(row["Plan_Cost"]), "booking_id": row["Booking_ID"],
                    "customer_name": row["Customer_Name"], "plan_status": row["Plan_Status"],
                    "company_saving": round(float(row["Plan_Cost"]) + float(row["Deal_Price"]), 2)
                    if row["Status"] == "Taken" else None})
    return out


# ------------------------------------------------------------------ admin side
def offer(plan_id: int, discount_pct: int, admin_id: int) -> dict[str, Any]:
    plan = mysql.fetch_one("SELECT * FROM Relocation_Plan WHERE Plan_ID = :p", {"p": plan_id})
    if plan is None:
        raise from_db_code("PLAN_NOT_FOUND")
    if plan["Resource_Type"] != "Vehicle":
        raise ApiError(422, "DEAL_NEEDS_VEHICLE", "Only car moves can be offered to customers (not driver moves).")
    if plan["Status"] not in ("Proposed", "Approved"):
        raise ApiError(409, "PLAN_NOT_OPEN", "Only proposed or approved moves can be offered to customers.")
    if not 10 <= discount_pct <= 90:
        raise ApiError(422, "BAD_DISCOUNT", "The discount must be between 10 % and 90 %.")

    start, end = deal_window(plan["Planned_Date"])
    km = float(plan["Distance_KM"])
    req = availability.SearchRequest(pickup=int(plan["From_Branch_ID"]), drop=int(plan["To_Branch_ID"]),
                                     start=start, end=end, est_km=km)
    # same availability rules as a customer search: the car must be bookable for this one-way window
    vehicle = next((c for c in availability.candidates(req) if int(c["Vehicle_ID"]) == int(plan["Vehicle_ID"])), None)
    if vehicle is None:
        raise ApiError(409, "VEHICLE_NOT_AVAILABLE", "This car is not free for a one-way trip on the planned day.")
    res, _ = pricing.quote(vehicle, pricing.TripRequest(req.pickup, req.drop, start, end, km, False), 0.0, 3.5)
    normal = float(res.price)
    deal_price = min(normal, _round10(normal * (100 - discount_pct) / 100))

    with mysql.connect() as c:
        if plan["Status"] == "Proposed":
            mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved', Decided_By = :a WHERE Plan_ID = :p",
                          {"a": admin_id, "p": plan_id}, conn=c)
        try:
            deal_id = mysql.execute(
                "INSERT INTO Relocation_Deal (Plan_ID, Discount_Pct, Normal_Price, Deal_Price, Plan_Cost, Pickup_At, "
                "Drop_By, Offered_By) VALUES (:p, :d, :n, :dp, :pc, :s, :e, :a)",
                {"p": plan_id, "d": discount_pct, "n": normal, "dp": deal_price, "pc": plan["Cost"], "s": start,
                 "e": end, "a": admin_id}, conn=c)
        except IntegrityError as exc:  # uq_deal_one_open
            raise ApiError(409, "DEAL_ALREADY_OPEN", "This move is already offered to customers.") from exc
    audit.log("deal_offered", "Relocation_Deal", deal_id, actor_type="admin", actor_id=admin_id,
              after={"plan_id": plan_id, "discount_pct": discount_pct, "deal_price": deal_price})
    return get(deal_id, admin=True)


def offer_all(discount_pct: int, admin_id: int) -> dict[str, Any]:
    """Offer every open car move (today or later) that has no deal yet."""
    plans = mysql.fetch_all(
        "SELECT rp.Plan_ID FROM Relocation_Plan rp WHERE rp.Resource_Type = 'Vehicle' "
        "AND rp.Status IN ('Proposed','Approved') AND rp.Planned_Date >= DATE(CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '+05:30')) "
        "AND NOT EXISTS (SELECT 1 FROM Relocation_Deal d WHERE d.Plan_ID = rp.Plan_ID AND d.Status IN ('Open','Taken'))")
    offered, skipped = [], []
    for p in plans:
        try:
            offered.append(offer(int(p["Plan_ID"]), discount_pct, admin_id)["deal_id"])
        except ApiError as exc:
            skipped.append({"plan_id": int(p["Plan_ID"]), "reason": exc.message})
    return {"offered": offered, "skipped": skipped}


def withdraw(deal_id: int, admin_id: int) -> dict[str, Any]:
    n = mysql.execute("UPDATE Relocation_Deal SET Status = 'Withdrawn' WHERE Deal_ID = :d AND Status = 'Open'",
                      {"d": deal_id})
    if not n:
        raise ApiError(409, "DEAL_NOT_OPEN", "Only open deals can be withdrawn.")
    audit.log("deal_withdrawn", "Relocation_Deal", deal_id, actor_type="admin", actor_id=admin_id)
    return get(deal_id, admin=True)


def plan_manual_move(vehicle_id: int, to_branch: int, planned: Any, admin_id: int) -> int:
    """An admin plans a move by hand (same cost formula as the optimizer and sp_create_booking)."""
    v = mysql.fetch_one("SELECT v.Branch_ID, v.Status, vt.Operating_Cost_Per_KM FROM Vehicle v "
                        "JOIN Vehicle_Type vt ON vt.Type = v.Type WHERE v.Vehicle_ID = :v", {"v": vehicle_id})
    if v is None:
        raise from_db_code("VEHICLE_NOT_FOUND")
    if int(v["Branch_ID"]) == to_branch:
        raise ApiError(422, "SAME_BRANCH", "The car is already at that branch.")
    km = float(mysql.scalar("SELECT fn_road_km(:a, :b)", {"a": v["Branch_ID"], "b": to_branch}))
    cost = round(km * (float(v["Operating_Cost_Per_KM"]) + float(
        mysql.scalar("SELECT fn_policy_num('DRIVER_TRAVEL_COST_PER_KM')"))), 2)
    city = mysql.scalar("SELECT City FROM Branch WHERE Branch_ID = :b", {"b": to_branch})
    return mysql.execute(
        "INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, From_Branch_ID, To_Branch_ID, Planned_Date, "
        "Distance_KM, Cost, Reason, Status, Decided_By) VALUES ('Vehicle', :v, :f, :t, :d, :km, :c, :r, 'Approved', :a)",
        {"v": vehicle_id, "f": v["Branch_ID"], "t": to_branch, "d": planned, "km": km, "c": cost,
         "r": f"Planned by an admin: {city} needs more cars", "a": admin_id})


def admin_list(status: str | None) -> list[dict[str, Any]]:
    rows = mysql.fetch_all(DEAL_SELECT + " WHERE (:s IS NULL OR d.Status = :s) ORDER BY d.Created_At DESC LIMIT 200",
                           {"s": status})
    return [view(r, admin=True) for r in rows]


def get(deal_id: int, admin: bool = False) -> dict[str, Any]:
    row = mysql.fetch_one(DEAL_SELECT + " WHERE d.Deal_ID = :d", {"d": deal_id})
    if row is None:
        raise from_db_code("DEAL_NOT_FOUND")
    return view(row, admin=admin)


# ------------------------------------------------------------------ customer side
def open_deals() -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        DEAL_SELECT + " WHERE d.Status = 'Open' AND rp.Status = 'Approved' AND d.Pickup_At > :now "
        "ORDER BY d.Pickup_At, d.Discount_Pct DESC", {"now": now_utc() + timedelta(minutes=30)})
    return [view(r) for r in rows]


def take(deal_id: int, customer_id: int) -> dict[str, Any]:
    try:
        out = call_proc("sp_take_relocation_deal", [deal_id, customer_id], out_params=1)
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    booking_id = int(out[0])
    audit.log("deal_taken", "Relocation_Deal", deal_id, actor_type="customer", actor_id=customer_id,
              after={"booking_id": booking_id})
    return booking.get_booking(booking_id, customer_id)
