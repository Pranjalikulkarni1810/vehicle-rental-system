"""Vehicle search (Section 8.2): find, price, rank and remember quotes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.config import settings
from app.db import mongo, mysql
from app.errors import ApiError
from app.ml import rating_models
from app.services import driver_assignment, policy, pricing
from app.services.pricing_core import billing_days
from app.util import iso, local_dt, now_utc

QUOTE_VALID_MINUTES = 15
MAX_RESULTS = 20
SORTS = ("best_value", "price_asc", "price_desc", "rating_desc")


@dataclass
class SearchRequest:
    pickup: int
    drop: int
    start: datetime  # naive UTC
    end: datetime
    est_km: float
    driver_requested: bool = False
    vehicle_class: str | None = None
    vehicle_type: str | None = None
    min_seats: int = 1
    min_price: float | None = None
    max_price: float | None = None
    sort: str = "best_value"

    def as_doc(self) -> dict[str, Any]:
        return {"vehicle_class": self.vehicle_class, "type": self.vehicle_type, "seats": self.min_seats,
                "pickup_branch_id": self.pickup, "drop_branch_id": self.drop, "start": self.start, "end": self.end,
                "est_km": self.est_km, "driver": self.driver_requested, "min_price": self.min_price,
                "max_price": self.max_price}


def validate(req: SearchRequest) -> None:
    now = now_utc()
    if req.start < now + timedelta(hours=1):
        raise ApiError(422, "START_TOO_SOON", "The trip must start at least 1 hour from now.")
    if req.end <= req.start:
        raise ApiError(422, "END_BEFORE_START", "The end time must be after the start time.")
    if req.end - req.start > timedelta(days=30):
        raise ApiError(422, "TOO_LONG", "A booking can be at most 30 days long.")
    if req.est_km <= 0 or req.est_km > 10000:
        raise ApiError(422, "BAD_KM", "Estimated kilometres must be between 1 and 10,000.")
    if req.sort not in SORTS:
        raise ApiError(422, "BAD_SORT", f"Sort must be one of {', '.join(SORTS)}.")
    if req.vehicle_type and not mysql.scalar("SELECT COUNT(*) FROM Vehicle_Type WHERE Type = :t", {"t": req.vehicle_type}):
        raise ApiError(422, "BAD_TYPE", "Unknown vehicle type.")
    if req.vehicle_class and req.vehicle_class not in ("TwoWheeler", "FourWheeler"):
        raise ApiError(422, "BAD_CLASS", "Vehicle class must be TwoWheeler or FourWheeler.")
    if req.driver_requested and class_of_request(req) == "TwoWheeler":
        raise ApiError(422, "NO_DRIVER_FOR_TWO_WHEELER", "Drivers are only offered with four-wheelers.")
    found = mysql.scalar("SELECT COUNT(*) FROM Branch WHERE Branch_ID IN (:p, :d)", {"p": req.pickup, "d": req.drop})
    if int(found) != (1 if req.pickup == req.drop else 2):
        raise ApiError(422, "BRANCH_NOT_FOUND", "Unknown pickup or drop branch.")


# One SQL query does the whole availability check (step 2 of 8.2).
CANDIDATES_SQL = """
SELECT vs.*
  FROM v_vehicle_status vs
 WHERE vs.Status = 'Available'
   AND vs.Vehicle_Condition <> 'Poor'
   AND (:cls IS NULL OR vs.Vehicle_Class = :cls)
   AND (:vtype IS NULL OR vs.Type = :vtype)
   AND vs.Seating_Cap >= :seats
   AND fn_vehicle_branch_at(vs.Vehicle_ID, :start) = :pickup
   -- no live booking overlaps the requested window
   AND NOT EXISTS (SELECT 1 FROM Booking b
                    WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Status IN ('Reserved','Active')
                      AND b.Start_Date < :end AND b.End_Date > :start)
   -- not still out on an overdue trip
   AND NOT EXISTS (SELECT 1 FROM Booking b
                    WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Status = 'Active' AND b.End_Date <= UTC_TIMESTAMP())
   -- UNIQUE(Vehicle_ID, Start_Date) also covers cancelled rows, so skip an exact clash
   AND NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Start_Date = :start)
   -- a later booking of this car must start where this trip ends, unless an approved return move
   -- takes it back from the drop branch after this trip, or there is a free day after this trip to
   -- drive it back (sp_create_booking then plans that move; same rule as its step 7)
   AND (COALESCE((SELECT b.Pickup_Branch_ID FROM Booking b
                   WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Status IN ('Reserved','Active') AND b.Start_Date >= :end
                   ORDER BY b.Start_Date LIMIT 1), :drop) = :drop
        OR EXISTS (SELECT 1 FROM Relocation_Plan rp WHERE rp.Vehicle_ID = vs.Vehicle_ID AND rp.Status = 'Approved'
                     AND rp.From_Branch_ID = :drop AND rp.Planned_Date > DATE(:end))
        OR (SELECT MIN(b.Start_Date) FROM Booking b
             WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Status IN ('Reserved','Active') AND b.Start_Date >= :end)
           >= fn_return_ready_by(:end))
   AND vs.KMs_To_Service >= :km + :buffer
   AND vs.Days_To_Service >= 0
 ORDER BY vs.Vehicle_ID
