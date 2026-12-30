"""Booking flow (Section 8.5), cancellation, trip start/completion and booking views."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import jwt
from bson import ObjectId
from bson.errors import InvalidId

from app.config import settings
from app.db import mongo, mysql
from app.db.mysql import DbRuleError, call_proc
from app.errors import ApiError, from_db_code
from app.services import alternatives, audit, availability, driver_assignment, policy, pricing, rating_rules
from app.util import now_utc, ser, to_naive_utc

PRICE_TOLERANCE = 0.02  # re-priced quote may differ by at most 2 %


# ------------------------------------------------------------------ quotes
def load_quote(quote_ref: str) -> dict[str, Any]:
    """Fetch a stored quote (MongoDB, or a signed token made while Mongo was down)."""
    if quote_ref.startswith("jwt:"):
        try:
            doc = jwt.decode(quote_ref[4:], settings.jwt_secret, algorithms=["HS256"])["q"]
        except jwt.ExpiredSignatureError as exc:
            raise ApiError(409, "QUOTE_EXPIRED", "This price quote has expired. Please search again.") from exc
        except jwt.InvalidTokenError as exc:
            raise ApiError(404, "QUOTE_NOT_FOUND", "Quote not found.") from exc
        doc["_id"] = None
    else:
        db = mongo.get_db()
        if db is None:
            raise ApiError(503, "QUOTES_UNAVAILABLE", "Quotes cannot be loaded right now. Please search again.")
        try:
            doc = db.quote_events.find_one({"_id": ObjectId(quote_ref)})
        except InvalidId as exc:
            raise ApiError(404, "QUOTE_NOT_FOUND", "Quote not found.") from exc
        if doc is None:
            raise ApiError(404, "QUOTE_NOT_FOUND", "Quote not found.")
    for key in ("created_at", "valid_until"):
        doc[key] = _dt(doc[key])
    for key in ("start", "end"):
        doc["request"][key] = _dt(doc["request"][key])
    return doc


def _dt(v: Any) -> datetime:
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return to_naive_utc(v)


def check_quote_owner(doc: dict[str, Any], customer_id: int | None) -> None:
    if doc.get("customer_id") not in (None, customer_id):
        raise ApiError(403, "QUOTE_NOT_YOURS", "This quote belongs to another customer.")


def quote_view(doc: dict[str, Any]) -> dict[str, Any]:
    req = doc["request"]
    vehicle = mysql.fetch_one("SELECT Vehicle_ID, Type, Seating_Cap, Fuel_Type, Vehicle_Condition, Age_Years "
                              "FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": doc["vehicle_id"]})
    names = {int(r["Branch_ID"]): r["Branch_Name"] for r in mysql.fetch_all("SELECT Branch_ID, Branch_Name FROM Branch")}
    driver_name = None
    if doc.get("driver_id"):
        driver_name = mysql.scalar("SELECT Name FROM Driver WHERE Driver_ID = :d", {"d": doc["driver_id"]})
    return {
        "quote_ref": str(doc["_id"]) if doc.get("_id") else None, "vehicle_id": doc["vehicle_id"],
        "vehicle": vehicle, "price": doc["shown_price"], "price_breakdown": doc["breakdown"],
        "explanation": doc.get("explanation"), "expected_value_score": doc.get("expected_value_score"),
        "valid_until": doc["valid_until"], "expired": doc["valid_until"] < now_utc(),
        "request": {**req, "pickup_branch_name": names.get(req["pickup_branch_id"]),
                    "drop_branch_name": names.get(req["drop_branch_id"])},
        "driver_name": driver_name, "converted": doc.get("converted", False),
    }


# ------------------------------------------------------------------ create
def create_booking(customer_id: int, quote_ref: str, vehicle_id: int, driver_requested: bool,
                   accepted_price: float | None = None) -> dict[str, Any]:
    doc = load_quote(quote_ref)
    check_quote_owner(doc, customer_id)
    if doc["valid_until"] < now_utc():
        raise ApiError(409, "QUOTE_EXPIRED", "This price quote has expired. Please search again.")
    if int(doc["vehicle_id"]) != int(vehicle_id):
        raise ApiError(422, "QUOTE_MISMATCH", "The quote is for a different vehicle.")
    if doc.get("converted"):
        raise ApiError(409, "QUOTE_USED", "This quote has already been used for a booking.")
    req = doc["request"]
    treq = pricing.TripRequest(int(req["pickup_branch_id"]), int(req["drop_branch_id"]), req["start"], req["end"],
                               float(req["est_km"]), bool(driver_requested))

    driver = None
    if driver_requested:  # step 3: choose the driver now (the winner is audited)
        driver = driver_assignment.choose(treq.pickup, treq.drop, treq.start, treq.end)
        if driver is None:
            raise _smart_no(ApiError(409, "NO_DRIVER_AVAILABLE", "No driver is free for this trip any more."),
                            customer_id, vehicle_id, treq, float(doc["shown_price"]))

    vehicle = mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": vehicle_id})
    if vehicle is None:
        raise from_db_code("VEHICLE_NOT_FOUND")
    _, loyalty = pricing.loyalty_for(customer_id)
    res, _ = pricing.quote(vehicle, treq, loyalty, float(doc.get("expected_value_score") or 3.5),
                           driver.monthly_salary if driver else None, quoted_at=doc["created_at"])
    quoted = float(doc["shown_price"])
    changed = abs(res.price - quoted) / quoted > PRICE_TOLERANCE
    if changed and (accepted_price is None or abs(float(accepted_price) - res.price) > 0.01):
        raise ApiError(409, "PRICE_CHANGED", "The price has changed since you searched. Please confirm the new price.",
                       extra={"old_price": quoted, "new_price": res.price, "price_breakdown": res.breakdown})

    try:
        out = call_proc("sp_create_booking", [
            customer_id, vehicle_id, treq.pickup, treq.drop, treq.start, treq.end, treq.est_km,
            treq.driver_requested, driver.driver_id if driver else None, res.price,
            str(doc["_id"]) if doc.get("_id") else None], out_params=1)
    except DbRuleError as exc:
        raise _smart_no(from_db_code(exc.code), customer_id, vehicle_id, treq, res.price) from exc
    booking_id = int(out[0])

    if doc.get("_id"):
        db = mongo.get_db()
        if db is not None:
            db.quote_events.update_one({"_id": doc["_id"]}, {"$set": {"converted": True, "booking_id": booking_id}})
    audit.log("booking_created", "Booking", booking_id, actor_type="customer", actor_id=customer_id,
              after={"vehicle_id": vehicle_id, "price": res.price, "driver_id": driver.driver_id if driver else None,
                     "quote_ref": quote_ref if not quote_ref.startswith("jwt:") else "token"})
    detail = get_booking(booking_id)
    detail["price_breakdown"] = res.breakdown
    detail["explanation"] = res.explanation
    return detail


def _smart_no(err: ApiError, customer_id: int, vehicle_id: int, treq: pricing.TripRequest,
              price: float) -> ApiError:
    """Smart No: attach the closest bookings the database WOULD accept to a refusal."""
    base = availability.SearchRequest(pickup=treq.pickup, drop=treq.drop, start=treq.start, end=treq.end,
                                      est_km=treq.est_km, driver_requested=treq.driver_requested)
    alts = alternatives.suggest(customer_id, vehicle_id, base, price, err.code)
    if alts:
        err.extra["alternatives"] = ser(alts)
        audit.log("smart_no_offered", "Vehicle", vehicle_id, actor_type="customer", actor_id=customer_id,
                  after={"refusal": err.code, "suggested": [a["kind"] for a in alts]})
    return err


# ------------------------------------------------------------------ read
BOOKING_SELECT = """
SELECT b.Booking_ID, b.Customer_ID, c.Name AS Customer_Name, b.Vehicle_ID, v.Reg_No, v.Type, vt.Seating_Cap,
       v.Fuel_Type, v.Mileage_KM, b.Pickup_Branch_ID, pb.Branch_Name AS Pickup_Branch_Name, b.Drop_Branch_ID,
       db.Branch_Name AS Drop_Branch_Name, b.Start_Date, b.End_Date, b.Est_KM, b.Driver_Requested, b.Est_Price,
       b.Status, b.Payment_Status, b.Created_At, t.Trip_ID, t.Status AS Trip_Status, t.Driver_ID,
       d.Name AS Driver_Name, t.Start_Time, t.End_Time, t.Start_Odometer, t.End_Odometer, t.Distance_KM,
       t.Final_Price, t.Return_Requested_At, r.Rating_ID, r.Car_Score, r.Driver_Score, r.Value_Score
  FROM Booking b
  JOIN Customer c ON c.Customer_ID = b.Customer_ID
  JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID
  JOIN Vehicle_Type vt ON vt.Type = v.Type
  JOIN Branch pb ON pb.Branch_ID = b.Pickup_Branch_ID
  JOIN Branch db ON db.Branch_ID = b.Drop_Branch_ID
  JOIN Trip t ON t.Booking_ID = b.Booking_ID
  LEFT JOIN Driver d ON d.Driver_ID = t.Driver_ID
  LEFT JOIN Rating r ON r.Trip_ID = t.Trip_ID
