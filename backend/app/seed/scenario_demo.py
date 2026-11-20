"""Deterministic demo scenario for docs/DEMO.md (run after the seed + training).

    python -m app.seed.scenario_demo        (= make demo-reset; safe to re-run)

It prepares, on top of the synthetic history:
  1. a stock-out at the Airport tomorrow ("demo day"): only 2 free four-wheelers (sedans),
     forecast 7 (x 1.15 safety = 9 needed); Majestic has plenty spare -> the optimizer proposes moves Majestic -> Airport;
  2. dynamic prices: Airport four-wheelers are expensive on the demo day (x1.40 rule) and
     cheap on a quiet day three days later (x0.90 rule);
  3. demo@rental.test with exactly 2 completed (unrated) trips -> one more reaches the 3 % tier;
  4. a "bad" sedan at Indiranagar whose last 8 car scores average 3.25: the customer's two
     low ratings push the 10-rating average to 2.8 < 3.0 -> Maintenance + flag;
  5. an over-priced hatchback reset to multiplier 1.000, so the next rule run cuts it;
  6. a planted poor driver with reduced priority.
Everything the scenario inserts is tagged Quote_Ref = 'DEMO-SCENARIO' and is removed on re-run.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.db import mongo, mysql
from app.ml import relocation
from app.security import hash_password
from app.services import policy, rating_rules
from app.util import IST, now_utc, ser

TAG = "DEMO-SCENARIO"
AIRPORT, MAJESTIC, INDIRANAGAR = 8, 7, 1
DEMO_EMAIL, DEMO_PASSWORD = "demo@rental.test", "Demo@1234"


def local(day: date, hour: int) -> datetime:
    """Bengaluru wall-clock time -> naive UTC."""
    return datetime.combine(day, datetime.min.time()).replace(tzinfo=IST).astimezone(timezone.utc).replace(
        tzinfo=None) + timedelta(hours=hour)


def today_local() -> date:
    return datetime.now(timezone.utc).astimezone(IST).date()


# ------------------------------------------------------------------ reset
def previous_demo() -> dict[str, Any]:
    db = mongo.get_db()
    doc = db.seed_info.find_one() if db is not None else None
    return (doc or {}).get("demo") or {}


def reset() -> None:
    """Undo the scenario AND whatever a rehearsal did with it, so every run starts the same."""
    prev = previous_demo()
    with mysql.connect() as c:
        ids = [r["Booking_ID"] for r in mysql.fetch_all(
            "SELECT b.Booking_ID FROM Booking b LEFT JOIN Customer c ON c.Customer_ID = b.Customer_ID "
            "WHERE b.Quote_Ref = :t OR c.Email = :e", {"t": TAG, "e": DEMO_EMAIL}, conn=c)]
        if ids:
            params = {f"b{i}": b for i, b in enumerate(ids)}
            inlist = ", ".join(":" + k for k in params)
            mysql.execute(f"DELETE r FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID WHERE t.Booking_ID IN ({inlist})",
                          params, conn=c)
            mysql.execute(f"DELETE FROM Trip WHERE Booking_ID IN ({inlist})", params, conn=c)
            mysql.execute(f"DELETE FROM Booking WHERE Booking_ID IN ({inlist})", params, conn=c)
        mysql.execute("UPDATE Customer SET Discount_Flag = 0 WHERE Email = :e", {"e": DEMO_EMAIL}, conn=c)
        mysql.execute("UPDATE Relocation_Plan SET Status = 'Expired' WHERE Status IN ('Proposed','Approved')", conn=c)
        sedan = (prev.get("bad_sedan") or {}).get("vehicle_id")
        since = datetime.fromisoformat(str(prev["created_at"]).rstrip("Z")) if prev.get("created_at") else None
        if sedan and since:  # flags raised during the last rehearsal; put the car back in service
            mysql.execute("DELETE FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v AND Created_At >= :t",
                          {"v": sedan, "t": since}, conn=c)
            mysql.execute("UPDATE Vehicle SET Status = 'Available' WHERE Vehicle_ID = :v AND Status = 'Maintenance'",
                          {"v": sedan}, conn=c)


def demo_customer() -> int:
    row = mysql.fetch_one("SELECT Customer_ID FROM Customer WHERE Email = :e", {"e": DEMO_EMAIL})
    h = hash_password(DEMO_PASSWORD)
    if row:
        mysql.execute("UPDATE Customer SET Password_Hash = :h, Licence_Expiry = '2033-12-31' WHERE Customer_ID = :c",
                      {"h": h, "c": row["Customer_ID"]})
        return int(row["Customer_ID"])
    return mysql.execute(
        "INSERT INTO Customer (Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry, Created_At) "
        "VALUES ('Demo Customer', '9999900001', :e, :h, 'KA0120200000001', '2033-12-31', UTC_TIMESTAMP())",
        {"e": DEMO_EMAIL, "h": h})


# ------------------------------------------------------------------ helpers
def insert_trip(customer: int, vehicle: int, branch: int, start: datetime, end: datetime, status: str,
                price: float = 1500.0) -> int:
    """Insert a tagged booking + trip. Returns the Trip_ID."""
    with mysql.connect() as c:
        bid = mysql.execute(
            "INSERT INTO Booking (Customer_ID, Vehicle_ID, Pickup_Branch_ID, Drop_Branch_ID, Start_Date, End_Date, Est_KM, "
            "Est_Price, Quote_Ref, Status, Payment_Status, Created_At) VALUES (:c, :v, :b, :b, :s, :e, 100, :p, :t, :st, "
            ":ps, :s - INTERVAL 2 DAY)",
            {"c": customer, "v": vehicle, "b": branch, "s": start, "e": end, "p": price, "t": TAG, "st": status,
             "ps": "Paid" if status == "Completed" else "Pending"}, conn=c)
        done = status == "Completed"
        return mysql.execute(
            "INSERT INTO Trip (Booking_ID, Status, Start_Time, End_Time, Distance_KM, Final_Price) "
            "VALUES (:b, :s, :st, :et, :km, :fp)",
            {"b": bid, "s": "Completed" if done else "Scheduled", "st": start if done else None,
             "et": end if done else None, "km": 100 if done else None, "fp": price if done else None}, conn=c)


def free_slots(vehicle: int, count: int) -> list[tuple[datetime, datetime]]:
    """Past 09:00-18:00 slots (local) when the vehicle had no booking at all."""
    slots: list[tuple[datetime, datetime]] = []
    for back in range(3, 120):
        day = today_local() - timedelta(days=back)
        s, e = local(day, 9), local(day, 18)
        clash = mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Vehicle_ID = :v AND Status <> 'Cancelled' "
                             "AND Start_Date < :e AND End_Date > :s", {"v": vehicle, "s": s, "e": e})
        if not clash:
            slots.append((s, e))
            if len(slots) == count:
                break
    return slots


def idle_vehicles(cls_types: str, exclude_branches: tuple[int, ...]) -> list[dict[str, Any]]:
    """Available vehicles with no live bookings at all (safe to move or reserve)."""
    excl = ", ".join(str(b) for b in exclude_branches)
    return mysql.fetch_all(
        f"SELECT v.* FROM v_vehicle_status v WHERE v.Status = 'Available' AND v.Type IN ({cls_types}) "
        f"AND v.Branch_ID NOT IN ({excl}) AND v.KMs_To_Service > 600 "
        "AND NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = v.Vehicle_ID AND b.Status IN ('Reserved','Active')) "
        "AND NOT EXISTS (SELECT 1 FROM Entity_Flag f WHERE f.Entity_Type = 'Vehicle' AND f.Entity_ID = v.Vehicle_ID "
        "                AND f.Status = 'Open' AND f.Flag_Type IN ('NeedsService','RetireReview')) "
        "ORDER BY v.Vehicle_ID")


FOUR = "'Hatchback','Sedan','SUV','Jeep'"


# ------------------------------------------------------------------ scenario parts
def bad_sedan(demo_cust: int) -> dict[str, Any]:
    """Part 4: a sedan at Indiranagar whose last 8 car scores average 3.25, plus 2 unrated demo trips."""
    prev_id = (previous_demo().get("bad_sedan") or {}).get("vehicle_id")
    candidates = idle_vehicles("'Sedan'", (AIRPORT, MAJESTIC))
    # reuse last run's sedan when possible, so the demo shows the same car every time
    candidates.sort(key=lambda v: (v["Vehicle_ID"] != prev_id, v["Vehicle_ID"]))
    for v in candidates:
        # a closed NeedsService flag would start a "fresh" rating window and hide the 8 ratings below
        if mysql.scalar("SELECT COUNT(*) FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                        "AND Flag_Type IN ('NeedsService','RetireReview')", {"v": v["Vehicle_ID"]}):
            continue
        last = mysql.fetch_all("SELECT r.Car_Score FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID JOIN Booking b "
                               "ON b.Booking_ID = t.Booking_ID WHERE b.Vehicle_ID = :v ORDER BY r.Created_At DESC LIMIT 2",
                               {"v": v["Vehicle_ID"]})
        if len(last) == 2 and all(int(r["Car_Score"]) >= 3 for r in last):
            break
    else:
        raise RuntimeError("No suitable sedan for the demo")
    vid = int(v["Vehicle_ID"])
    mysql.execute("UPDATE Vehicle SET Branch_ID = :b, Status = 'Available', Vehicle_Condition = 'Good' "
                  "WHERE Vehicle_ID = :v", {"b": INDIRANAGAR, "v": vid})
    slots = free_slots(vid, 10)
    raters = [int(r["Customer_ID"]) for r in mysql.fetch_all(
        "SELECT Customer_ID FROM Customer WHERE Email <> :e ORDER BY Customer_ID LIMIT 8", {"e": DEMO_EMAIL})]
    now = now_utc()
    for i, (score, (s, e)) in enumerate(zip([3, 4, 3, 4, 3, 3, 3, 3], slots[:8], strict=True)):
        trip = insert_trip(raters[i], vid, INDIRANAGAR, s, e, "Completed")
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score, Created_At) "
                      "VALUES (:t, :c, :s, 4, :at)",
                      {"t": trip, "c": raters[i], "s": score, "at": now - timedelta(minutes=4) + timedelta(seconds=10 * i)})
    demo_trips = [insert_trip(demo_cust, vid, INDIRANAGAR, s, e, "Completed", 1800) for s, e in slots[8:10]]
    return {"vehicle_id": vid, "reg_no": v["Reg_No"], "demo_trip_ids": demo_trips}


def airport_stockout(demo_day: date) -> dict[str, Any]:
    """Part 1: only 2 free four-wheelers (sedans) at the Airport on the demo day; Majestic has spare."""
    s, e = local(demo_day, 7), local(demo_day, 21)
    def airport_free() -> list[dict[str, Any]]:
        return [u for u in relocation.vehicle_units("FourWheeler", demo_day) if u["branch"] == AIRPORT
                and u["Status"] == "Available" and u["free_day"]]

    def vtype(vid: int) -> str:
        return str(mysql.scalar("SELECT Type FROM Vehicle WHERE Vehicle_ID = :v", {"v": vid}))

    # Bring idle sedans to the Airport until it has 2 free sedans (fall back to other four-wheelers).
    sedans_free = [u for u in airport_free() if vtype(u["id"]) == "Sedan"]
    for v in idle_vehicles("'Sedan'", (AIRPORT, INDIRANAGAR))[: max(0, 2 - len(sedans_free))]:
        mysql.execute("UPDATE Vehicle SET Branch_ID = :b WHERE Vehicle_ID = :v", {"b": AIRPORT, "v": v["Vehicle_ID"]})
    units = airport_free()
    ordered = sorted(units, key=lambda u: (vtype(u["id"]) != "Sedan", u["id"]))  # sedans first
    keep = [u["id"] for u in ordered[:2]]
    blocker = int(mysql.scalar("SELECT MIN(Customer_ID) FROM Customer WHERE Email <> :e", {"e": DEMO_EMAIL}))
    blocked = 0
    for u in units:
        if u["id"] not in keep:  # already reserved by other customers for that day
            insert_trip(blocker, int(u["id"]), AIRPORT, s, e, "Reserved")
            blocked += 1
    # make sure Majestic has plenty of spare four-wheelers (at least 9 free that day)
    maj = [u for u in relocation.vehicle_units("FourWheeler", demo_day) if u["branch"] == MAJESTIC
           and int(u["now_branch"]) == MAJESTIC and u["Status"] == "Available" and u["free_day"]]
    cap = int(mysql.scalar("SELECT Capacity_FourWheeler FROM Branch WHERE Branch_ID = :b", {"b": MAJESTIC}))
    total = int(mysql.scalar("SELECT Total FROM v_branch_stock WHERE Branch_ID = :b AND Vehicle_Class = 'FourWheeler'",
                             {"b": MAJESTIC}))
    need = max(0, min(9 - len(maj), cap - total))
    for v in idle_vehicles(FOUR, (AIRPORT, MAJESTIC, INDIRANAGAR))[:need]:
        mysql.execute("UPDATE Vehicle SET Branch_ID = :b WHERE Vehicle_ID = :v", {"b": MAJESTIC, "v": v["Vehicle_ID"]})
    return {"airport_free": [{"vehicle_id": k, "type": vtype(k)} for k in keep], "airport_blocked": blocked}


def balanced_forecasts(day: date, overrides: dict[tuple[int, str], float]) -> None:
    """Write forecasts that match each branch's free stock (no deficit, no surplus), except the overrides."""
    safety = policy.num("DEMAND_SAFETY_FACTOR")
    rows = []
    for cls in ("TwoWheeler", "FourWheeler"):
        free: dict[int, int] = {}
        for u in relocation.vehicle_units(cls, day):
            if u["Status"] == "Available" and u["free_day"]:
                free[int(u["branch"])] = free.get(int(u["branch"]), 0) + 1
        for b in range(1, 9):
            fc = overrides.get((b, cls), math.floor(free.get(b, 0) / safety * 100) / 100)
            rows.append({"b": b, "c": cls, "d": day, "p": fc})
    with mysql.connect() as c:
        c.execute(text("REPLACE INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, "
                       "Model_Run_ID, Generated_At) VALUES (:b, :c, :d, :p, NULL, UTC_TIMESTAMP())"), rows)