"""


def candidates(req: SearchRequest) -> list[dict[str, Any]]:
    return mysql.fetch_all(CANDIDATES_SQL, {
        "cls": req.vehicle_class, "vtype": req.vehicle_type, "seats": req.min_seats, "pickup": req.pickup,
        "drop": req.drop, "start": req.start, "end": req.end, "km": req.est_km,
        "buffer": policy.num("SERVICE_BUFFER_KM")})


def class_of_request(req: SearchRequest) -> str:
    if req.vehicle_class:
        return req.vehicle_class
    if req.vehicle_type:
        return pricing.vehicle_class(req.vehicle_type)
    return "FourWheeler"


def lost(req: SearchRequest, reason: str) -> None:
    mongo.safe_insert("lost_demand", {"branch_id": req.pickup, "vehicle_class": class_of_request(req),
                                      "requested_start": req.start.replace(tzinfo=timezone.utc), "reason": reason,
                                      "created_at": datetime.now(timezone.utc)})


def mask_reg(reg: str) -> str:
    """KA03MK4821 -> KA03****21 (customers do not need the full number before booking)."""
    return reg[:4] + "*" * max(0, len(reg) - 6) + reg[-2:] if len(reg) > 6 else reg


def store_quote(customer_id: int | None, req: SearchRequest, vehicle: dict[str, Any], res: Any,
                evs: float, loyalty: float, driver_id: int | None) -> tuple[str, datetime]:
    """Save the quote in Mongo; if Mongo is down, return a signed token instead (degraded mode)."""
    created = datetime.now(timezone.utc).replace(microsecond=0)
    valid_until = created + timedelta(minutes=QUOTE_VALID_MINUTES)
    doc = {"customer_id": customer_id, "request": req.as_doc(), "vehicle_id": int(vehicle["Vehicle_ID"]),
           "breakdown": res.breakdown, "demand_multiplier": res.demand_multiplier, "shown_price": res.price,
           "list_price": res.list_price, "price_ratio": res.price_ratio, "cost": res.cost, "loyalty_rate": loyalty,
           "expected_value_score": evs, "explanation": res.explanation, "driver_id": driver_id,
           "converted": False, "booking_id": None, "created_at": created, "valid_until": valid_until,
           "source": "api"}
    ref = mongo.safe_insert("quote_events", doc)
    if ref is None:
        token = jwt.encode({"q": _jsonable(doc), "exp": valid_until}, settings.jwt_secret, algorithm="HS256")
        ref = "jwt:" + token
    return ref, valid_until.replace(tzinfo=None)


def _jsonable(doc: dict[str, Any]) -> dict[str, Any]:
    from app.util import ser

    return ser(doc)


def search(req: SearchRequest, customer_id: int | None) -> dict[str, Any]:
    validate(req)
    cands = candidates(req)
    if not cands:
        lost(req, "NO_VEHICLE")
        return {"results": [], "lost_reason": "NO_VEHICLE"}

    driver = None
    if req.driver_requested:
        driver = driver_assignment.choose(req.pickup, req.drop, req.start, req.end, write_audit=False)
        if driver is None:
            lost(req, "NO_DRIVER")
            return {"results": [], "lost_reason": "NO_DRIVER"}

    prev_trips, loyalty = pricing.loyalty_for(customer_id)
    costs = pricing.type_costs()
    vstats = rating_models.vehicle_stats([int(c["Vehicle_ID"]) for c in cands])
    days = billing_days(req.start, req.end)
    hour = local_dt(req.start).hour
    one_way = req.pickup != req.drop

    priced: list[dict[str, Any]] = []
    # First pass: price at ratio 1.0 to estimate value scores, then price for real with that score.
    feature_rows = [rating_models.trip_feature_row(c, vstats[int(c["Vehicle_ID"])], 1.0, req.est_km, days, one_way,
                                                   hour) for c in cands]
    evs_list = rating_models.expected_value_scores(feature_rows)
    treq = pricing.TripRequest(req.pickup, req.drop, req.start, req.end, req.est_km, req.driver_requested)
    for c, row, evs in zip(cands, feature_rows, evs_list, strict=True):
        res, _ = pricing.quote(c, treq, loyalty, evs, driver.monthly_salary if driver else None, costs=costs)
        # refine the value score with the real market price ratio of this quote
        base = costs[c["Type"]]["base_rate"] * res.breakdown["billed_km"] * res.breakdown["duration_factor"]
        ratio = res.price / (base + res.breakdown["driver_charge"]) if base else 1.0
        evs = rating_models.expected_value_scores([dict(row, price_ratio=ratio)])[0]
        priced.append({"vehicle": c, "res": res, "evs": evs})

    in_range = [p for p in priced
                if (req.min_price is None or p["res"].price >= req.min_price)
                and (req.max_price is None or p["res"].price <= req.max_price)]
    if not in_range:
        lost(req, "PRICE_FILTER")
        return {"results": [], "lost_reason": "PRICE_FILTER"}

    ranked = rank(in_range, vstats, req.sort)[:MAX_RESULTS]
    results = []
    for p in ranked:
        c, res = p["vehicle"], p["res"]
        ref, valid_until = store_quote(customer_id, req, c, res, p["evs"], loyalty, driver.driver_id if driver else None)
        st = vstats[int(c["Vehicle_ID"])]
        results.append({
            "vehicle": {"id": int(c["Vehicle_ID"]), "reg_no": mask_reg(c["Reg_No"]), "type": c["Type"],
                        "seats": int(c["Seating_Cap"]), "fuel": c["Fuel_Type"],
                        "age_years": int(c["Age_Years"]) if c["Age_Years"] is not None else None,
                        "condition": c["Vehicle_Condition"], "km_to_service": int(c["KMs_To_Service"]),
                        "vehicle_class": c["Vehicle_Class"]},
            "expected_value_score": p["evs"], "avg_car_score": round(st["car"], 2) if st["car"] else None,
            "rating_count": st["n"], "price": res.price, "price_breakdown": res.breakdown,
            "explanation": res.explanation, "quote_ref": ref, "valid_until": iso(valid_until),
            "driver_included": driver is not None, "driver_name": driver.name if driver else None,
        })
    return {"results": results, "lost_reason": None, "loyalty_rate": loyalty, "previous_trips": prev_trips}


def rank(items: list[dict[str, Any]], vstats: dict[int, dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if sort == "price_asc":
        return sorted(items, key=lambda p: (p["res"].price, int(p["vehicle"]["Vehicle_ID"])))
    if sort == "price_desc":
        return sorted(items, key=lambda p: (-p["res"].price, int(p["vehicle"]["Vehicle_ID"])))
    if sort == "rating_desc":
        return sorted(items, key=lambda p: (-(vstats[int(p["vehicle"]["Vehicle_ID"])]["car"] or 0),
                                            int(p["vehicle"]["Vehicle_ID"])))
    # best_value: 0.6 x value score/5 + 0.4 x (1 - price percentile)
    prices = sorted(p["res"].price for p in items)
    n = len(prices)

    def percentile(price: float) -> float:
        return 0.0 if n == 1 else prices.index(price) / (n - 1)

    for p in items:
        p["score"] = 0.6 * p["evs"] / 5 + 0.4 * (1 - percentile(p["res"].price))
    return sorted(items, key=lambda p: (-p["score"], int(p["vehicle"]["Vehicle_ID"])))
