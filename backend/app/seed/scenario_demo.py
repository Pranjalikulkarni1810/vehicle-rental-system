"""Deterministic demo scenario for docs/DEMO.md (run after the import + training).

    python -m app.seed.scenario_demo        (= make demo-reset; safe to re-run)

It prepares, on top of the team dataset:
  1. a stock-out at the MUMBAI branch tomorrow ("demo day"): only 2 free four-wheelers
     (sedans), forecast 7 (x 1.15 safety = 9 needed); PUNE (about 156 km away) has spare
     cars -> the optimizer proposes Pune -> Mumbai moves;
  2. dynamic prices: Mumbai four-wheelers are expensive on the demo day (x1.40 rule) and
     cheap on a quiet day three days later (x0.90 rule);
  3. demo@rental.test with exactly 2 completed (unrated) trips -> one more reaches the 3 % tier;
  4. a "bad" sedan at BENGALURU whose last 8 car scores average 3.25: the customer's two
     low ratings push the 10-rating average to 2.8 < 3.0 -> Maintenance + flag;
  5. a Bengaluru hatchback with 8 low value-for-money ratings (multiplier reset to 1.000),
     so the next rule run cuts its price;
  6. a Bengaluru driver with 8 low driver scores -> reduced priority.
The team dataset's scores are random (no vehicle or driver is clearly bad), so parts 4-6
add a few demo ratings. Everything the scenario inserts is tagged Quote_Ref = 'DEMO-SCENARIO'
and is removed on re-run.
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
DEMO_EMAIL, DEMO_PASSWORD = "demo@rental.test", "Demo@1234"
STOCKOUT_CITY, SPARE_CITY, HOME_CITY = "Mumbai", "Pune", "Bengaluru"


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
    return datetime.now(timezone.utc).astimezone(IST).date()


# ------------------------------------------------------------------ reset
def previous_demo() -> dict[str, Any]:
    db = mongo.get_db()
    doc = db.seed_info.find_one({"demo": {"$exists": True}}) if db is not None else None
    return (doc or {}).get("demo") or {}


def reset() -> None:
    """Undo the scenario AND whatever a rehearsal did with it, so every run starts the same."""
    prev = previous_demo()
    since = datetime.fromisoformat(str(prev["created_at"]).rstrip("Z")) if prev.get("created_at") else None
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
        if since is None:
            return
        # relocations executed in the last rehearsal: put each car back where it came from
        for p in mysql.fetch_all("SELECT * FROM Relocation_Plan WHERE Status = 'Executed' AND Executed_At >= :t "
                                 "AND Resource_Type = 'Vehicle' ORDER BY Executed_At DESC, Plan_ID DESC",
                                 {"t": since}, conn=c):
            mysql.execute("UPDATE Vehicle SET Branch_ID = :b, Mileage_KM = Mileage_KM - ROUND(:km) WHERE Vehicle_ID = :v",
                          {"b": p["From_Branch_ID"], "km": p["Distance_KM"], "v": p["Vehicle_ID"]}, conn=c)
        for p in mysql.fetch_all("SELECT * FROM Relocation_Plan WHERE Status = 'Executed' AND Executed_At >= :t "
                                 "AND Resource_Type = 'Driver'", {"t": since}, conn=c):
            mysql.execute("UPDATE Driver SET Branch_ID = :b WHERE Driver_ID = :d",
                          {"b": p["From_Branch_ID"], "d": p["Driver_ID"]}, conn=c)
        mysql.execute("DELETE FROM Relocation_Plan WHERE Created_At >= :t", {"t": since}, conn=c)
        # flags and changes made during the last rehearsal on the demo vehicles and driver
        for key in ("bad_sedan", "overpriced_hatchback"):
            vid = (prev.get(key) or {}).get("vehicle_id")
            if vid:
                mysql.execute("DELETE FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                              "AND Created_At >= :t", {"v": vid, "t": since}, conn=c)
                mysql.execute("UPDATE Vehicle SET Status = 'Available', Rating_Price_Multiplier = 1.000 "
                              "WHERE Vehicle_ID = :v AND Status <> 'Retired'", {"v": vid}, conn=c)
        did = (prev.get("poor_driver") or {}).get("Driver_ID")
        if did:
            mysql.execute("DELETE FROM Entity_Flag WHERE Entity_Type = 'Driver' AND Entity_ID = :d AND Created_At >= :t",
                          {"d": did, "t": since}, conn=c)
            mysql.execute("UPDATE Driver SET Priority_Weight = 1.00 WHERE Driver_ID = :d", {"d": did}, conn=c)


def demo_customer() -> int:
    row = mysql.fetch_one("SELECT Customer_ID FROM Customer WHERE Email = :e", {"e": DEMO_EMAIL})
    h = hash_password(DEMO_PASSWORD)
    if row:
        mysql.execute("UPDATE Customer SET Password_Hash = :h, Licence_Expiry = '2033-12-31' WHERE Customer_ID = :c",
                      {"h": h, "c": row["Customer_ID"]})
        return int(row["Customer_ID"])
    return mysql.execute(
        "INSERT INTO Customer (Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry, Created_At) "
        "VALUES ('Demo Customer', '+919999900001', :e, :h, 'DL-00-000000-DEMO1', '2033-12-31', UTC_TIMESTAMP())",
        {"e": DEMO_EMAIL, "h": h})


# ------------------------------------------------------------------ helpers
def insert_trip(customer: int, vehicle: int, branch: int, start: datetime, end: datetime, status: str,
                price: float = 2500.0, driver: int | None = None) -> int:
    """Insert a tagged booking + trip. Returns the Trip_ID."""
    with mysql.connect() as c:
        # Completed demo trips are past history, like the imported trips (see @legacy_import in triggers.sql).
        c.execute(text("SET @legacy_import = :x"), {"x": int(status == "Completed")})
        bid = mysql.execute(
            "INSERT INTO Booking (Customer_ID, Vehicle_ID, Pickup_Branch_ID, Drop_Branch_ID, Start_Date, End_Date, Est_KM, "
            "Driver_Requested, Est_Price, Quote_Ref, Status, Payment_Status, Created_At) VALUES (:c, :v, :b, :b, :s, :e, "
            "100, :dr, :p, :t, :st, :ps, :s - INTERVAL 2 DAY)",
            {"c": customer, "v": vehicle, "b": branch, "s": start, "e": end, "dr": driver is not None, "p": price,
             "t": TAG, "st": status, "ps": "Paid" if status == "Completed" else "Pending"}, conn=c)
        done = status == "Completed"
        return mysql.execute(
            "INSERT INTO Trip (Booking_ID, Driver_ID, Status, Start_Time, End_Time, Distance_KM, Final_Price) "
            "VALUES (:b, :d, :s, :st, :et, :km, :fp)",
            {"b": bid, "d": driver, "s": "Completed" if done else "Scheduled", "st": start if done else None,
             "et": end if done else None, "km": 100 if done else None, "fp": price if done else None}, conn=c)


def free_slots(vehicle: int, count: int, driver: int | None = None) -> list[tuple[datetime, datetime]]:
    """Past 09:00-18:00 slots (local) when the vehicle (and driver) had nothing booked."""
    slots: list[tuple[datetime, datetime]] = []
    for back in range(3, 400):
        day = today_local() - timedelta(days=back)
        s, e = local(day, 9), local(day, 18)
        busy = mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Vehicle_ID = :v AND Status <> 'Cancelled' "
                            "AND Start_Date < :e AND End_Date > :s", {"v": vehicle, "s": s, "e": e})
        if driver and not busy:
            busy = mysql.scalar("SELECT COUNT(*) FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
                                "WHERE t.Driver_ID = :d AND t.Status <> 'Cancelled' AND b.Start_Date < :e "
                                "AND b.End_Date > :s", {"d": driver, "s": s, "e": e})
        if not busy:
            slots.append((s, e))
            if len(slots) == count:
                break
    return slots


def idle_vehicles(where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """Available vehicles free for the next 7 days, without an open service flag (safe to use in the demo)."""
    return mysql.fetch_all(
        f"SELECT v.* FROM v_vehicle_status v WHERE v.Status = 'Available' AND {where} AND v.KMs_To_Service > 600 "
        # free for the demo week (the dataset has future reservations for most cars further ahead)
        "AND NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = v.Vehicle_ID AND b.Status IN ('Reserved','Active') "
        "                AND b.Start_Date < UTC_TIMESTAMP() + INTERVAL 7 DAY) "
        "AND NOT EXISTS (SELECT 1 FROM Entity_Flag f WHERE f.Entity_Type = 'Vehicle' AND f.Entity_ID = v.Vehicle_ID "
        "                AND f.Status = 'Open' AND f.Flag_Type IN ('NeedsService','RetireReview')) "
        "ORDER BY v.Vehicle_ID", params)


def branch_vehicles(where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """In-service vehicles without an open service flag (used where the car need not be free this week)."""
    return mysql.fetch_all(
        f"SELECT v.* FROM v_vehicle_status v WHERE v.Status = 'Available' AND {where} "
        "AND NOT EXISTS (SELECT 1 FROM Entity_Flag f WHERE f.Entity_Type = 'Vehicle' AND f.Entity_ID = v.Vehicle_ID "
        "                AND f.Status = 'Open' AND f.Flag_Type IN ('NeedsService','RetireReview')) "
        "ORDER BY v.Vehicle_ID", params)


def other_customers(n: int) -> list[int]:
    return [int(r["Customer_ID"]) for r in mysql.fetch_all(
        "SELECT Customer_ID FROM Customer WHERE Email <> :e ORDER BY Customer_ID LIMIT :n", {"e": DEMO_EMAIL, "n": n})]


def add_ratings(vehicle: int, branch: int, scores: list[tuple[int, int, int | None]], driver: int | None = None
                ) -> None:
    """Completed demo trips + ratings (car, value, driver), rated in the last few minutes."""
    raters, now = other_customers(len(scores)), now_utc()
    for i, ((car, value, drv), (s, e)) in enumerate(zip(scores, free_slots(vehicle, len(scores), driver), strict=True)):
        trip = insert_trip(raters[i], vehicle, branch, s, e, "Completed", driver=driver)
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Driver_Score, Value_Score, Created_At) "
                      "VALUES (:t, :c, :car, :d, :v, :at)",
                      {"t": trip, "c": raters[i], "car": car, "d": drv, "v": value,
                       "at": now - timedelta(minutes=4) + timedelta(seconds=10 * i)})


# ------------------------------------------------------------------ scenario parts
def bad_sedan(demo_cust: int, home: int) -> dict[str, Any]:
    """Part 4: a sedan whose last 8 car scores average 3.25, plus 2 unrated trips of the demo customer."""
    prev_id = (previous_demo().get("bad_sedan") or {}).get("vehicle_id")
    candidates = idle_vehicles("v.Type = 'Sedan' AND v.Branch_ID = :b", {"b": home})
    candidates.sort(key=lambda v: (v["Vehicle_ID"] != prev_id, v["Vehicle_ID"]))  # same car every run
    for v in candidates:
        # a closed NeedsService flag would start a "fresh" rating window and hide the 8 ratings below
        if not mysql.scalar("SELECT COUNT(*) FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                            "AND Flag_Type IN ('NeedsService','RetireReview')", {"v": v["Vehicle_ID"]}):
            break
    else:
        raise RuntimeError("No suitable sedan for the demo")
    vid = int(v["Vehicle_ID"])
    add_ratings(vid, home, [(c, 4, None) for c in (3, 4, 3, 4, 3, 3, 3, 3)])
    demo_trips = [insert_trip(demo_cust, vid, home, s, e, "Completed", 2600) for s, e in free_slots(vid, 2)]
    return {"vehicle_id": vid, "reg_no": v["Reg_No"], "demo_trip_ids": demo_trips}


def overpriced_hatchback(home: int, exclude: set[int]) -> dict[str, Any]:
    """Part 5: a hatchback whose last ratings say "poor value"; the next rule run cuts its price."""
    v = next(x for x in branch_vehicles("v.Type = 'Hatchback' AND v.Branch_ID = :b", {"b": home})
             if x["Vehicle_ID"] not in exclude)
    vid = int(v["Vehicle_ID"])
    mysql.execute("UPDATE Vehicle SET Rating_Price_Multiplier = 1.000 WHERE Vehicle_ID = :v", {"v": vid})
    mysql.execute("DELETE FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                  "AND Flag_Type = 'PriceReduction'", {"v": vid})
    add_ratings(vid, home, [(4, value, None) for value in (2, 2, 1, 2, 2, 2, 1, 2)])
    return {"vehicle_id": vid, "reg_no": v["Reg_No"]}


def poor_driver(home: int, exclude: set[int]) -> dict[str, Any] | None:
    """Part 6: a driver with 8 low driver scores -> priority halved by the rating rules."""
    driver = mysql.fetch_one("SELECT Driver_ID FROM Driver WHERE Branch_ID = :b AND Status = 'Active' "
                             "AND Availability = 'Available' ORDER BY Driver_ID LIMIT 1", {"b": home})
    if driver is None:
        return None
    did = int(driver["Driver_ID"])
    car = next(x for x in branch_vehicles("v.Vehicle_Class = 'FourWheeler' AND v.Branch_ID = :b", {"b": home})
               if x["Vehicle_ID"] not in exclude)
    add_ratings(int(car["Vehicle_ID"]), home, [(4, 4, s) for s in (2, 1, 2, 2, 1, 2, 2, 2)], driver=did)
    rating_rules.run_driver(did)
    return mysql.fetch_one("SELECT d.Driver_ID, d.Name, d.Priority_Weight, b.Branch_Name FROM Driver d JOIN Branch b "
                           "ON b.Branch_ID = d.Branch_ID WHERE d.Driver_ID = :d", {"d": did})


def stockout(demo_day: date, short: int, spare: int) -> dict[str, Any]:
    """Part 1: only 2 free four-wheelers (sedans) at the short branch on the demo day; the spare branch has plenty."""
    s, e = local(demo_day, 7), local(demo_day, 21)

    def free_at(branch: int) -> list[dict[str, Any]]:
        return [u for u in relocation.vehicle_units("FourWheeler", demo_day) if u["branch"] == branch
                and int(u["now_branch"]) == branch and u["Status"] == "Available" and u["free_day"]]

    def vtype(vid: int) -> str:
        return str(mysql.scalar("SELECT Type FROM Vehicle WHERE Vehicle_ID = :v", {"v": vid}))

    units = free_at(short)
    keep = [u["id"] for u in sorted(units, key=lambda u: (vtype(u["id"]) != "Sedan", u["id"]))[:2]]  # sedans first
    blocker = other_customers(1)[0]
    for u in units:
        if u["id"] not in keep:  # "already reserved by other customers" for the demo day
            insert_trip(blocker, int(u["id"]), short, s, e, "Reserved")
    return {"short_free": [{"vehicle_id": k, "type": vtype(k)} for k in keep],
            "short_blocked": len(units) - len(keep), "spare_free": len(free_at(spare))}


def balanced_forecasts(day: date, overrides: dict[tuple[int, str], float]) -> None:
    """Forecasts that match each branch's free stock (no deficit, no surplus), except the overrides."""
    safety = policy.num("DEMAND_SAFETY_FACTOR")
    branches = [int(r["Branch_ID"]) for r in mysql.fetch_all("SELECT Branch_ID FROM Branch")]
    rows = []
    for cls in ("TwoWheeler", "FourWheeler"):
        free: dict[int, int] = {}
        for u in relocation.vehicle_units(cls, day):
            if u["Status"] == "Available" and u["free_day"]:
                free[int(u["branch"])] = free.get(int(u["branch"]), 0) + 1
        for b in branches:
            fc = overrides.get((b, cls), math.floor(free.get(b, 0) / safety * 100) / 100)
            rows.append({"b": b, "c": cls, "d": day, "p": fc})
    with mysql.connect() as c:
        c.execute(text("REPLACE INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, "
                       "Model_Run_ID, Generated_At) VALUES (:b, :c, :d, :p, NULL, UTC_TIMESTAMP())"), rows)