def set_price_factor(branch: int, cls: str, day: date, util: float, mult: float) -> None:
    mysql.execute("REPLACE INTO Price_Factor (Branch_ID, Vehicle_Class, Valid_Date, Utilization_Forecast, "
                  "Demand_Multiplier, Generated_At) VALUES (:b, :c, :d, :u, :m, UTC_TIMESTAMP())",
                  {"b": branch, "c": cls, "d": day, "u": util, "m": mult})


def seed_info() -> dict[str, Any]:
    db = mongo.get_db()
    doc = db.seed_info.find_one() if db is not None else None
    return doc["planted"] if doc else {"overpriced_vehicles": [], "poor_drivers": []}


def overpriced_hatchback() -> dict[str, Any] | None:
    """Part 5: reset the planted over-priced hatchback so the next rule run cuts its price."""
    for vid in seed_info().get("overpriced_vehicles", []):
        v = mysql.fetch_one("SELECT Vehicle_ID, Reg_No, Type FROM Vehicle WHERE Vehicle_ID = :v", {"v": vid})
        if v and v["Type"] == "Hatchback":
            mysql.execute("UPDATE Vehicle SET Rating_Price_Multiplier = 1.000 WHERE Vehicle_ID = :v", {"v": vid})
            mysql.execute("DELETE FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                          "AND Flag_Type = 'PriceReduction'", {"v": vid})
            return {"vehicle_id": vid, "reg_no": v["Reg_No"]}
    return None


def poor_driver() -> dict[str, Any] | None:
    """Part 6: make sure the planted poor driver has reduced priority."""
    ids = seed_info().get("poor_drivers", [])
    if not ids:
        return None
    did = int(ids[0])
    rating_rules.run_driver(did)
    return mysql.fetch_one("SELECT d.Driver_ID, d.Name, d.Priority_Weight, b.Branch_Name FROM Driver d JOIN Branch b "
                           "ON b.Branch_ID = d.Branch_ID WHERE d.Driver_ID = :d", {"d": did})


def run() -> dict[str, Any]:
    policy.clear_cache()
    reset()
    demo_day = today_local() + timedelta(days=1)
    quiet_day = demo_day + timedelta(days=3)
    cust = demo_customer()
    sedan = bad_sedan(cust)
    stock = airport_stockout(demo_day)
    # Airport: forecast 7 -> plan for ceil(7 x 1.15) = 9 but only 2 free; Majestic: needs 2, has about 9.
    balanced_forecasts(demo_day, {(AIRPORT, "FourWheeler"): 7.0, (MAJESTIC, "FourWheeler"): 1.7})
    # Day 2 is quiet at both, so the optimizer does not send the cars straight back.
    balanced_forecasts(demo_day + timedelta(days=1), {(AIRPORT, "FourWheeler"): 1.0, (MAJESTIC, "FourWheeler"): 1.0})
    set_price_factor(AIRPORT, "FourWheeler", demo_day, 4.03, 1.40)   # U = 7 x 1.15 / 2
    mysql.execute("REPLACE INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, Generated_At) "
                  "VALUES (:b, 'FourWheeler', :d, 1.0, UTC_TIMESTAMP())", {"b": AIRPORT, "d": quiet_day})
    set_price_factor(AIRPORT, "FourWheeler", quiet_day, 0.2, 0.90)
    summary = {
        "created_at": now_utc(), "demo_day": demo_day.isoformat(), "quiet_day": quiet_day.isoformat(),
        "demo_customer": {"email": DEMO_EMAIL, "password": DEMO_PASSWORD, "customer_id": cust},
        "bad_sedan": sedan, "airport": stock, "overpriced_hatchback": overpriced_hatchback(),
        "poor_driver": poor_driver(),
    }
    db = mongo.get_db()
    if db is not None:
        db.seed_info.update_one({}, {"$set": {"demo": ser(summary)}}, upsert=True)
    return summary


def main() -> None:
    s = run()
    print("Demo scenario ready (see docs/DEMO.md):")
    print(f"  demo day (stock-out, busy prices) : {s['demo_day']}   quiet day: {s['quiet_day']}")
    print(f"  customer login                    : {DEMO_EMAIL} / {DEMO_PASSWORD} (2 completed trips, 0% loyalty)")
    print(f"  bad sedan at Indiranagar          : {s['bad_sedan']['reg_no']} (trips to rate: {s['bad_sedan']['demo_trip_ids']})")
    free = ", ".join(f"{a['type']} #{a['vehicle_id']}" for a in s["airport"]["airport_free"])
    print(f"  Airport four-wheelers free        : {free} ({s['airport']['airport_blocked']} others already reserved)")
    if s["overpriced_hatchback"]:
        print(f"  over-priced hatchback             : {s['overpriced_hatchback']['reg_no']} (multiplier reset to 1.000)")
    if s["poor_driver"]:
        d = s["poor_driver"]
        print(f"  poor driver                       : {d['Name']} at {d['Branch_Name']}, priority {d['Priority_Weight']}")


if __name__ == "__main__":
    main()
