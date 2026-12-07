"""Deterministic demo scenario for docs/DEMO.md (run after the import).

    python -m app.seed.scenario_demo        (= make demo-reset; safe to re-run)

Scope: the CORE flow only (see CLAUDE.md "Current scope"): a customer books a car at the
BENGALURU branch (with a driver if wanted), branch staff start and complete the trip, the
customer rates it. The ML parts of the old scenario (Mumbai stock-out, relocation, demand
price factors, rating-rule demos) were removed.

It prepares:
  1. demo@rental.test (password Demo@1234) with no bookings;
  2. DEMO_CARS Bengaluru four-wheelers that are free for the next DEMO_DAYS days.

Making room: the dataset has future reservations for almost every car, so whatever the date
the demo cars may be busy. The scenario picks its cars the same way every run (the previous
run's cars first, then lowest Vehicle_ID) and CANCELS the dataset reservations of those cars
inside the demo window. Only plain imported reservations are touched (Reserved, no quote, trip
Scheduled without a driver); each one is tagged Quote_Ref = 'DEMO-FREED', and the next reset puts
exactly those rows back to Reserved / Scheduled with Quote_Ref NULL. A car whose blocking booking
is anything else is skipped.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.db import mongo, mysql
from app.db.mysql import DbRuleError
from app.security import hash_password
from app.services import policy
from app.util import IST, now_utc, ser

TAG = "DEMO-SCENARIO"  # rows inserted by older versions of the scenario (still cleaned up on reset)
FREED = "DEMO-FREED"   # Quote_Ref of dataset reservations cancelled to make room for the demo
DEMO_EMAIL, DEMO_PASSWORD = "demo@rental.test", "Demo@1234"
DEMO_NAME, DEMO_PHONE, DEMO_LICENCE = "Demo Customer", "+919999900001", "DL-00-000000-DEMO1"
# the licence cannot be edited (PATCH /api/auth/me), so it finds the demo customer even after a profile change
DEMO_MATCH = "(c.Email = :e OR c.Licence_No = :l)"
HOME_CITY = "Bengaluru"
DEMO_CARS = 2   # free four-wheelers at the home branch
DEMO_DAYS = 8   # how long they stay free (the rehearsal books up to 4 days ahead)


def branch_of(city: str) -> int:
    bid = mysql.scalar("SELECT MIN(Branch_ID) FROM Branch WHERE City = :c", {"c": city})
    if bid is None:
        raise RuntimeError(f"No branch in {city}; import the team dataset first")
    return int(bid)


def local(day: date, hour: int) -> datetime:
    """Bengaluru wall-clock time -> naive UTC."""
    return datetime.combine(day, datetime.min.time()).replace(tzinfo=IST).astimezone(timezone.utc).replace(
        tzinfo=None) + timedelta(hours=hour)


def today_local() -> date:
    return now_utc().replace(tzinfo=timezone.utc).astimezone(IST).date()


# ------------------------------------------------------------------ reset
def previous_demo() -> dict[str, Any]:
    db = mongo.get_db()
    doc = db.seed_info.find_one({"demo": {"$exists": True}}) if db is not None else None
    return (doc or {}).get("demo") or {}


def reset() -> list[int]:
    """Remove the demo customer's bookings (and what they caused), then restore the freed reservations.

    Returns the freed reservations that could NOT be restored (see restore_freed)."""
    undo_bookings()
    return restore_freed()


def undo_bookings() -> None:
    with mysql.connect() as c:
        rows = mysql.fetch_all(
            "SELECT b.Booking_ID, b.Vehicle_ID, t.Trip_ID, t.Start_Odometer, t.End_Odometer, t.Status AS Trip_Status "
            "FROM Booking b JOIN Trip t ON t.Booking_ID = b.Booking_ID LEFT JOIN Customer c "
            f"ON c.Customer_ID = b.Customer_ID WHERE b.Quote_Ref = :t OR {DEMO_MATCH}",
            {"t": TAG, "e": DEMO_EMAIL, "l": DEMO_LICENCE},
            conn=c)
        if not rows:
            return
        params = {f"b{i}": r["Booking_ID"] for i, r in enumerate(rows)}
        inlist = ", ".join(":" + k for k in params)
        trips = [int(r["Trip_ID"]) for r in rows]
        mysql.execute(f"DELETE r FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID WHERE t.Booking_ID IN ({inlist})",
                      params, conn=c)
        mysql.execute(f"DELETE FROM Trip WHERE Booking_ID IN ({inlist})", params, conn=c)
        mysql.execute(f"DELETE FROM Booking WHERE Booking_ID IN ({inlist})", params, conn=c)
        # a completed demo trip added km to the car; take them off again
        for r in rows:
            if r["Trip_Status"] == "Completed" and r["End_Odometer"] is not None and r["Start_Odometer"] is not None:
                mysql.execute("UPDATE Vehicle SET Mileage_KM = Mileage_KM - :km WHERE Vehicle_ID = :v",
                              {"km": int(r["End_Odometer"]) - int(r["Start_Odometer"]), "v": r["Vehicle_ID"]},
                              conn=c)
    db = mongo.get_db()
    if db is not None:
        db.rating_comments.delete_many({"trip_id": {"$in": trips}})


def restore_freed() -> list[int]:
    """Put every reservation the demo cancelled (Quote_Ref = FREED) back exactly as imported.

    One transaction per row: if someone booked the freed slot in the meantime, the overlap
    trigger refuses that row, which then stays cancelled and tagged (retried on the next reset)."""
    kept: list[int] = []
    for row in mysql.fetch_all("SELECT Booking_ID FROM Booking WHERE Quote_Ref = :f ORDER BY Booking_ID",
                               {"f": FREED}):
        bid = int(row["Booking_ID"])
        try:
            with mysql.connect() as c:
                mysql.execute("UPDATE Booking SET Status = 'Reserved', Quote_Ref = NULL WHERE Booking_ID = :b",
                              {"b": bid}, conn=c)
                mysql.execute("UPDATE Trip SET Status = 'Scheduled' WHERE Booking_ID = :b", {"b": bid}, conn=c)
        except DbRuleError:
            kept.append(bid)
    return kept


def demo_customer() -> int:
    """The demo account, with name, phone and email put back in case the demo edited the profile."""
    ids = mysql.fetch_all(f"SELECT c.Customer_ID FROM Customer c WHERE {DEMO_MATCH} ORDER BY c.Customer_ID",
                          {"e": DEMO_EMAIL, "l": DEMO_LICENCE})
    h = hash_password(DEMO_PASSWORD)
    params = {"n": DEMO_NAME, "p": DEMO_PHONE, "e": DEMO_EMAIL, "h": h, "l": DEMO_LICENCE}
    if ids:
        cid = int(ids[0]["Customer_ID"])
        mysql.execute("UPDATE Customer SET Name = :n, Phone = :p, Email = :e, Password_Hash = :h, "
                      "Licence_Expiry = '2033-12-31', Discount_Flag = 0 WHERE Customer_ID = :c", {**params, "c": cid})
        return cid
    return mysql.execute(
        "INSERT INTO Customer (Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry, Created_At) "
        "VALUES (:n, :p, :e, :h, :l, '2033-12-31', UTC_TIMESTAMP())", params)


# ------------------------------------------------------------------ making room
def make_free(vehicle: int, start: datetime, end: datetime) -> bool:
    """Cancel (and tag) the vehicle's reservations overlapping [start, end).

    Returns False, changing nothing, if a blocking booking is not a plain imported reservation
    (already started, booked through the app, or with a driver assigned)."""
    rows = mysql.fetch_all(
        "SELECT b.Booking_ID, b.Status, b.Quote_Ref, t.Status AS Trip_Status, t.Driver_ID FROM Booking b "
        "LEFT JOIN Trip t ON t.Booking_ID = b.Booking_ID WHERE b.Vehicle_ID = :v "
        "AND b.Status IN ('Reserved','Active') AND b.Start_Date < :e AND b.End_Date > :s",
        {"v": vehicle, "s": start, "e": end})
    if any(r["Status"] != "Reserved" or r["Quote_Ref"] is not None or r["Trip_Status"] != "Scheduled"
           or r["Driver_ID"] is not None for r in rows):
        return False
    if rows:
        params = {f"b{i}": r["Booking_ID"] for i, r in enumerate(rows)}
        inlist = ", ".join(":" + k for k in params)
        with mysql.connect() as c:
            mysql.execute(f"UPDATE Booking SET Status = 'Cancelled', Quote_Ref = :f WHERE Booking_ID IN ({inlist})",
                          {**params, "f": FREED}, conn=c)
            mysql.execute(f"UPDATE Trip SET Status = 'Cancelled' WHERE Booking_ID IN ({inlist})", params, conn=c)
    return True


def pick_and_free(candidates: list[dict[str, Any]], n: int, start: datetime, end: datetime,
                  prefer: list[int] | None = None) -> list[dict[str, Any]]:
    """The first n candidates (preferred ids first, then by Vehicle_ID) that can be made free."""
    order = {vid: i for i, vid in enumerate(prefer or [])}
    picked: list[dict[str, Any]] = []
    for v in sorted(candidates, key=lambda x: (order.get(x["Vehicle_ID"], len(order)), x["Vehicle_ID"])):
        if len(picked) == n:
            break
        if make_free(int(v["Vehicle_ID"]), start, end):
            picked.append(v)
    return picked


def demo_cars(home: int) -> list[dict[str, Any]]:
    """DEMO_CARS in-service four-wheelers at the home branch, free for the next DEMO_DAYS days."""
    candidates = mysql.fetch_all(
        "SELECT v.* FROM v_vehicle_status v WHERE v.Status = 'Available' AND v.Vehicle_Class = 'FourWheeler' "
        "AND v.Branch_ID = :b AND v.KMs_To_Service > 600 ORDER BY v.Vehicle_ID", {"b": home})
    prev = [int(x["vehicle_id"]) for x in previous_demo().get("cars", [])]
    now = now_utc()
    picked = pick_and_free(candidates, DEMO_CARS, now, now + timedelta(days=DEMO_DAYS), prefer=prev)
    if not picked:
        raise RuntimeError(f"No four-wheeler at the {HOME_CITY} branch can be made free for the demo")
    return [{"vehicle_id": int(v["Vehicle_ID"]), "reg_no": v["Reg_No"], "type": v["Type"]} for v in picked]


def free_drivers(home: int) -> int:
    return int(mysql.scalar("SELECT COUNT(*) FROM Driver WHERE Branch_ID = :b AND Status = 'Active' "
                            "AND Availability = 'Available'", {"b": home}) or 0)


def run() -> dict[str, Any]:
    policy.clear_cache()
    not_restored = reset()
    started = now_utc()
    home = branch_of(HOME_CITY)
    cust = demo_customer()
    cars = demo_cars(home)
    summary = {
        "created_at": started, "branches": {"home": home},
        "demo_customer": {"email": DEMO_EMAIL, "password": DEMO_PASSWORD, "customer_id": cust},
        "cars": cars, "free_drivers": free_drivers(home),
        "freed_reservations": int(mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Quote_Ref = :f", {"f": FREED})),
        "not_restored": not_restored,
    }
    db = mongo.get_db()
    if db is not None:
        db.seed_info.update_one({"demo": {"$exists": True}}, {"$set": {"demo": ser(summary)}}, upsert=True)
    return summary


def main() -> None:
    s = run()
    print("Demo scenario ready (core flow, see docs/DEMO.md):")
    print(f"  customer login       : {DEMO_EMAIL} / {DEMO_PASSWORD} (no bookings yet)")
    print("  staff login          : staff_bengaluru / Staff@1234   admin login: admin / Admin@1234")
    cars = ", ".join(f"{c['type']} {c['reg_no']}" for c in s["cars"])
    print(f"  {HOME_CITY} cars free for {DEMO_DAYS} days: {cars}; {s['free_drivers']} drivers available")
    print(f"  dataset reservations freed: {s['freed_reservations']} (tagged {FREED}, restored on reset)")
    if s["not_restored"]:
        print(f"  WARNING: {len(s['not_restored'])} freed reservations could not be restored because their slot "
              f"was booked meanwhile: {s['not_restored']}")


if __name__ == "__main__":
    main()
