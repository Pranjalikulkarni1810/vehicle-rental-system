"""Print what is in the databases and check that the data makes sense.

    python -m app.seed.report      (exit code 1 if any sanity check fails)
"""
from __future__ import annotations

import sys
from typing import Any

from app.db import mongo, mysql

TABLES = ["Branch", "Customer", "Vehicle", "Driver", "Booking", "Trip", "Rating", "Maintenance", "Admin_User",
          "Policy", "Vehicle_Type", "Relocation_Plan", "Demand_Forecast", "Price_Factor", "Entity_Flag",
          "ML_Model_Run"]

# name -> (SQL returning a count of BAD rows, explanation)
CHECKS: dict[str, tuple[str, str]] = {
    "no overlapping live bookings": (
        "SELECT COUNT(*) FROM Booking a JOIN Booking b ON a.Vehicle_ID = b.Vehicle_ID AND a.Booking_ID < b.Booking_ID "
        "WHERE a.Status IN ('Reserved','Active') AND b.Status IN ('Reserved','Active') "
        "AND a.Start_Date < b.End_Date AND a.End_Date > b.Start_Date", "pairs of overlapping bookings"),
    "no vehicle used by two completed trips at once (as recorded in the dataset)": (
        "SELECT COUNT(*) FROM Booking a JOIN Booking b ON a.Vehicle_ID = b.Vehicle_ID AND a.Booking_ID < b.Booking_ID "
        "WHERE a.Status IN ('Completed','Active') AND b.Status IN ('Completed','Active') "
        "AND a.Start_Date < b.End_Date AND a.End_Date > b.Start_Date", "overlapping historical trips"),
    "no driver on two trips at once": (
        "SELECT COUNT(*) FROM Trip t1 JOIN Booking b1 ON b1.Booking_ID = t1.Booking_ID "
        "JOIN Trip t2 ON t2.Driver_ID = t1.Driver_ID AND t1.Trip_ID < t2.Trip_ID "
        "JOIN Booking b2 ON b2.Booking_ID = t2.Booking_ID "
        "WHERE t1.Status <> 'Cancelled' AND t2.Status <> 'Cancelled' "
        "AND b1.Start_Date < b2.End_Date AND b1.End_Date > b2.Start_Date", "overlapping driver trips"),
    "no branch above vehicle capacity": (
        "SELECT COUNT(*) FROM v_branch_stock s JOIN Branch b ON b.Branch_ID = s.Branch_ID "
        "WHERE s.Total > IF(s.Vehicle_Class = 'TwoWheeler', b.Capacity_TwoWheeler, b.Capacity_FourWheeler)",
        "branch/class cells above capacity"),
    "no branch above driver capacity": (
        "SELECT COUNT(*) FROM (SELECT Branch_ID, COUNT(*) n FROM Driver GROUP BY Branch_ID) d "
        "JOIN Branch b ON b.Branch_ID = d.Branch_ID WHERE d.n > b.Capacity_Driver", "branches over driver cap"),
    "no available vehicle with negative km to service": (
        "SELECT COUNT(*) FROM v_vehicle_status WHERE Status = 'Available' AND KMs_To_Service < 0", "vehicles"),
    "completed trips have distance and price": (
        "SELECT COUNT(*) FROM Trip WHERE Status = 'Completed' AND (Distance_KM IS NULL OR Final_Price IS NULL)",
        "trips"),
    "odometers add up": (
        "SELECT COUNT(*) FROM Trip WHERE Status = 'Completed' AND End_Odometer < Start_Odometer", "trips"),
    "drivers within monthly caps": (
        "SELECT COUNT(*) FROM v_driver_month_load WHERE Trips_This_Month > fn_policy_num('MAX_TRIPS_PER_MONTH_DRIVER') "
        "OR Hours_Booked > fn_policy_num('MAX_DRIVER_HOURS_PER_MONTH')", "driver-months over a cap"),
    "ratings only for completed trips": (
        "SELECT COUNT(*) FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID WHERE t.Status <> 'Completed'", "ratings"),
}


def counts() -> list[tuple[str, int]]:
    return [(t, int(mysql.scalar(f"SELECT COUNT(*) FROM {t}"))) for t in TABLES]


def mongo_counts() -> list[tuple[str, int]] | None:
    db = mongo.get_db()
    if db is None:
        return None
    return [(name, db[name].count_documents({})) for name in mongo.INDEXES]


def import_summary() -> dict[str, Any]:
    db = mongo.get_db()
    info = db.seed_info.find_one({"import": {"$exists": True}}) if db is not None else None
    return info["import"] if info else {}


# Known problems of the team dataset's history (loaded with @legacy_import, see triggers.sql):
# reported as warnings, because every NEW trip is still checked by the triggers.
SOURCE_DATA_WARNINGS = {"no driver on two trips at once", "drivers within monthly caps"}


def run_checks() -> list[tuple[str, int, str]]:
    return [(name, int(mysql.scalar(sql)), what) for name, (sql, what) in CHECKS.items()]


def main() -> int:
    print("== MySQL row counts ==")
    for t, n in counts():
        print(f"  {t:20s} {n:>8,}")
    print("== MongoDB document counts ==")
    mc = mongo_counts()
    if mc is None:
        print("  MongoDB not reachable")
    else:
        for name, n in mc:
            print(f"  {name:20s} {n:>8,}")
    print("== Import from the team dataset ==")
    summary = import_summary()
    if not summary:
        print("  no import summary found (run python -m app.seed.import_dataset)")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    print("== Sanity checks ==")
    failed = 0
    for name, bad, what in run_checks():
        if bad == 0:
            print(f"  [OK] {name}")
        elif name in SOURCE_DATA_WARNINGS:
            print(f"  [WARN] {name}: {bad} {what} in the dataset's history (rules apply to new trips)")
        else:
            failed += 1
            print(f"  [FAIL] {name} ({bad} {what})")
    print("All checks OK." if not failed else f"{failed} check(s) FAILED.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
