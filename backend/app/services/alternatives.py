"""Smart No: when the database refuses a booking, offer the closest bookings it WOULD accept.

The refusal comes from a trigger or procedure (VEHICLE_OVERLAP, VEHICLE_NOT_AVAILABLE, SERVICE_DUE, ...).
Instead of a dead end we search for the nearest requests that pass every rule ("constraint repair"):
  1. the same car, moved just after (or before) the booking that blocks it,
  2. another car of the same type at the same time,
  3. without the driver, if the driver was the problem,
  4. the cheapest car of another type in the same class.
Every suggestion is a real quote from the normal search, so it can be booked with one click.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from app.db import mysql
from app.services import availability
from app.services.availability import SearchRequest
from app.util import now_utc

# refusal codes we can repair by changing car, time or driver
REPAIRABLE = {"VEHICLE_OVERLAP", "VEHICLE_NOT_AVAILABLE", "VEHICLE_NOT_AT_PICKUP", "SERVICE_DUE",
              "NO_DRIVER_AVAILABLE", "DRIVER_OVERLAP", "DRIVER_MONTH_LIMIT", "DRIVER_HOURS_LIMIT",
              "DRIVER_NOT_AT_PICKUP"}
GAP = timedelta(hours=1)   # cleaning / hand-over gap between two bookings of one car
MAX_SHIFT = timedelta(days=2)
LIMIT = 4


def _round_up_30(dt: datetime) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    extra = (30 - dt.minute % 30) % 30
    return dt + timedelta(minutes=extra)


def _shift_text(delta: timedelta) -> str:
    mins = int(abs(delta.total_seconds()) // 60)
    h, m = divmod(mins, 60)
    txt = (f"{h} h" if h else "") + (f" {m} min" if m else "")
    return txt.strip() + (" later" if delta.total_seconds() > 0 else " earlier")


def _quotes(req: SearchRequest, customer_id: int) -> list[dict[str, Any]]:
    try:
        return availability.search(req, customer_id).get("results", [])
    except Exception:  # a suggestion must never break the error response
        return []


def _alt(kind: str, label: str, r: dict[str, Any], req: SearchRequest, base_price: float | None) -> dict[str, Any]:
    return {"kind": kind, "label": label, "quote_ref": r["quote_ref"], "price": r["price"],
            "price_diff": round(r["price"] - base_price, 2) if base_price is not None else None,
            "start": req.start, "end": req.end, "vehicle": r["vehicle"], "driver_included": r["driver_included"]}


def suggest(customer_id: int, vehicle_id: int, base: SearchRequest, base_price: float | None,
            code: str) -> list[dict[str, Any]]:
    if code not in REPAIRABLE:
        return []
    car = mysql.fetch_one("SELECT Type, Vehicle_Class FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": vehicle_id})
    if car is None:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(kind: str, label: str, r: dict[str, Any], req: SearchRequest) -> None:
        key = f'{r["vehicle"]["id"]}@{req.start}'
        if key not in seen and len(out) < LIMIT:
            seen.add(key)
            out.append(_alt(kind, label, r, req, base_price))

    driver_problem = code.startswith("DRIVER") or code == "NO_DRIVER_AVAILABLE"
    duration = base.end - base.start

    # 1) the same car, just after / before the booking that blocks it
    if not driver_problem:
        blocks = mysql.fetch_all(
            "SELECT Start_Date, End_Date FROM Booking WHERE Vehicle_ID = :v AND Status IN ('Reserved','Active') "
            "AND Start_Date < :e AND End_Date > :s ORDER BY Start_Date", {"v": vehicle_id, "s": base.start, "e": base.end})
        if blocks:
            tries = [_round_up_30(max(b["End_Date"] for b in blocks) + GAP)]
            earlier_end = min(b["Start_Date"] for b in blocks) - GAP
            if earlier_end - duration > now_utc() + timedelta(hours=1):
                tries.append((earlier_end - duration).replace(minute=0, second=0))
            for start in tries:
                if abs(start - base.start) > MAX_SHIFT:
                    continue
                req = replace(base, start=start, end=start + duration, vehicle_type=car["Type"], sort="price_asc")
                same = [r for r in _quotes(req, customer_id) if r["vehicle"]["id"] == vehicle_id]
                if same:
                    add("same_car_new_time", f"This same car, {_shift_text(start - base.start)}", same[0], req)

    # 2) the same car without a driver (if the driver was the problem)
    if driver_problem and base.driver_requested:
        req = replace(base, driver_requested=False, vehicle_type=car["Type"], sort="price_asc")
        same = [r for r in _quotes(req, customer_id) if r["vehicle"]["id"] == vehicle_id]
        if same:
            add("no_driver", "This same car, same time, without a driver", same[0], req)

    # 3) another car of the same type, same time
    req = replace(base, vehicle_type=car["Type"], sort="best_value")
    for r in [r for r in _quotes(req, customer_id) if r["vehicle"]["id"] != vehicle_id][:2]:
        add("similar_car", f"Another {car['Type']}, same time", r, req)

    # 4) the cheapest car of another type in the same class
    req = replace(base, vehicle_class=car["Vehicle_Class"], vehicle_type=None, sort="price_asc")
    other = [r for r in _quotes(req, customer_id) if r["vehicle"]["type"] != car["Type"]]
    if other:
        add("other_type", f"A {other[0]['vehicle']['type']} instead, same time", other[0], req)
    return out
