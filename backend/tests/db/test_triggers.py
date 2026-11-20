"""Every trigger error code is provoked at least once, straight against MySQL."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import mysql
from app.db.mysql import DbRuleError
from tests.helpers import Seeded, db_now, insert_booking


def at(day: str, hour: int) -> datetime:
    return datetime.fromisoformat(day) + timedelta(hours=hour)


# ---------------------------------------------------------------- vehicle overlap
def test_overlapping_booking_insert_is_refused(db: Seeded) -> None:
    now = db_now()
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, now + timedelta(days=1), now + timedelta(days=3))
    with pytest.raises(DbRuleError) as err:
        insert_booking(db.customer2, db.sedan1, db.branch_a, db.branch_a,
                       now + timedelta(days=2), now + timedelta(days=4))
    assert err.value.code == "VEHICLE_OVERLAP"


def test_overlapping_booking_update_is_refused(db: Seeded) -> None:
    now = db_now()
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, now + timedelta(days=1), now + timedelta(days=2))
    b2, _ = insert_booking(db.customer2, db.sedan1, db.branch_a, db.branch_a,
                           now + timedelta(days=5), now + timedelta(days=6))
    with pytest.raises(DbRuleError) as err:
        with mysql.connect() as c:
            mysql.execute("UPDATE Booking SET Start_Date = :s WHERE Booking_ID = :b",
                          {"s": now + timedelta(days=1, hours=12), "b": b2}, conn=c)
    assert err.value.code == "VEHICLE_OVERLAP"


def test_cancelled_booking_does_not_block(db: Seeded) -> None:
    now = db_now()
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                   now + timedelta(days=1), now + timedelta(days=3), status="Cancelled")
    insert_booking(db.customer2, db.sedan1, db.branch_a, db.branch_a,
                   now + timedelta(days=2), now + timedelta(days=4))  # no error


def test_check_constraint_end_after_start(db: Seeded) -> None:
    now = db_now()
    with pytest.raises(Exception) as err:
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, now + timedelta(days=2), now + timedelta(days=1))
    assert "ck_booking_dates" in str(err.value)


# ---------------------------------------------------------------- driver rules
def test_driver_overlap_is_refused(db: Seeded) -> None:
    now = db_now()
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                   now + timedelta(days=1), now + timedelta(days=2), driver=db.driver1)
    with pytest.raises(DbRuleError) as err:
        insert_booking(db.customer2, db.sedan2, db.branch_a, db.branch_a,
                       now + timedelta(days=1, hours=5), now + timedelta(days=3), driver=db.driver1)
    assert err.value.code == "DRIVER_OVERLAP"
    # the booking insert was rolled back together with the failed trip insert
    assert mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Vehicle_ID = :v", {"v": db.sedan2}) == 0


def test_driver_month_trip_limit(db: Seeded) -> None:
    # 22 one-hour completed trips in March 2025 = the cap; the 23rd must fail.
    for day in range(1, 23):
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                       at(f"2025-03-{day:02d}", 10), at(f"2025-03-{day:02d}", 11), status="Completed",
                       driver=db.driver1)
    with pytest.raises(DbRuleError) as err:
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                       at("2025-03-25", 10), at("2025-03-25", 11), status="Completed", driver=db.driver1)
    assert err.value.code == "DRIVER_MONTH_LIMIT"


def test_driver_month_hours_limit(db: Seeded) -> None:
    # 20 ten-hour trips = 200 hours; another 10 hours would make 210 > 208.
    for day in range(1, 21):
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                       at(f"2025-04-{day:02d}", 8), at(f"2025-04-{day:02d}", 18), status="Completed",
                       driver=db.driver1)
    with pytest.raises(DbRuleError) as err:
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                       at("2025-04-25", 8), at("2025-04-25", 18), status="Completed", driver=db.driver1)
    assert err.value.code == "DRIVER_HOURS_LIMIT"


def test_driver_must_be_active(db: Seeded) -> None:
    now = db_now()
    mysql.execute("UPDATE Driver SET Status = 'Suspended' WHERE Driver_ID = :d", {"d": db.driver1})
    with pytest.raises(DbRuleError) as err:
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                       now + timedelta(days=1), now + timedelta(days=2), driver=db.driver1)
    assert err.value.code == "DRIVER_NOT_ACTIVE"


def test_driver_hours_count_max_ten_per_day(db: Seeded) -> None:
    # A 3-day booking uses at most 30 driver hours, not 72.
    hours = mysql.scalar("SELECT fn_booking_driver_hours('2025-05-01 09:00', '2025-05-04 09:00')")
    assert float(hours) == 30.0
    assert float(mysql.scalar("SELECT fn_booking_driver_hours('2025-05-01 09:00', '2025-05-01 13:30')")) == 4.5


# ---------------------------------------------------------------- rating rules
def test_rating_before_completion_is_refused(db: Seeded) -> None:
    now = db_now()
    _, trip = insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                             now + timedelta(days=1), now + timedelta(days=2))
    with pytest.raises(DbRuleError) as err:
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score) VALUES (:t, :c, 4, 4)",
                      {"t": trip, "c": db.customer})
    assert err.value.code == "RATING_NOT_ALLOWED"


def test_rating_by_other_customer_or_fake_driver_score_is_refused(db: Seeded) -> None:
    _, trip = insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                             at("2025-01-10", 9), at("2025-01-11", 9), status="Completed")
    for cust, driver_score in ((db.customer2, None), (db.customer, 5)):
        with pytest.raises(DbRuleError) as err:
            mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Driver_Score, Value_Score) "
                          "VALUES (:t, :c, 4, :d, 4)", {"t": trip, "c": cust, "d": driver_score})
        assert err.value.code == "RATING_NOT_ALLOWED"
    # the owner without a driver score is fine
    mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score) VALUES (:t, :c, 4, 4)",
                  {"t": trip, "c": db.customer})


def test_rating_score_check_constraint(db: Seeded) -> None:
    _, trip = insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a,
                             at("2025-01-10", 9), at("2025-01-11", 9), status="Completed")
    with pytest.raises(Exception) as err:
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score) VALUES (:t, :c, 6, 4)",
                      {"t": trip, "c": db.customer})
    assert "ck_rating_car" in str(err.value)


# ---------------------------------------------------------------- vehicle status guard
def test_retired_vehicle_cannot_return(db: Seeded) -> None:
    mysql.execute("UPDATE Vehicle SET Status = 'Retired' WHERE Vehicle_ID = :v", {"v": db.sedan2})
    with pytest.raises(DbRuleError) as err:
        mysql.execute("UPDATE Vehicle SET Status = 'Available' WHERE Vehicle_ID = :v", {"v": db.sedan2})
    assert err.value.code == "VEHICLE_RETIRED"


# ---------------------------------------------------------------- Entity_Flag uniqueness
def test_only_one_open_flag_per_type(db: Seeded) -> None:
    sql = ("INSERT INTO Entity_Flag (Entity_Type, Entity_ID, Flag_Type, Reason) "
           "VALUES ('Vehicle', :v, 'NeedsService', 'test')")
    mysql.execute(sql, {"v": db.sedan1})
    with pytest.raises(IntegrityError):
        mysql.execute(sql, {"v": db.sedan1})
    # once resolved, a new open flag is allowed again
    mysql.execute("UPDATE Entity_Flag SET Status = 'Resolved' WHERE Entity_ID = :v", {"v": db.sedan1})
    mysql.execute(sql, {"v": db.sedan1})


def test_relocation_plan_needs_exactly_one_resource(db: Seeded) -> None:
    with pytest.raises(Exception) as err:
        mysql.execute(
            "INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, Driver_ID, From_Branch_ID, To_Branch_ID, "
            "Planned_Date, Distance_KM, Cost, Reason) VALUES ('Vehicle', :v, :d, :a, :b, '2026-01-01', 10, 100, 'x')",
            {"v": db.sedan1, "d": db.driver1, "a": db.branch_a, "b": db.branch_b})
    assert "ck_reloc_one_resource" in str(err.value)


# ---------------------------------------------------------------- views
def test_views_return_rows(db: Seeded) -> None:
    for view in ("v_vehicle_status", "v_customer_stats", "v_branch_stock", "v_driver_month_load", "v_profit_monthly"):
        mysql.fetch_all(f"SELECT * FROM {view} LIMIT 5")
    stock = mysql.fetch_all("SELECT * FROM v_branch_stock WHERE Branch_ID = :b ORDER BY Vehicle_Class", {"b": db.branch_a})
    assert {r["Vehicle_Class"]: int(r["Total"]) for r in stock} == {"FourWheeler": 2, "TwoWheeler": 1}