"""


def booking_view(row: dict[str, Any]) -> dict[str, Any]:
    out = {k.lower(): v for k, v in row.items()}
    out["rated"] = row["Rating_ID"] is not None
    out["can_rate"] = row["Trip_Status"] == "Completed" and row["Rating_ID"] is None
    out["can_cancel"] = row["Status"] == "Reserved"
    out["can_request_return"] = row["Trip_Status"] == "InProgress" and row["Return_Requested_At"] is None
    if out["can_cancel"]:
        out["cancel_fee_if_now"] = cancel_fee_preview(row)
    return out


def cancel_fee_preview(row: dict[str, Any]) -> float:
    hours_left = (row["Start_Date"] - now_utc()).total_seconds() / 3600
    if hours_left >= policy.num("CANCEL_FREE_HOURS"):
        return 0.0
    return round(policy.num("CANCEL_FEE_PCT") * float(row["Est_Price"]), 2)


def get_booking(booking_id: int, customer_id: int | None = None) -> dict[str, Any]:
    row = mysql.fetch_one(BOOKING_SELECT + " WHERE b.Booking_ID = :b", {"b": booking_id})
    if row is None or (customer_id is not None and int(row["Customer_ID"]) != customer_id):
        raise ApiError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    return booking_view(row)


def list_customer_bookings(customer_id: int, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    rows = mysql.fetch_all(BOOKING_SELECT + " WHERE b.Customer_ID = :c ORDER BY b.Start_Date DESC LIMIT :l OFFSET :o",
                           {"c": customer_id, "l": limit, "o": offset})
    total = mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Customer_ID = :c", {"c": customer_id})
    return [booking_view(r) for r in rows], int(total)


def list_admin_bookings(branch_id: int | None, status: str | None, date_from: datetime | None,
                        date_to: datetime | None, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    where = (" WHERE (:br IS NULL OR b.Pickup_Branch_ID = :br OR b.Drop_Branch_ID = :br)"
             " AND (:st IS NULL OR b.Status = :st) AND (:df IS NULL OR b.Start_Date >= :df)"
             " AND (:dt IS NULL OR b.Start_Date < :dt)")
    params = {"br": branch_id, "st": status, "df": date_from, "dt": date_to}
    # Counter view: cars the customer says are back come first, then bookings starting closest to now.
    rows = mysql.fetch_all(BOOKING_SELECT + where + " ORDER BY (t.Status = 'InProgress' AND t.Return_Requested_At IS NOT NULL) DESC, ABS(TIMESTAMPDIFF(MINUTE, b.Start_Date, UTC_TIMESTAMP())), "
                           "b.Booking_ID LIMIT :l OFFSET :o",
                           {**params, "l": limit, "o": offset})
    total = mysql.scalar("SELECT COUNT(*) FROM Booking b" + where, params)
    return [booking_view(r) for r in rows], int(total)


# ------------------------------------------------------------------ cancel / start / complete
def cancel_booking(booking_id: int, customer_id: int) -> dict[str, Any]:
    try:
        fee = call_proc("sp_cancel_booking", [booking_id, customer_id], out_params=1)[0]
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    audit.log("booking_cancelled", "Booking", booking_id, actor_type="customer", actor_id=customer_id,
              after={"fee": float(fee)})
    out = get_booking(booking_id, customer_id)
    out["cancellation_fee"] = float(fee)
    return out


def request_return(booking_id: int, customer_id: int) -> dict[str, Any]:
    """The customer says the car is back; staff then check it and complete the trip (the bill is made there)."""
    try:
        call_proc("sp_request_return", [booking_id, customer_id])
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    audit.log("return_requested", "Booking", booking_id, actor_type="customer", actor_id=customer_id)
    return get_booking(booking_id, customer_id)


def trip_context(trip_id: int) -> dict[str, Any]:
    row = mysql.fetch_one(
        "SELECT t.*, b.Booking_ID, b.Pickup_Branch_ID, b.Drop_Branch_ID, b.Start_Date, b.End_Date, b.Est_KM, "
        "b.Est_Price, b.Vehicle_ID FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE t.Trip_ID = :t",
        {"t": trip_id})
    if row is None:
        raise from_db_code("TRIP_NOT_FOUND")
    return row


def start_trip(trip_id: int, odometer: int, staff_id: int) -> dict[str, Any]:
    ctx = trip_context(trip_id)
    try:
        call_proc("sp_start_trip", [trip_id, odometer, staff_id])
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    audit.log("trip_started", "Trip", trip_id, actor_type="staff", actor_id=staff_id, after={"odometer": odometer})
    return get_booking(int(ctx["Booking_ID"]))


def completion_preview(trip_id: int, end_odometer: int) -> dict[str, Any]:
    ctx = trip_context(trip_id)
    if ctx["Start_Odometer"] is None:
        raise from_db_code("TRIP_NOT_IN_PROGRESS")
    vehicle = mysql.fetch_one("SELECT * FROM Vehicle WHERE Vehicle_ID = :v", {"v": ctx["Vehicle_ID"]})
    actual = max(0, end_odometer - int(ctx["Start_Odometer"]))
    return pricing.completion_price(ctx, vehicle or {}, float(actual))


def complete_trip(trip_id: int, end_odometer: int, drop_branch: int, staff_id: int) -> dict[str, Any]:
    ctx = trip_context(trip_id)
    if ctx["Status"] != "InProgress":
        raise from_db_code("TRIP_NOT_IN_PROGRESS")
    if end_odometer < int(ctx["Start_Odometer"]):
        raise from_db_code("ODOMETER_INVALID")
    preview = completion_preview(trip_id, end_odometer)
    try:
        call_proc("sp_complete_trip", [trip_id, end_odometer, drop_branch, preview["final_price"]])
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    audit.log("trip_completed", "Trip", trip_id, actor_type="staff", actor_id=staff_id,
              after={"end_odometer": end_odometer, "drop_branch": drop_branch, **preview})
    actions = rating_rules.run_for_trip(trip_id)  # cheap checks right away
    out = get_booking(int(ctx["Booking_ID"]))
    out["final_price_breakdown"] = preview
    out["rule_actions"] = actions
    return out