def set_price_factor(branch: int, cls: str, day: date, util: float, mult: float) -> None:
    mysql.execute("REPLACE INTO Price_Factor (Branch_ID, Vehicle_Class, Valid_Date, Utilization_Forecast, "
                  "Demand_Multiplier, Generated_At) VALUES (:b, :c, :d, :u, :m, UTC_TIMESTAMP())",
                  {"b": branch, "c": cls, "d": day, "u": util, "m": mult})


def run() -> dict[str, Any]:
    policy.clear_cache()
    reset()
    started = now_utc()
    short, spare, home = branch_of(STOCKOUT_CITY), branch_of(SPARE_CITY), branch_of(HOME_CITY)
    demo_day = today_local() + timedelta(days=1)
    quiet_day = demo_day + timedelta(days=3)
    cust = demo_customer()
    sedan = bad_sedan(cust, home)
    hatch = overpriced_hatchback(home, {sedan["vehicle_id"]})
    driver = poor_driver(home, {sedan["vehicle_id"], hatch["vehicle_id"]})
    stock = stockout(demo_day, short, spare)
    # Short branch: forecast 7 -> plan for ceil(7 x 1.15) = 9 but only 2 free; spare branch needs 2.
    balanced_forecasts(demo_day, {(short, "FourWheeler"): 7.0, (spare, "FourWheeler"): 1.7})
    # Day 2 is quiet at both, so the optimizer does not send the cars straight back.
    balanced_forecasts(demo_day + timedelta(days=1), {(short, "FourWheeler"): 1.0, (spare, "FourWheeler"): 1.0})
    set_price_factor(short, "FourWheeler", demo_day, 4.03, 1.40)   # U = 7 x 1.15 / 2
    mysql.execute("REPLACE INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, Generated_At) "
                  "VALUES (:b, 'FourWheeler', :d, 1.0, UTC_TIMESTAMP())", {"b": short, "d": quiet_day})
    set_price_factor(short, "FourWheeler", quiet_day, 0.2, 0.90)
    summary = {
        "created_at": started, "demo_day": demo_day.isoformat(), "quiet_day": quiet_day.isoformat(),
        "branches": {"short": short, "spare": spare, "home": home},
        "demo_customer": {"email": DEMO_EMAIL, "password": DEMO_PASSWORD, "customer_id": cust},
        "bad_sedan": sedan, "stockout": stock, "overpriced_hatchback": hatch, "poor_driver": driver,
    }
    db = mongo.get_db()
    if db is not None:
        db.seed_info.update_one({"demo": {"$exists": True}}, {"$set": {"demo": ser(summary)}}, upsert=True)
    return summary


def main() -> None:
    s = run()
    print("Demo scenario ready (see docs/DEMO.md):")
    print(f"  demo day (stock-out, busy prices) : {s['demo_day']}   quiet day: {s['quiet_day']}")
    print(f"  customer login                    : {DEMO_EMAIL} / {DEMO_PASSWORD} (2 completed trips, 0% loyalty)")
    print(f"  bad sedan in {HOME_CITY:10s}          : {s['bad_sedan']['reg_no']}")
    free = ", ".join(f"{a['type']} #{a['vehicle_id']}" for a in s["stockout"]["short_free"])
    print(f"  {STOCKOUT_CITY} four-wheelers free     : {free} ({s['stockout']['short_blocked']} others already "
          f"reserved); {SPARE_CITY} has {s['stockout']['spare_free']} free")
    print(f"  over-priced hatchback             : {s['overpriced_hatchback']['reg_no']} (multiplier reset to 1.000)")
    if s["poor_driver"]:
        d = s["poor_driver"]
        print(f"  poor driver                       : {d['Name']} at {d['Branch_Name']}, priority {d['Priority_Weight']}")


if __name__ == "__main__":
    main()
