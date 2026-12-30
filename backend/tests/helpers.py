"""Helpers that build small, known data sets for the tests."""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache

from app.db import mysql

DATA_TABLES = [
    "Relocation_Deal", "Service_Request", "Rating", "Trip", "Booking", "Maintenance", "Relocation_Plan",
    "Demand_Forecast", "Price_Factor",
    "Entity_Flag", "ML_Model_Run", "Admin_User", "Driver", "Vehicle", "Customer", "Branch",
]
CUSTOMER_PASSWORD = "Demo@1234"
STAFF_PASSWORD = "Staff@1234"
ADMIN_PASSWORD = "Admin@1234"


@lru_cache
def pw_hash(plain: str) -> str:
    # bcrypt is slow on purpose; hash each test password only once per run.
    from app.security import hash_password

    return hash_password(plain)


@dataclass
class Seeded:
    branch_a: int = 0  # Indiranagar
    branch_b: int = 0  # Majestic
    sedan1: int = 0
    sedan2: int = 0
    scooter: int = 0
    suv_b: int = 0
    customer: int = 0
    customer2: int = 0
    driver1: int = 0
    driver2: int = 0
    driver_b: int = 0
    admin: int = 0
    staff_a: int = 0
    staff_b: int = 0
    extra: dict[str, int] = field(default_factory=dict)


def db_now() -> datetime:
    """Current UTC time according to the database (what the procedures compare with)."""
    return mysql.scalar("SELECT UTC_TIMESTAMP()")


def truncate_all() -> None:
    with mysql.connect() as c:
        mysql.execute("SET FOREIGN_KEY_CHECKS = 0", conn=c)
        for t in DATA_TABLES:
            mysql.execute(f"TRUNCATE TABLE {t}", conn=c)
        mysql.execute("SET FOREIGN_KEY_CHECKS = 1", conn=c)


def add_branch(name: str, lat: float, lng: float) -> int:
    # Contact_No is UNIQUE, so each test branch gets its own number (derived from the name)
    contact = f"080-4{zlib.crc32(name.encode()) % 10_000_000:07d}"
    return mysql.execute(
        "INSERT INTO Branch (Branch_Name, City, Address, Latitude, Longitude, Contact_No, "
        "Capacity_TwoWheeler, Capacity_FourWheeler, Capacity_Driver) "
        "VALUES (:n, 'Bengaluru', 'Test address', :lat, :lng, :c, 30, 40, 12)",
        {"n": name, "lat": lat, "lng": lng, "c": contact},
    )


def add_vehicle(reg: str, vtype: str, branch: int, price: float = 30.0, mileage: int = 10000,
                next_service: int = 14000, year: int = 2022, condition: str = "Good",
                last_service: date | None = None) -> int:
    return mysql.execute(
        "INSERT INTO Vehicle (Reg_No, Type, Fuel_Type, Year_Mfg, Mileage_KM, Next_Service_KM, "
        "Last_Service_Date, Per_KM_Price_Basic, Vehicle_Condition, Branch_ID) "
        "VALUES (:r, :t, 'Petrol', :y, :m, :ns, :ls, :p, :c, :b)",
        {"r": reg, "t": vtype, "y": year, "m": mileage, "ns": next_service,
         "ls": last_service or (date.today() - timedelta(days=30)), "p": price, "c": condition, "b": branch},
    )


def add_customer(name: str, email: str, phone: str, licence: str, expiry: date) -> int:
    return mysql.execute(
        "INSERT INTO Customer (Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry) "
        "VALUES (:n, :p, :e, :h, :l, :x)",
        {"n": name, "p": phone, "e": email, "h": pw_hash(CUSTOMER_PASSWORD), "l": licence, "x": expiry},
    )


def add_driver(name: str, licence: str, branch: int, salary: float = 22000) -> int:
    return mysql.execute(
        "INSERT INTO Driver (Name, Phone, Licence_No, Monthly_Salary, Joined_On, Branch_ID) "
        "VALUES (:n, '9000000000', :l, :s, '2024-01-01', :b)",
        {"n": name, "l": licence, "s": salary, "b": branch},
    )


def add_admin(username: str, role: str, branch: int | None, password: str) -> int:
    return mysql.execute(
        "INSERT INTO Admin_User (Username, Password_Hash, Role, Branch_ID) VALUES (:u, :h, :r, :b)",
        {"u": username, "h": pw_hash(password), "r": role, "b": branch},
    )


def insert_booking(customer: int, vehicle: int, pickup: int, drop: int, start: datetime, end: datetime,
                   status: str = "Reserved", driver: int | None = None, trip_status: str | None = None,
                   est_km: float = 100, price: float = 2000) -> tuple[int, int]:
    """Insert a booking + trip directly (bypassing sp_create_booking, e.g. for past data).

    Triggers still run, so integrity rules are enforced here too.
    """
    trip_status = trip_status or {"Reserved": "Scheduled", "Active": "InProgress",
                                  "Completed": "Completed", "Cancelled": "Cancelled"}[status]
    with mysql.connect() as c:
        bid = mysql.execute(
            "INSERT INTO Booking (Customer_ID, Vehicle_ID, Pickup_Branch_ID, Drop_Branch_ID, Start_Date, End_Date, "
            "Est_KM, Driver_Requested, Est_Price, Status) VALUES (:c, :v, :p, :d, :s, :e, :km, :dr, :pr, :st)",
            {"c": customer, "v": vehicle, "p": pickup, "d": drop, "s": start, "e": end, "km": est_km,
             "dr": driver is not None, "pr": price, "st": status},
            conn=c,
        )
        tid = mysql.execute(
            "INSERT INTO Trip (Booking_ID, Driver_ID, Status, Distance_KM, Final_Price) VALUES (:b, :d, :s, :km, :fp)",
            {"b": bid, "d": driver, "s": trip_status,
             "km": est_km if trip_status == "Completed" else None,
             "fp": price if trip_status == "Completed" else None},
            conn=c,
        )
    return bid, tid


def seed_minimal() -> Seeded:
    s = Seeded()
    s.branch_a = add_branch("Indiranagar", 12.9784, 77.6408)
    s.branch_b = add_branch("Majestic (City Railway Station)", 12.9767, 77.5713)
    s.sedan1 = add_vehicle("KA03MK0001", "Sedan", s.branch_a)
    s.sedan2 = add_vehicle("KA03MK0002", "Sedan", s.branch_a)
    s.scooter = add_vehicle("KA03MK0003", "Two-Wheeler", s.branch_a, price=8.75)
    s.suv_b = add_vehicle("KA03MK0004", "SUV", s.branch_b, price=44.30)
    s.customer = add_customer("Asha Rao", "asha@test.in", "9811111111", "KA0120200001", date(2032, 1, 1))
    s.customer2 = add_customer("Ravi Kumar", "ravi@test.in", "9822222222", "KA0120200002", date(2032, 1, 1))
    s.driver1 = add_driver("Driver One", "DL-A-0001", s.branch_a)
    s.driver2 = add_driver("Driver Two", "DL-A-0002", s.branch_a)
    s.driver_b = add_driver("Driver Bee", "DL-B-0001", s.branch_b)
    s.admin = add_admin("admin", "Admin", None, ADMIN_PASSWORD)
    s.staff_a = add_admin("staff_a", "BranchStaff", s.branch_a, STAFF_PASSWORD)
    s.staff_b = add_admin("staff_b", "BranchStaff", s.branch_b, STAFF_PASSWORD)
    return s
