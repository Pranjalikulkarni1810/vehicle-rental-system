"""Stored procedures and functions: happy paths and every error code."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.db import mysql
from app.db.mysql import DbRuleError, call_proc
from app.services import policy
from tests.helpers import Seeded, db_now, insert_booking


def book(s: Seeded, vehicle: int, start: datetime, end: datetime, *, customer: int | None = None,
         pickup: int | None = None, drop: int | None = None, km: float = 100, driver: int | None = None,
         price: float = 2500) -> int:
    out = call_proc("sp_create_booking", [
        customer or s.customer, vehicle, pickup or s.branch_a, drop or pickup or s.branch_a,
        start, end, km, driver is not None, driver, price, None], out_params=1)
    return int(out[0])


def code_of(fn) -> str:  # type: ignore[no-untyped-def]
    with pytest.raises(DbRuleError) as err:
        fn()
    return err.value.code


def trip_of(booking: int) -> int:
    return int(mysql.scalar("SELECT Trip_ID FROM Trip WHERE Booking_ID = :b", {"b": booking}))


# ---------------------------------------------------------------- functions
@pytest.mark.parametrize("trips,expected", [(0, 0), (2, 0), (3, 0.03), (5, 0.03), (6, 0.05), (9, 0.05),
                                            (10, 0.08), (19, 0.08), (20, 0.12), (100, 0.12)])
def test_loyalty_discount_boundaries(db: Seeded, trips: int, expected: float) -> None:
    sql_value = float(mysql.scalar("SELECT fn_loyalty_discount(:t)", {"t": trips}))
    assert sql_value == pytest.approx(expected)
    assert policy.loyalty_rate(trips) == pytest.approx(expected)  # Python copy agrees


def test_vehicle_branch_at_follows_future_bookings(db: Seeded) -> None:
    now = db_now()
    b1 = book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=2), drop=db.branch_b)
    assert b1 > 0
    later = now + timedelta(days=3)
    assert mysql.scalar("SELECT fn_vehicle_branch_at(:v, :t)", {"v": db.sedan1, "t": later}) == db.branch_b
    assert mysql.scalar("SELECT fn_vehicle_branch_at(:v, :t)", {"v": db.sedan1, "t": now}) == db.branch_a
    # So a later trip must start at Majestic (B), not Indiranagar (A)
    assert code_of(lambda: book(db, db.sedan1, later, later + timedelta(days=1))) == "VEHICLE_NOT_AT_PICKUP"
    book(db, db.sedan1, later, later + timedelta(days=1), pickup=db.branch_b)


def return_plans(booking: int) -> list[dict]:  # type: ignore[type-arg]
    return mysql.fetch_all("SELECT * FROM Relocation_Plan WHERE Booking_ID = :b", {"b": booking})


def test_one_way_refused_when_next_booking_is_too_close(db: Seeded) -> None:
    now = db_now().replace(hour=8, minute=0, second=0)
    # later trip from A the day after the one-way ends, at 10:00 - no free day to bring the car back
    book(db, db.sedan1, now + timedelta(days=3, hours=2), now + timedelta(days=4))
    code = code_of(lambda: book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=2), drop=db.branch_b))
    assert code == "VEHICLE_NOT_AVAILABLE"


def test_one_way_with_a_free_day_plans_the_return(db: Seeded) -> None:
    now = db_now().replace(hour=8, minute=0, second=0)
    end = now + timedelta(days=2)
    book(db, db.sedan1, now + timedelta(days=5), now + timedelta(days=6))  # later trip from A
    one_way = book(db, db.sedan1, now + timedelta(days=1), end, drop=db.branch_b)
    [plan] = return_plans(one_way)
    assert (plan["Status"], plan["From_Branch_ID"], plan["To_Branch_ID"]) == ("Approved", db.branch_b, db.branch_a)
    assert plan["Planned_Date"] == (end + timedelta(days=1)).date()
    assert float(plan["Distance_KM"]) > 0 and float(plan["Cost"]) > 0
    # same distance as the Python formula
    from app.services import geo
    geo.clear_cache()
    assert float(plan["Distance_KM"]) == pytest.approx(geo.road_km(db.branch_b, db.branch_a), abs=0.1)


def test_one_way_without_later_booking_needs_no_return(db: Seeded) -> None:
    now = db_now()
    one_way = book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=2), drop=db.branch_b)
    assert return_plans(one_way) == []


def test_cancelling_a_one_way_drops_its_return(db: Seeded) -> None:
    now = db_now().replace(hour=8, minute=0, second=0)
    book(db, db.sedan1, now + timedelta(days=5), now + timedelta(days=6))
    one_way = book(db, db.sedan1, now + timedelta(days=2), now + timedelta(days=3), drop=db.branch_b)
    call_proc("sp_cancel_booking", [one_way, db.customer], out_params=1)
    assert [p["Status"] for p in return_plans(one_way)] == ["Rejected"]


# ---------------------------------------------------------------- sp_create_booking
def test_create_booking_happy_path(db: Seeded) -> None:
    now = db_now()
    bid = book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=2), driver=db.driver1)
    row = mysql.fetch_one("SELECT b.Status, b.Payment_Status, t.Status AS Trip_Status, t.Driver_ID "
                          "FROM Booking b JOIN Trip t ON t.Booking_ID = b.Booking_ID WHERE b.Booking_ID = :b",
                          {"b": bid})
    assert row == {"Status": "Reserved", "Payment_Status": "Pending", "Trip_Status": "Scheduled",
                   "Driver_ID": db.driver1}


def test_create_booking_overlap(db: Seeded) -> None:
    now = db_now()
    book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=3))
    assert code_of(lambda: book(db, db.sedan1, now + timedelta(days=2), now + timedelta(days=4),
                                customer=db.customer2)) == "VEHICLE_OVERLAP"
    # exact same start hits the UNIQUE(Vehicle_ID, Start_Date) key -> also VEHICLE_OVERLAP
    assert code_of(lambda: book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=1, hours=5),
                                customer=db.customer2)) == "VEHICLE_OVERLAP"


def test_create_booking_licence_expired(db: Seeded) -> None:
    now = db_now()
    mysql.execute("UPDATE Customer SET Licence_Expiry = :d WHERE Customer_ID = :c",
                  {"d": (now + timedelta(days=2)).date(), "c": db.customer2})
    code = code_of(lambda: book(db, db.sedan1, now + timedelta(days=1), now + timedelta(days=5), customer=db.customer2))
    assert code == "LICENCE_EXPIRED"


def test_create_booking_vehicle_not_available(db: Seeded) -> None:
    now = db_now()
    mysql.execute("UPDATE Vehicle SET Status = 'Maintenance' WHERE Vehicle_ID = :v", {"v": db.sedan2})
    assert code_of(lambda: book(db, db.sedan2, now + timedelta(days=1), now + timedelta(days=2))) == "VEHICLE_NOT_AVAILABLE"


def test_create_booking_vehicle_not_at_pickup(db: Seeded) -> None:
    now = db_now()
    # the SUV is parked at Majestic (B), not Indiranagar (A)
    assert code_of(lambda: book(db, db.suv_b, now + timedelta(days=1), now + timedelta(days=2))) == "VEHICLE_NOT_AT_PICKUP"


def test_create_booking_service_due(db: Seeded) -> None:
    now = db_now()
    mysql.execute("UPDATE Vehicle SET Next_Service_KM = Mileage_KM + 120 WHERE Vehicle_ID = :v", {"v": db.sedan2})
    # 120 km left < 100 km trip + 50 km buffer
    assert code_of(lambda: book(db, db.sedan2, now + timedelta(days=1), now + timedelta(days=2), km=100)) == "SERVICE_DUE"


def test_create_booking_start_in_past(db: Seeded) -> None:
    now = db_now()
    assert code_of(lambda: book(db, db.sedan1, now - timedelta(hours=2), now + timedelta(days=1))) == "START_IN_PAST"


def test_create_booking_driver_rules(db: Seeded) -> None:
    now = db_now()
    s, e = now + timedelta(days=1), now + timedelta(days=2)
    # driver requested but none given
    assert code_of(lambda: call_proc("sp_create_booking", [db.customer, db.sedan1, db.branch_a, db.branch_a, s, e,
                                                           100, True, None, 2000, None], 1)) == "DRIVER_REQUIRED"
    # driver based at another branch
    assert code_of(lambda: book(db, db.sedan1, s, e, driver=db.driver_b)) == "DRIVER_NOT_AT_PICKUP"


# ---------------------------------------------------------------- start / complete
def _reserved_soon(db: Seeded, driver: int | None = None, start_in: timedelta = timedelta(hours=1)) -> tuple[int, int]:
    now = db_now()
    bid = book(db, db.sedan1, now + start_in, now + start_in + timedelta(days=1), drop=db.branch_b, driver=driver)
    return bid, trip_of(bid)


def test_start_trip_rules(db: Seeded) -> None:
    _, trip = _reserved_soon(db, driver=db.driver1)
    assert code_of(lambda: call_proc("sp_start_trip", [trip, 10020, db.staff_a])) == "ODOMETER_MISMATCH"
    assert code_of(lambda: call_proc("sp_start_trip", [trip, 10000, db.staff_b])) == "WRONG_BRANCH"
    call_proc("sp_start_trip", [trip, 10003, db.staff_a])  # within the 5 km tolerance
    row = mysql.fetch_one("SELECT t.Status, t.Start_Odometer, b.Status AS B, d.Availability FROM Trip t "
                          "JOIN Booking b ON b.Booking_ID = t.Booking_ID JOIN Driver d ON d.Driver_ID = t.Driver_ID "
                          "WHERE t.Trip_ID = :t", {"t": trip})
    assert row == {"Status": "InProgress", "Start_Odometer": 10003, "B": "Active", "Availability": "OnTrip"}
    assert code_of(lambda: call_proc("sp_start_trip", [trip, 10003, db.staff_a])) == "TRIP_NOT_SCHEDULED"


def test_start_trip_too_early(db: Seeded) -> None:
    _, trip = _reserved_soon(db, start_in=timedelta(hours=5))
    assert code_of(lambda: call_proc("sp_start_trip", [trip, 10000, db.admin])) == "TOO_EARLY_TO_START"


def test_complete_trip_moves_vehicle_and_driver(db: Seeded) -> None:
    bid, trip = _reserved_soon(db, driver=db.driver1)
    assert code_of(lambda: call_proc("sp_complete_trip", [trip, 10200, db.branch_b, 3000])) == "TRIP_NOT_IN_PROGRESS"
    call_proc("sp_start_trip", [trip, 10000, db.admin])
    assert code_of(lambda: call_proc("sp_complete_trip", [trip, 9000, db.branch_b, 3000])) == "ODOMETER_INVALID"
    call_proc("sp_complete_trip", [trip, 10240, db.branch_b, 3100])
    v = mysql.fetch_one("SELECT Mileage_KM, Branch_ID, Status FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan1})
    assert v == {"Mileage_KM": 10240, "Branch_ID": db.branch_b, "Status": "Available"}
    d = mysql.fetch_one("SELECT Availability, Branch_ID FROM Driver WHERE Driver_ID = :d", {"d": db.driver1})
    assert d == {"Availability": "Available", "Branch_ID": db.branch_b}
    t = mysql.fetch_one("SELECT Status, Distance_KM, Final_Price FROM Trip WHERE Trip_ID = :t", {"t": trip})
    assert t["Status"] == "Completed" and float(t["Distance_KM"]) == 240 and float(t["Final_Price"]) == 3100
    b = mysql.fetch_one("SELECT Status, Payment_Status FROM Booking WHERE Booking_ID = :b", {"b": bid})
    assert b == {"Status": "Completed", "Payment_Status": "Paid"}


def test_request_return_rules(db: Seeded) -> None:
    bid, trip = _reserved_soon(db)
    assert code_of(lambda: call_proc("sp_request_return", [bid, db.customer])) == "TRIP_NOT_IN_PROGRESS"
    call_proc("sp_start_trip", [trip, 10000, db.admin])
    assert code_of(lambda: call_proc("sp_request_return", [bid, db.customer2])) == "NOT_OWNER"
    assert code_of(lambda: call_proc("sp_request_return", [999999, db.customer])) == "BOOKING_NOT_FOUND"
    call_proc("sp_request_return", [bid, db.customer])
    t = mysql.fetch_one("SELECT Status, Return_Requested_At FROM Trip WHERE Trip_ID = :t", {"t": trip})
    assert t["Status"] == "InProgress" and t["Return_Requested_At"] is not None  # staff still complete it
    assert code_of(lambda: call_proc("sp_request_return", [bid, db.customer])) == "RETURN_ALREADY_REQUESTED"
    call_proc("sp_complete_trip", [trip, 10100, db.branch_b, 3000])
    assert code_of(lambda: call_proc("sp_request_return", [bid, db.customer])) == "TRIP_NOT_IN_PROGRESS"


def test_complete_trip_sets_loyalty_flag_at_first_tier(db: Seeded) -> None:
    for day in (1, 2):  # two past completed trips
        insert_booking(db.customer, db.sedan2, db.branch_a, db.branch_a,
                       datetime(2025, 2, day, 9), datetime(2025, 2, day, 18), status="Completed")
    _, trip = _reserved_soon(db)
    call_proc("sp_start_trip", [trip, 10000, db.admin])
    call_proc("sp_complete_trip", [trip, 10100, db.branch_b, 2000])
    assert mysql.scalar("SELECT Discount_Flag FROM Customer WHERE Customer_ID = :c", {"c": db.customer}) == 1
    assert float(mysql.scalar("SELECT Loyalty_Discount FROM v_customer_stats WHERE Customer_ID = :c",
                              {"c": db.customer})) == pytest.approx(0.03)


def test_complete_trip_past_service_point_goes_to_maintenance(db: Seeded) -> None:
    mysql.execute("UPDATE Vehicle SET Next_Service_KM = 10400 WHERE Vehicle_ID = :v", {"v": db.sedan1})
    now = db_now()
    bid = book(db, db.sedan1, now + timedelta(hours=1), now + timedelta(days=1), km=200)
    trip = trip_of(bid)
    call_proc("sp_start_trip", [trip, 10000, db.admin])
    call_proc("sp_complete_trip", [trip, 10450, db.branch_a, 2000])
    assert mysql.scalar("SELECT Status FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan1}) == "Maintenance"
    flag = mysql.fetch_one("SELECT Flag_Type, Reason, Status FROM Entity_Flag WHERE Entity_ID = :v", {"v": db.sedan1})
    assert flag == {"Flag_Type": "NeedsService", "Reason": "Service interval reached", "Status": "Open"}
    # logging a service brings it back and resolves the flag
    call_proc("sp_log_service", [db.sedan1, "Periodic", 4500, 10450, "oil + filters"])
    v = mysql.fetch_one("SELECT Status, Next_Service_KM, Vehicle_Condition, Last_Service_Date FROM Vehicle "
                        "WHERE Vehicle_ID = :v", {"v": db.sedan1})
    assert v["Status"] == "Available" and v["Next_Service_KM"] == 15450 and v["Vehicle_Condition"] == "Excellent"
    assert v["Last_Service_Date"] == now.date()
    assert mysql.scalar("SELECT Status FROM Entity_Flag WHERE Entity_ID = :v", {"v": db.sedan1}) == "Resolved"


def test_log_service_refuses_retired_vehicle(db: Seeded) -> None:
    mysql.execute("UPDATE Vehicle SET Status = 'Retired' WHERE Vehicle_ID = :v", {"v": db.sedan2})
    assert code_of(lambda: call_proc("sp_log_service", [db.sedan2, "Periodic", 100, None, None])) == "VEHICLE_RETIRED"


# ---------------------------------------------------------------- cancellation
def test_cancel_more_than_24h_before_is_free(db: Seeded) -> None:
    now = db_now()
    bid = book(db, db.sedan1, now + timedelta(hours=30), now + timedelta(hours=50), price=4000)
    assert code_of(lambda: call_proc("sp_cancel_booking", [bid, db.customer2], 1)) == "NOT_OWNER"
    fee = call_proc("sp_cancel_booking", [bid, db.customer], 1)[0]
    assert float(fee) == 0
    row = mysql.fetch_one("SELECT b.Status, b.Payment_Status, t.Status AS T FROM Booking b JOIN Trip t "
                          "ON t.Booking_ID = b.Booking_ID WHERE b.Booking_ID = :b", {"b": bid})
    assert row == {"Status": "Cancelled", "Payment_Status": "Refunded", "T": "Cancelled"}
    assert code_of(lambda: call_proc("sp_cancel_booking", [bid, db.customer], 1)) == "NOT_CANCELLABLE"


def test_cancel_within_24h_charges_fee(db: Seeded) -> None:
    now = db_now()
    bid = book(db, db.sedan1, now + timedelta(hours=10), now + timedelta(hours=30), price=4000)
    fee = call_proc("sp_cancel_booking", [bid, db.customer], 1)[0]
    assert float(fee) == pytest.approx(800.00)  # 20% of 4000
    assert mysql.scalar("SELECT Payment_Status FROM Booking WHERE Booking_ID = :b", {"b": bid}) == "PartiallyRefunded"


# ---------------------------------------------------------------- relocation
def _plan(db: Seeded, vehicle: int | None = None, driver: int | None = None, day: date | None = None) -> int:
    return mysql.execute(
        "INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, Driver_ID, From_Branch_ID, To_Branch_ID, "
        "Planned_Date, Distance_KM, Cost, Reason) VALUES (:t, :v, :d, :a, :b, :day, 8.2, 120, 'test')",
        {"t": "Vehicle" if vehicle else "Driver", "v": vehicle, "d": driver, "a": db.branch_a, "b": db.branch_b,
         "day": day or (db_now() + timedelta(days=1)).date()})


def test_execute_relocation(db: Seeded) -> None:
    plan = _plan(db, vehicle=db.sedan2)
    assert code_of(lambda: call_proc("sp_execute_relocation", [plan, db.admin])) == "PLAN_NOT_APPROVED"
    mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved', Decided_By = :a WHERE Plan_ID = :p",
                  {"a": db.admin, "p": plan})
    call_proc("sp_execute_relocation", [plan, db.admin])
    v = mysql.fetch_one("SELECT Branch_ID, Mileage_KM FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan2})
    assert v == {"Branch_ID": db.branch_b, "Mileage_KM": 10008}
    assert mysql.scalar("SELECT Status FROM Relocation_Plan WHERE Plan_ID = :p", {"p": plan}) == "Executed"

    dplan = _plan(db, driver=db.driver2)
    mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved' WHERE Plan_ID = :p", {"p": dplan})
    call_proc("sp_execute_relocation", [dplan, db.admin])
    assert mysql.scalar("SELECT Branch_ID FROM Driver WHERE Driver_ID = :d", {"d": db.driver2}) == db.branch_b


def test_branch_at_follows_executed_relocation(db: Seeded) -> None:
    """Regression: a completed trip that ended at A must not hide a later relocation to B."""
    insert_booking(db.customer, db.sedan2, db.branch_a, db.branch_a, datetime(2025, 6, 1, 9), datetime(2025, 6, 1, 18),
                   status="Completed")
    plan = _plan(db, vehicle=db.sedan2)
    mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved' WHERE Plan_ID = :p", {"p": plan})
    call_proc("sp_execute_relocation", [plan, db.admin])
    tomorrow = db_now() + timedelta(days=1)
    assert mysql.scalar("SELECT fn_vehicle_branch_at(:v, :t)", {"v": db.sedan2, "t": tomorrow}) == db.branch_b
    # ...so it can now be booked from B, and not from A
    book(db, db.sedan2, tomorrow, tomorrow + timedelta(hours=5), pickup=db.branch_b)


def test_lent_car_cannot_come_back_before_its_return_date(db: Seeded) -> None:
    """Regression: executing the automatic return straight away undid the move it was lent for."""
    now = db_now()
    book(db, db.sedan2, now + timedelta(days=8), now + timedelta(days=9))  # next booking, from A
    out = _plan(db, vehicle=db.sedan2, day=(now + timedelta(days=1)).date())
    mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved' WHERE Plan_ID = :p", {"p": out})
    call_proc("sp_execute_relocation", [out, db.admin])
    back = mysql.scalar("SELECT Plan_ID FROM Relocation_Plan WHERE Vehicle_ID = :v AND Status = 'Approved' "
                        "AND From_Branch_ID = :b", {"v": db.sedan2, "b": db.branch_b})
    assert back is not None
    assert code_of(lambda: call_proc("sp_execute_relocation", [back, db.admin])) == "RETURN_NOT_DUE"
    assert mysql.scalar("SELECT Branch_ID FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan2}) == db.branch_b
    # on its planned date the return goes through
    mysql.execute("UPDATE Relocation_Plan SET Planned_Date = DATE(CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '+05:30')) "
                  "WHERE Plan_ID = :p", {"p": back})
    call_proc("sp_execute_relocation", [back, db.admin])
    assert mysql.scalar("SELECT Branch_ID FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan2}) == db.branch_a


def test_relocation_refused_when_vehicle_is_booked(db: Seeded) -> None:
    now = db_now()
    book(db, db.sedan1, now + timedelta(days=1, hours=2), now + timedelta(days=2))
    plan = _plan(db, vehicle=db.sedan1, day=(now + timedelta(days=1)).date())
    mysql.execute("UPDATE Relocation_Plan SET Status = 'Approved' WHERE Plan_ID = :p", {"p": plan})
    assert code_of(lambda: call_proc("sp_execute_relocation", [plan, db.admin])) == "VEHICLE_HAS_BOOKINGS"
