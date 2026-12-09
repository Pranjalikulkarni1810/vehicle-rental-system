"""Pricing service: collects the inputs from MySQL and calls the pure formula.

The arithmetic is in ``pricing_core.py`` (Section 8.3, steps 1-14). This file
answers the questions the formula needs:
  * what does this vehicle type cost us per km?   -> Vehicle_Type table
  * what is the demand multiplier m0?             -> Price_Factor table (default 1.00)
  * does this one-way trip help rebalance stock?  -> Demand_Forecast + current stock
  * how likely is a booking at each price?        -> conversion model (optional)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db import mysql
from app.ml import conversion, registry
from app.ml.data import quote_features
from app.services import geo, policy
from app.services.pricing_core import PriceInputs, PricePolicy, PriceResult, billing_days
from app.services.pricing_core import quote as core_quote
from app.util import local_date, now_utc


@dataclass
class TripRequest:
    pickup: int
    drop: int
    start: datetime  # naive UTC
    end: datetime
    est_km: float
    driver_requested: bool


def price_policy() -> PricePolicy:
    return PricePolicy.from_values(policy.num)


def type_costs() -> dict[str, dict[str, Any]]:
    """Per-type facts from the Vehicle_Type table (rates, costs, seats, class)."""
    rows = mysql.fetch_all("SELECT * FROM Vehicle_Type")
    return {r["Type"]: {"base_rate": float(r["Base_Rate"]), "op": float(r["Operating_Cost_Per_KM"]),
                        "reserve": float(r["Service_Reserve_Per_KM"]), "seats": int(r["Seating_Cap"]),
                        "class": r["Vehicle_Class"]}
            for r in rows}


def vehicle_class(vtype: str) -> str:
    """TwoWheeler / FourWheeler, read from the Vehicle_Type table (no hard-coded type names)."""
    cls = mysql.scalar("SELECT Vehicle_Class FROM Vehicle_Type WHERE Type = :t", {"t": vtype})
    return str(cls) if cls else "FourWheeler"


def rule_multiplier(branch: int, cls: str, start: datetime) -> float:
    m0 = mysql.scalar("SELECT Demand_Multiplier FROM Price_Factor WHERE Branch_ID = :b AND Vehicle_Class = :c "
                      "AND Valid_Date = :d", {"b": branch, "c": cls, "d": local_date(start)})
    return float(m0) if m0 is not None else 1.00


def relocation_helps(pickup: int, drop: int, cls: str, start: datetime) -> bool:
    """True if the drop branch is short and the pickup branch has spare stock that day."""
    if pickup == drop:
        return False
    rows = mysql.fetch_all(
        "SELECT s.Branch_ID, s.Available_Now, f.Predicted_Bookings FROM v_branch_stock s "
        "JOIN Demand_Forecast f ON f.Branch_ID = s.Branch_ID AND f.Vehicle_Class = s.Vehicle_Class "
        "WHERE s.Vehicle_Class = :c AND f.Forecast_Date = :d AND s.Branch_ID IN (:p, :q)",
        {"c": cls, "d": local_date(start), "p": pickup, "q": drop})
    by = {int(r["Branch_ID"]): (float(r["Available_Now"]), float(r["Predicted_Bookings"])) for r in rows}
    if pickup not in by or drop not in by:
        return False
    safety = policy.num("DEMAND_SAFETY_FACTOR")
    drop_free, drop_need = by[drop]
    pick_free, pick_need = by[pickup]
    return drop_free < drop_need * safety and pick_free > pick_need * safety + 1


def return_km(vehicle_id: int | None, req: TripRequest) -> float | None:
    """Road km of the return move a one-way booking would get (sp_create_booking step 9 plans it from the
    drop branch to where the car's next booking starts). 0 if that booking starts at the drop branch;
    None (= assume back to the pickup) if the car has no later booking or is unknown."""
    if req.pickup == req.drop or vehicle_id is None:
        return None
    nxt = mysql.scalar("SELECT Pickup_Branch_ID FROM Booking WHERE Vehicle_ID = :v AND Status IN ('Reserved','Active') "
                       "AND Start_Date >= :e ORDER BY Start_Date LIMIT 1", {"v": vehicle_id, "e": req.end})
    if nxt is None:
        return None
    return 0.0 if int(nxt) == req.drop else geo.road_km(req.drop, int(nxt))


def branch_avg_salary(branch: int) -> float:
    avg = mysql.scalar("SELECT AVG(Monthly_Salary) FROM Driver WHERE Branch_ID = :b AND Status = 'Active'",
                       {"b": branch})
    if avg is None:
        avg = mysql.scalar("SELECT AVG(Monthly_Salary) FROM Driver WHERE Status = 'Active'")
    return float(avg or 0)


def branch_name(branch: int) -> str:
    return str(mysql.scalar("SELECT Branch_Name FROM Branch WHERE Branch_ID = :b", {"b": branch}) or "this branch")


def build_inputs(vehicle: dict[str, Any], req: TripRequest, loyalty_rate: float, driver_salary: float | None,
                 costs: dict[str, dict[str, Any]] | None = None) -> PriceInputs:
    costs = costs or type_costs()
    c = costs[vehicle["Type"]]
    cls = c["class"]
    return PriceInputs(
        per_km_price=float(vehicle["Per_KM_Price_Basic"]), condition=vehicle["Vehicle_Condition"],
        # unknown year of manufacture -> treated as not old (no age discount)
        age_years=int(vehicle["Age_Years"]) if vehicle.get("Age_Years") is not None else 0,
        rating_multiplier=float(vehicle["Rating_Price_Multiplier"]),
        operating_cost_per_km=c["op"], service_reserve_per_km=c["reserve"], pickup=req.pickup, drop=req.drop,
        road_km=geo.road_km(req.pickup, req.drop), start=req.start, end=req.end, est_km=req.est_km,
        driver_requested=req.driver_requested,
        driver_monthly_salary=(driver_salary if driver_salary is not None else branch_avg_salary(req.pickup))
        if req.driver_requested else 0.0,
        loyalty_rate=loyalty_rate, demand_multiplier_rule=rule_multiplier(req.pickup, cls, req.start),
        relocation_helps=relocation_helps(req.pickup, req.drop, cls, req.start), pickup_name=branch_name(req.pickup),
        return_km=return_km(int(vehicle["Vehicle_ID"]) if vehicle.get("Vehicle_ID") is not None else None, req),
    )


def quote(vehicle: dict[str, Any], req: TripRequest, loyalty_rate: float, expected_value_score: float,
          driver_salary: float | None = None, use_model: bool = True, quoted_at: datetime | None = None,
          costs: dict[str, dict[str, Any]] | None = None) -> tuple[PriceResult, list[dict[str, Any]]]:
    """Price one vehicle for one request. Returns (result, multiplier table)."""
    inp = build_inputs(vehicle, req, loyalty_rate, driver_salary, costs)
    cls = vehicle.get("Vehicle_Class") or vehicle_class(vehicle["Type"])
    created = quoted_at or now_utc()

    def probabilities(ratios: list[float]) -> list[float]:
        rows = [quote_features(r, req.start, req.end, created, req.pickup, req.drop, cls, expected_value_score,
                               loyalty_rate) for r in ratios]
        return conversion.predict_many(rows) or []

    # Without a conversion model, fall back to the rule multiplier m0 (no grid search).
    use = use_model and registry.load(conversion.NAME) is not None
    return core_quote(inp, price_policy(), probabilities if use else None)


def loyalty_for(customer_id: int | None) -> tuple[int, float]:
    """(previous completed trips, loyalty rate); anonymous visitors get no discount."""
    if customer_id is None:
        return 0, 0.0
    trips = mysql.scalar("SELECT Previous_Trips FROM v_customer_stats WHERE Customer_ID = :c", {"c": customer_id})
    trips = int(trips or 0)
    return trips, policy.loyalty_rate(trips)


def completion_price(booking: dict[str, Any], vehicle: dict[str, Any], actual_km: float) -> dict[str, float]:
    """Final price = estimate + extra km above the billed km at 1.25 x the vehicle's km rate."""
    days = billing_days(booking["Start_Date"], booking["End_Date"])
    billed_km = max(float(booking["Est_KM"]), policy.num("MIN_KM_PER_DAY_BILLED") * days)
    extra_km = max(0.0, actual_km - billed_km)
    rate = float(vehicle["Per_KM_Price_Basic"]) * float(vehicle["Rating_Price_Multiplier"]) * 1.25
    overage = round(extra_km * rate, 2)
    return {"est_price": float(booking["Est_Price"]), "billed_km": billed_km, "actual_km": actual_km,
            "extra_km": extra_km, "overage_rate_per_km": round(rate, 2), "overage": overage,
            "final_price": round(float(booking["Est_Price"]) + overage, 2)}
