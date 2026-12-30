"""Load the team's dataset (data/dataset/*.csv) into the project database.

    python -m app.seed.import_dataset [--small]

The dataset has the 8 entities of our ER model but fewer columns than the
application needs, so each gap is filled in a stated, repeatable way:

  * Branch: Address "12 Main Road, Bengaluru" -> Street "12 Main Road" (the city
    is already in City). Coordinates are APPROXIMATE city centres (for distances).
    Capacities are not in the data: 12 two-wheelers, 30 four-wheelers, 15 drivers.
  * Vehicle: Base_Rate is a price per DAY; Per_KM_Price_Basic = Base_Rate / 80
    (MIN_KM_PER_DAY_BILLED), so a day of up to 80 km costs exactly the day rate.
    Mileage = km of the vehicle's trips in the dataset. Year and fuel are not
    recorded (NULL). The dataset has no service schedule, so the service clock
    starts at import: Last_Service_Date = import date, next service in 5,000 km.
  * Driver: salary 22,000 (not recorded), phone NULL, "On Leave" -> OffDuty.
  * Customer: licence expiry not recorded (NULL); password unknown (unusable hash).
  * Booking: dates have no time -> 09:00 Bengaluru time; completed bookings use the
    trip's real start and end. Pending/Confirmed -> Reserved. A Reserved booking whose
    start has already passed at import time never became a trip, so it is imported as
    a Cancelled no-show. Future bookings that overlap an earlier booking of the same
    car are imported as Cancelled.
  * Trip: every completed trip had a driver; odometers are rebuilt per vehicle.
    Past trips that break our driver rules are loaded as history (@legacy_import).
  * Rating: the single Score is used for the car, driver and value scores.
Everything not changed is copied exactly. A summary is printed and stored.
"""
from __future__ import annotations

import argparse
import csv
import random
import re
import secrets
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from app.config import REPO_ROOT
from app.db import mongo, mysql
from app.ml import registry
from app.security import hash_password
from app.services import policy

DATA = REPO_ROOT / "data" / "dataset"
IST = timedelta(hours=5, minutes=30)
CAPACITY = {"two": 20, "four": 45, "drivers": 20}  # per branch (assumption: not in the dataset)
# The dataset has only 20 vehicles per branch, so a search shows 6-10 cars. We add this many NEW vehicles per
# branch (team decision, docs/DECISIONS.md). They have no past trips; their rates follow the dataset's own
# rates for the same type. Fixed seed, so every import adds the same cars.
EXTRA_PER_BRANCH = {"Two-Wheeler": 8, "Hatchback": 4, "Sedan": 4, "SUV": 3, "MUV": 3}
EXTRA_SEED = 2026
DEFAULT_SALARY = 22000.0
JOINED_ON = date(2023, 11, 1)  # the dataset starts on 2023-11-25
STATUS_MAP = {"Pending": "Reserved", "Confirmed": "Reserved", "Completed": "Completed", "Cancelled": "Cancelled"}
PAYMENT_MAP = {"Reserved": "Pending", "Completed": "Paid", "Cancelled": "Refunded"}
STAFF_PASSWORD = "Staff@1234"  # every staff_<city> login
DEMO_PASSWORDS = {"admin": "Admin@1234", "staff_bengaluru": STAFF_PASSWORD}
# The dataset's future reservations fill about two thirds of the fleet (past months: about 35-40 %),
# which leaves almost nothing to search for. Future reservations are thinned to this share of
# vehicle-hours per month (assumption, close to the historical share); see thin_future().
FUTURE_BOOKED_SHARE = 0.35

