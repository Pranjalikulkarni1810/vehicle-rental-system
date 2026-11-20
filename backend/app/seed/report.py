"""Print what is in the databases and check that the data makes sense.

    python -m app.seed.report      (exit code 1 if any sanity check fails)
"""
from __future__ import annotations

import sys
from typing import Any

from app.db import mongo, mysql

TABLES = ["Branch", "Customer", "Vehicle", "Driver", "Booking", "Trip", "Rating", "Maintenance", "Admin_User",
          "Policy", "Vehicle_Type_Cost", "Relocation_Plan", "Demand_Forecast", "Price_Factor", "Entity_Flag",
          "ML_Model_Run"]

# name -> (SQL returning a count of BAD rows, explanation)
CHECKS: dict[str, tuple[str, str]] = {
    "no overlapping live bookings": (
        "SELECT COUNT(*) FROM Booking a JOIN Booking b ON a.Vehicle_ID = b.Vehicle_ID AND a.Booking_ID < b.Booking_ID "
        "WHERE a.Status IN ('Reserved','Active') AND b.Status IN ('Reserved','Active') "
        "AND a.Start_Date < b.End_Date AND a.End_Date > b.Start_Date", "pairs of overlapping bookings"),
    "no vehicle used by two completed trips at once": (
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


def planted_cases() -> list[dict[str, Any]]:
    db = mongo.get_db()
    info = db.seed_info.find_one() if db is not None else None
    if not info:
        return []
    out: list[dict[str, Any]] = []
    for vid in info["planted"]["poor_car_vehicles"] + info["planted"]["overpriced_vehicles"]:
        row = mysql.fetch_one(
            "SELECT v.Vehicle_ID, v.Reg_No, v.Type, v.Status, v.Rating_Price_Multiplier, "
            "ROUND(AVG(r.Car_Score), 2) AS Avg_Car, ROUND(AVG(r.Value_Score), 2) AS Avg_Value, COUNT(r.Rating_ID) AS N "
            "FROM Vehicle v LEFT JOIN Booking b ON b.Vehicle_ID = v.Vehicle_ID "
            "LEFT JOIN Trip t ON t.Booking_ID = b.Booking_ID LEFT JOIN Rating r ON r.Trip_ID = t.Trip_ID "
            "WHERE v.Vehicle_ID = :v GROUP BY v.Vehicle_ID", {"v": vid})
        if row:
            row["Case"] = "poor car score" if vid in info["planted"]["poor_car_vehicles"] else "over-priced"
            out.append(row)
    for did in info["planted"]["poor_drivers"]:
        row = mysql.fetch_one(
            "SELECT d.Driver_ID, d.Name, d.Priority_Weight, ROUND(AVG(r.Driver_Score), 2) AS Avg_Driver, "
            "COUNT(r.Rating_ID) AS N FROM Driver d LEFT JOIN Trip t ON t.Driver_ID = d.Driver_ID "
            "LEFT JOIN Rating r ON r.Trip_ID = t.Trip_ID WHERE d.Driver_ID = :d GROUP BY d.Driver_ID", {"d": did})
        if row:
            row["Case"] = "poor driver score"
            out.append(row)
    return out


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
    print("== Planted problem cases (the rating rules should flag these) ==")
    for row in planted_cases():
        print("  " + ", ".join(f"{k}={v}" for k, v in row.items()))
    print("== Sanity checks ==")
    failed = 0
    for name, bad, what in run_checks():
        ok = bad == 0
        failed += not ok
        print(f"  [{'OK' if ok else 'FAIL'}] {name}" + ("" if ok else f" ({bad} {what})"))
    print("All checks OK." if not failed else f"{failed} check(s) FAILED.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