# Approximate city-centre coordinates (latitude, longitude) for distance estimates.
CITY_COORDS = {
    "Bengaluru": (12.9716, 77.5946), "Mysuru": (12.2958, 76.6394), "Mangaluru": (12.9141, 74.8560),
    "Chennai": (13.0827, 80.2707), "Coimbatore": (11.0168, 76.9558), "Hyderabad": (17.3850, 78.4867),
    "Pune": (18.5204, 73.8567), "Mumbai": (19.0760, 72.8777), "Nagpur": (21.1458, 79.0882),
    "Kochi": (9.9312, 76.2673), "Thiruvananthapuram": (8.5241, 76.9366), "Kozhikode": (11.2588, 75.7804),
    "Delhi": (28.6139, 77.2090), "Jaipur": (26.9124, 75.7873), "Ahmedabad": (23.0225, 72.5714),
    "Surat": (21.1702, 72.8311), "Kolkata": (22.5726, 88.3639), "Bhubaneswar": (20.2961, 85.8245),
    "Visakhapatnam": (17.6868, 83.2185), "Vijayawada": (16.5062, 80.6480),
}


@dataclass
class Imported:
    tables: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    report: dict[str, Any] = field(default_factory=dict)


def read(name: str) -> list[dict[str, str]]:
    with open(DATA / f"{name}.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def local_to_utc(text_value: str) -> datetime:
    """'2025-01-08 14:30:00' or '2025-01-08' (Bengaluru time) -> naive UTC."""
    if len(text_value) == 10:
        text_value += " 09:00:00"  # dates without a time: pickup at 09:00
    return datetime.fromisoformat(text_value) - IST


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def is_no_show(status: str, start: datetime, now: datetime) -> bool:
    """A reservation whose pickup time has passed without a trip (the dataset was generated earlier)."""
    return status == "Reserved" and start < now


def thin_future(bookings: list[dict[str, Any]], now: datetime, n_vehicles: int,
                share: float = FUTURE_BOOKED_SHARE) -> int:
    """Cancel future reservations until each month's booked vehicle-hours are at most `share` of the fleet.

    Which bookings go is fixed (a hash of Booking_ID), so every import gives the same result.
    Returns how many were cancelled.
    """
    by_month: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for b in bookings:
        if b["Status"] == "Reserved" and b["Start_Date"] >= now:
            by_month[(b["Start_Date"].year, b["Start_Date"].month)].append(b)
    cancelled = 0
    for (y, m), rows in by_month.items():
        first = datetime(y, m, 1)
        days = ((first + timedelta(days=32)).replace(day=1) - first).days
        allowed = share * n_vehicles * days * 24
        hours = sum((b["End_Date"] - b["Start_Date"]).total_seconds() / 3600 for b in rows)
        for b in sorted(rows, key=lambda x: (x["Booking_ID"] * 2654435761) % 2**32):
            if hours <= allowed:
                break
            hours -= (b["End_Date"] - b["Start_Date"]).total_seconds() / 3600
            b.update(Status="Cancelled", Payment_Status="Refunded")
            cancelled += 1
    return cancelled


# ------------------------------------------------------------------ building rows
def branches(raw: list[dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for r in raw:
        suffix = ", " + r["City"]
        street = r["Address"][: -len(suffix)] if r["Address"].endswith(suffix) else r["Address"]
        lat, lng = CITY_COORDS[r["City"]]
        out.append({"Branch_ID": int(r["Branch_ID"]), "Branch_Name": r["Branch_Name"], "City": r["City"],
                    "Address": street, "Latitude": lat, "Longitude": lng, "Contact_No": r["Contact_No"],
                    "Capacity_TwoWheeler": CAPACITY["two"], "Capacity_FourWheeler": CAPACITY["four"],
                    "Capacity_Driver": CAPACITY["drivers"]})
    return out


def extra_vehicles(raw_v: list[dict[str, str]], branch_rows: list[dict[str, Any]], today: date,
                   interval: float, min_km: float) -> list[dict[str, Any]]:
    """EXTRA_PER_BRANCH new vehicles at every branch, priced like the dataset's cars of the same type."""
    rnd = random.Random(EXTRA_SEED)
    rates: dict[str, list[float]] = defaultdict(list)
    seats: dict[str, int] = {}
    for v in raw_v:
        rates[v["Type"]].append(float(v["Base_Rate"]))
        seats[v["Type"]] = int(v["Seating_Cap"])
    used = {v["Reg_No"] for v in raw_v}
    next_id = max(int(v["Vehicle_ID"]) for v in raw_v) + 1
    out = []
    for br in branch_rows:
        for vtype, count in EXTRA_PER_BRANCH.items():
            for _ in range(count):
                reg = ""
                while not reg or reg in used:
                    reg = (f"KA{rnd.randint(1, 99):02d}{chr(65 + rnd.randrange(26))}{chr(65 + rnd.randrange(26))}"
                           f"{rnd.randint(1000, 9999)}")
                used.add(reg)
                mileage = rnd.randint(4000, 60000)
                out.append({
                    "Vehicle_ID": next_id, "Reg_No": reg, "Type": vtype, "Fuel_Type": None, "Year_Mfg": None,
                    "Mileage_KM": mileage, "Next_Service_KM": mileage + round(interval), "Last_Service_Date": today,
                    "Per_KM_Price_Basic": round(rnd.choice(rates[vtype]) / min_km, 2),
                    "Vehicle_Condition": rnd.choices(["Excellent", "Good", "Fair"], [3, 5, 2])[0],
                    "Status": "Available", "Branch_ID": br["Branch_ID"]})
                next_id += 1
    return out


def bookings_and_trips(raw_b: list[dict[str, str]], raw_t: list[dict[str, str]],
                       report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    trip_of = {r["Booking_ID"]: r for r in raw_t}
    bookings: list[dict[str, Any]] = []
    now = now_utc()
    no_shows = 0
    for r in raw_b:
        status = STATUS_MAP[r["Status"]]
        trip = trip_of.get(r["Booking_ID"])
        if trip is not None:  # completed: use the real trip times
            start, end = local_to_utc(trip["Start_Time"]), local_to_utc(trip["End_Time"])
            est_km = float(trip["Distance_KM"])
        else:
            start, end = local_to_utc(r["Start_Date"]), local_to_utc(r["End_Date"])
            est_km = 100.0 * max(1, (end - start).days)  # assumption: 100 km per day
            if is_no_show(status, start, now):
                status = "Cancelled"
                no_shows += 1
        bookings.append({
            "Booking_ID": int(r["Booking_ID"]), "Customer_ID": int(r["Customer_ID"]), "Vehicle_ID": int(r["Vehicle_ID"]),
            "Pickup_Branch_ID": int(r["Pickup_Branch_ID"]), "Drop_Branch_ID": int(r["Dropoff_Branch_ID"]),
            "Start_Date": start, "End_Date": end, "Est_KM": round(est_km, 1), "Driver_Requested": trip is not None,
            "Est_Price": float(r["Est_Price"]), "Quote_Ref": None, "Status": status,
            "Payment_Status": PAYMENT_MAP[status], "Created_At": start - timedelta(days=2), "_trip": trip})

    report["past_reservations_cancelled_as_no_show"] = no_shows

    # A car cannot be reserved twice for overlapping dates: keep the earlier booking, cancel the later.
    live: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    used_starts: set[tuple[int, datetime]] = set()
    cancelled_overlaps = 0
    for b in sorted(bookings, key=lambda x: (x["Start_Date"], x["Booking_ID"])):
        if b["Status"] in ("Reserved", "Completed"):
            clash = any(s < b["End_Date"] and e > b["Start_Date"] for s, e in live[b["Vehicle_ID"]])
            if clash and b["Status"] == "Reserved":
                b.update(Status="Cancelled", Payment_Status="Refunded")
                cancelled_overlaps += 1
            else:
                live[b["Vehicle_ID"]].append((b["Start_Date"], b["End_Date"]))
        while (b["Vehicle_ID"], b["Start_Date"]) in used_starts:  # UNIQUE(Vehicle_ID, Start_Date)
            b["Start_Date"] += timedelta(minutes=1)
        used_starts.add((b["Vehicle_ID"], b["Start_Date"]))
    report["future_bookings_cancelled_for_overlap"] = cancelled_overlaps
    report["future_bookings_cancelled_to_free_cars"] = thin_future(
        bookings, now, len({b["Vehicle_ID"] for b in bookings}))

    # Trips: the dataset's trips (completed) + a Scheduled/Cancelled trip for every other booking,
    # because in this application every booking has exactly one Trip row.
    odometer: dict[int, float] = defaultdict(float)
    trips: list[dict[str, Any]] = []
    next_id = max((int(t["Trip_ID"]) for t in raw_t), default=0) + 1
    for b in sorted(bookings, key=lambda x: (x["Start_Date"], x["Booking_ID"])):
        t = b.pop("_trip")
        if t is not None:
            km = float(t["Distance_KM"])
            start_odo = round(odometer[b["Vehicle_ID"]])
            odometer[b["Vehicle_ID"]] += km
            trips.append({"Trip_ID": int(t["Trip_ID"]), "Booking_ID": b["Booking_ID"], "Driver_ID": int(t["Driver_ID"]),
                          "Status": "Completed", "Start_Time": b["Start_Date"], "End_Time": b["End_Date"],
                          "Start_Odometer": start_odo, "End_Odometer": round(odometer[b["Vehicle_ID"]]),
                          "Distance_KM": km, "Final_Price": float(t["Final_Price"])})
        else:
            trips.append({"Trip_ID": next_id, "Booking_ID": b["Booking_ID"], "Driver_ID": None,
                          "Status": "Scheduled" if b["Status"] == "Reserved" else "Cancelled", "Start_Time": None,
                          "End_Time": None, "Start_Odometer": None, "End_Odometer": None, "Distance_KM": None,
                          "Final_Price": None})
            next_id += 1
    report["vehicle_km"] = dict(odometer)
    return bookings, trips


def build(small: bool = False) -> Imported:
    out = Imported()
    rep = out.report
    today = (now_utc() + IST).date()
    today_start = datetime.combine(today, datetime.min.time()) - IST
    raw = {n: read(n) for n in ("branch", "customer", "vehicle", "driver", "booking", "trip", "maintenance", "rating")}
    if small:  # faster subset for tests: bookings of the last 120 days and all future ones
        cutoff = (today - timedelta(days=120)).isoformat()
        raw["booking"] = [b for b in raw["booking"] if b["Start_Date"] >= cutoff]
        keep = {b["Booking_ID"] for b in raw["booking"]}
        raw["trip"] = [t for t in raw["trip"] if t["Booking_ID"] in keep]
        trips_kept = {t["Trip_ID"] for t in raw["trip"]}
        raw["rating"] = [r for r in raw["rating"] if r["Trip_ID"] in trips_kept]
    rep["source_rows"] = {k: len(v) for k, v in raw.items()}

    out.tables["Branch"] = branches(raw["branch"])
    bookings, trips = bookings_and_trips(raw["booking"], raw["trip"], rep)
    km = rep.pop("vehicle_km")
    first_booking: dict[int, datetime] = {}
    for b in bookings:
        c = b["Customer_ID"]
        first_booking[c] = min(first_booking.get(c, b["Created_At"]), b["Created_At"])

    unusable = hash_password(secrets.token_hex(16))  # dataset customers have no known password
    out.tables["Customer"] = [{
        "Customer_ID": int(c["Customer_ID"]), "Name": c["Name"], "Phone": c["Phone"], "Email": c["Email"].lower(),
        "Password_Hash": unusable, "Licence_No": c["Licence_No"], "Licence_Expiry": None,
        "Discount_Flag": int(c["Discount_Flag"]),
        "Created_At": first_booking.get(int(c["Customer_ID"]), today_start) - timedelta(days=1)}
        for c in raw["customer"]]

    interval = policy.integer("SERVICE_INTERVAL_KM")
    min_km = policy.num("MIN_KM_PER_DAY_BILLED")
    out.tables["Vehicle"] = [{
        "Vehicle_ID": int(v["Vehicle_ID"]), "Reg_No": v["Reg_No"], "Type": v["Type"], "Fuel_Type": None,
        "Year_Mfg": None, "Mileage_KM": round(km.get(int(v["Vehicle_ID"]), 0.0)),
        "Next_Service_KM": round(km.get(int(v["Vehicle_ID"]), 0.0)) + interval, "Last_Service_Date": today,
        "Per_KM_Price_Basic": round(float(v["Base_Rate"]) / min_km, 2), "Vehicle_Condition": v["Condition"],
        "Status": "Available", "Branch_ID": int(v["Branch_ID"])} for v in raw["vehicle"]]

    out.tables["Vehicle"] += extra_vehicles(raw["vehicle"], out.tables["Branch"], today, interval, min_km)
    rep["extra_vehicles_added"] = len(out.tables["Vehicle"]) - len(raw["vehicle"])

    out.tables["Driver"] = [{
        "Driver_ID": int(d["Driver_ID"]), "Name": d["Name"], "Phone": None, "Licence_No": d["Licence_No"],
        "Availability": "OffDuty" if d["Availability"] == "On Leave" else "Available",
        "Monthly_Salary": DEFAULT_SALARY, "Joined_On": JOINED_ON, "Branch_ID": int(d["Branch_ID"])}
        for d in raw["driver"]]

    out.tables["Booking"] = bookings
    out.tables["Trip"] = trips

    # Odometer at each service = km of the vehicle's trips that ended before the service date.
    ends: dict[int, list[tuple[datetime, int]]] = defaultdict(list)
    vehicle_of = {b["Booking_ID"]: b["Vehicle_ID"] for b in bookings}
    for t in trips:
        if t["Status"] == "Completed":
            ends[vehicle_of[t["Booking_ID"]]].append((t["End_Time"], t["End_Odometer"]))
    for lst in ends.values():
        lst.sort()
    maint = []
    for m in raw["maintenance"]:
        vid, d = int(m["Vehicle_ID"]), date.fromisoformat(m["Service_Date"])
        before = [odo for end, odo in ends[vid] if (end + IST).date() <= d]
        maint.append({"Maint_ID": int(m["Maint_ID"]), "Vehicle_ID": vid, "Service_Date": d,
                      "Service_Type": m["Service_Type"], "Cost": float(m["Cost"]),
                      "Odometer_At_Service": before[-1] if before else 0, "Remarks": m["Remarks"] or None})
    out.tables["Maintenance"] = maint

    trip_by_id = {t["Trip_ID"]: t for t in trips}
    cap = now_utc() - timedelta(minutes=1)
    out.tables["Rating"] = [{
        "Rating_ID": int(r["Rating_ID"]), "Trip_ID": int(r["Trip_ID"]), "Customer_ID": int(r["Customer_ID"]),
        "Car_Score": int(r["Score"]), "Driver_Score": int(r["Score"]), "Value_Score": int(r["Score"]),
        "Comment_Ref": None,
        "Created_At": min(trip_by_id[int(r["Trip_ID"])]["End_Time"] + timedelta(days=1), cap)}
        for r in raw["rating"]]
    rep["imported_rows"] = {k: len(v) for k, v in out.tables.items()}
    return out


# ------------------------------------------------------------------ writing
TABLES = ["Relocation_Deal", "Service_Request", "Rating", "Trip", "Booking", "Maintenance", "Relocation_Plan", "Demand_Forecast", "Price_Factor",
          "Entity_Flag", "ML_Model_Run", "Admin_User", "Driver", "Vehicle", "Customer", "Branch"]


def wipe() -> None:
    """Remove all business data (Policy and Vehicle_Type are kept)."""
    with mysql.connect() as c:
        mysql.execute("SET FOREIGN_KEY_CHECKS = 0", conn=c)
        for t in TABLES:
            mysql.execute(f"DELETE FROM {t}", conn=c)
            mysql.execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1", conn=c)
        mysql.execute("SET FOREIGN_KEY_CHECKS = 1", conn=c)
    db = mongo.get_db()
    if db is not None:
        for name in [*mongo.INDEXES, "seed_info"]:
            db[name].delete_many({})


def insert(table: str, rows: list[dict[str, Any]], legacy: bool = False, chunk: int = 2000) -> None:
    if not rows:
        return
    cols = [c for c in rows[0] if not c.startswith("_")]
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"
    for i in range(0, len(rows), chunk):
        with mysql.connect() as c:
            if legacy:  # same connection: lets past trips through the driver rules (see triggers.sql)
                c.execute(text("SET @legacy_import = 1"))
            c.execute(text(sql), rows[i:i + chunk])
            if legacy:
                c.execute(text("SET @legacy_import = 0"))


def staff_username(city: str) -> str:
    """'Thiruvananthapuram' -> 'staff_thiruvananthapuram' (letters and digits only)."""
    return "staff_" + re.sub(r"[^a-z0-9]", "", city.lower())


def admin_users(branch_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The admin plus one branch-staff login per branch (all with the documented demo password).

    staff_bengaluru keeps Admin_ID 2, as before; the others follow in Branch_ID order."""
    rows: list[dict[str, Any]] = [{"Admin_ID": 1, "Username": "admin", "Password_Hash": hash_password(DEMO_PASSWORDS["admin"]),
                                   "Role": "Admin", "Branch_ID": None}]
    staff_hash = hash_password(STAFF_PASSWORD)  # one bcrypt hash for the shared demo password keeps the import fast
    ordered = sorted(branch_rows, key=lambda b: (b["City"] != "Bengaluru", b["Branch_ID"]))
    seen: set[str] = set()
    for b in ordered:
        name = staff_username(b["City"])
        if name in seen:  # two branches in one city: add the branch id
            name = f"{name}_{b['Branch_ID']}"
        seen.add(name)
        rows.append({"Admin_ID": len(rows) + 1, "Username": name, "Password_Hash": staff_hash,
                     "Role": "BranchStaff", "Branch_ID": b["Branch_ID"]})
    return rows


def write(data: Imported) -> None:
    wipe()
    data.report["old_models_removed"] = registry.remove_all()  # they were trained on the previous data
    t = data.tables
    insert("Branch", t["Branch"])
    insert("Admin_User", admin_users(t["Branch"]))
    for name in ("Customer", "Vehicle", "Driver", "Booking"):
        insert(name, t[name])
    insert("Trip", t["Trip"], legacy=True)
    insert("Maintenance", t["Maintenance"])
    insert("Rating", t["Rating"])
    db = mongo.get_db()
    if db is not None:
        db.seed_info.insert_one({"import": data.report, "created_at": datetime.now(timezone.utc)})


def run(small: bool = False) -> dict[str, Any]:
    policy.clear_cache()
    data = build(small)
    write(data)
    return data.report


def main() -> None:
    ap = argparse.ArgumentParser(description="Import the team dataset (data/dataset/*.csv)")
    ap.add_argument("--small", action="store_true", help="only the last 120 days + future bookings (for tests)")
    args = ap.parse_args()
    rep = run(args.small)
    print("Imported the team dataset:")
    for table, n in rep["imported_rows"].items():
        src = rep["source_rows"].get(table.lower())
        print(f"  {table:12s} {n:>7,}" + (f"   (dataset: {src:,})" if src is not None else ""))
    print(f"  future bookings cancelled because they overlapped an earlier booking of the same car: "
          f"{rep['future_bookings_cancelled_for_overlap']:,}")
    print(f"  reservations whose start had already passed, imported as Cancelled no-shows: "
          f"{rep['past_reservations_cancelled_as_no_show']:,}")
    print(f"  future reservations cancelled so that at most {FUTURE_BOOKED_SHARE:.0%} of fleet hours are booked: "
          f"{rep['future_bookings_cancelled_to_free_cars']:,}")


if __name__ == "__main__":
    main()
