"""Rating rules and driver assignment, on a small database fixture."""
from __future__ import annotations

from datetime import datetime, timedelta
from itertools import count

import pytest

from app.db import mongo, mysql
from app.services import driver_assignment, rating_rules
from tests.helpers import Seeded, db_now, insert_booking

_day = count(1)


def rated_trip(db: Seeded, vehicle: int, car: int, value: int, driver: int | None = None,
               driver_score: int | None = None, created: datetime | None = None) -> None:
    """One completed past trip + its rating. Each call uses a new day so trips never overlap."""
    d = datetime(2024, 1, 1) + timedelta(days=next(_day))
    _, trip = insert_booking(db.customer, vehicle, db.branch_a, db.branch_a, d, d + timedelta(hours=8),
                             status="Completed", driver=driver)
    mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Driver_Score, Value_Score, Created_At) "
                  "VALUES (:t, :c, :car, :ds, :v, :at)",
                  {"t": trip, "c": db.customer, "car": car, "ds": driver_score, "v": value,
                   "at": created or (db_now() - timedelta(days=30))})


def flags(entity_id: int, flag_type: str, entity_type: str = "Vehicle") -> list[dict]:
    return mysql.fetch_all("SELECT * FROM Entity_Flag WHERE Entity_Type = :e AND Entity_ID = :i AND Flag_Type = :f "
                           "ORDER BY Flag_ID", {"e": entity_type, "i": entity_id, "f": flag_type})


# ------------------------------------------------------------------ driver assignment
def test_driver_tie_goes_to_lowest_id(db: Seeded) -> None:
    now = db_now()
    choice = driver_assignment.choose(db.branch_a, db.branch_a, now + timedelta(days=1), now + timedelta(days=2))
    assert choice is not None and choice.driver_id == db.driver1  # both identical -> lowest id
    # 0.55 x 3.5/5 + 0.30 (below minimum trips) + 0.15 x (1 - 0/22) = 0.835
    assert choice.score == pytest.approx(0.835)


def test_driver_priority_weight_changes_choice(db: Seeded) -> None:
    now = db_now()
    mysql.execute("UPDATE Driver SET Priority_Weight = 0.5 WHERE Driver_ID = :d", {"d": db.driver1})
    choice = driver_assignment.choose(db.branch_a, db.branch_a, now + timedelta(days=1), now + timedelta(days=2))
    assert choice is not None and choice.driver_id == db.driver2


def test_driver_busy_or_elsewhere_is_not_eligible(db: Seeded) -> None:
    now = db_now()
    s, e = now + timedelta(days=1), now + timedelta(days=2)
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, s, e, driver=db.driver1)
    ids = [r["Driver_ID"] for r in driver_assignment.eligible_drivers(db.branch_a, db.branch_a, s, e)]
    assert ids == [db.driver2]  # driver1 busy, driver_b is at the other branch


def test_driver_choice_is_audited(db: Seeded) -> None:
    if not mongo.is_up():
        pytest.skip("MongoDB not running")
    now = db_now()
    driver_assignment.choose(db.branch_a, db.branch_a, now + timedelta(days=1), now + timedelta(days=2))
    doc = mongo.get_db().audit_log.find_one({"action": "driver_chosen"})
    assert doc and "parts" in doc["after"]


# ------------------------------------------------------------------ vehicle rules
def test_needs_service_waits_for_minimum_samples(db: Seeded) -> None:
    for _ in range(4):
        rated_trip(db, db.sedan1, car=1, value=4)
    assert rating_rules.run_vehicle(db.sedan1) == []           # only 4 ratings: no rule fires
    rated_trip(db, db.sedan1, car=2, value=4)
    actions = rating_rules.run_vehicle(db.sedan1)
    assert any("NeedsService" in a for a in actions)
    v = mysql.fetch_one("SELECT Status, Vehicle_Condition FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan1})
    assert v == {"Status": "Maintenance", "Vehicle_Condition": "Fair"}  # hidden from search, one step worse
    assert len(flags(db.sedan1, "NeedsService")) == 1
    assert rating_rules.run_vehicle(db.sedan1) == []           # never a second open flag


def test_good_scores_do_not_fire(db: Seeded) -> None:
    for _ in range(10):
        rated_trip(db, db.sedan1, car=4, value=4)
    assert rating_rules.run_vehicle(db.sedan1) == []


def test_service_resolves_flag_and_starts_fresh(db: Seeded) -> None:
    for _ in range(5):
        rated_trip(db, db.sedan1, car=1, value=4)
    rating_rules.run_vehicle(db.sedan1)
    mysql.call_proc("sp_log_service", [db.sedan1, "Repair", 5000, None, "after complaints"])
    assert flags(db.sedan1, "NeedsService")[0]["Status"] == "Resolved"
    # the old bad ratings are before the service: no new flag
    assert not any("NeedsService" in a for a in rating_rules.run_vehicle(db.sedan1))


def test_retire_review_after_bad_ratings_since_service(db: Seeded) -> None:
    mysql.execute("UPDATE Vehicle SET Last_Service_Date = :d WHERE Vehicle_ID = :v",
                  {"d": (db_now() - timedelta(days=20)).date(), "v": db.sedan2})
    for i in range(5):
        rated_trip(db, db.sedan2, car=2, value=4, created=db_now() - timedelta(days=10 - i))
    actions = rating_rules.run_vehicle(db.sedan2)
    assert any("RetireReview" in a for a in actions)


def test_value_rule_cuts_until_floor_and_recovers(db: Seeded) -> None:
    def mult() -> float:
        return float(mysql.scalar("SELECT Rating_Price_Multiplier FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan1}))

    start = db_now()
    for i in range(5):
        rated_trip(db, db.sedan1, car=4, value=2, created=start - timedelta(hours=10 - i))
    rating_rules.run_vehicle(db.sedan1)
    assert mult() == pytest.approx(0.95)
    rating_rules.run_vehicle(db.sedan1)
    assert mult() == pytest.approx(0.95)  # no NEW ratings since the cut -> no second cut
    for step, expected in ((1, 0.90), (2, 0.85), (3, 0.85)):  # 0.85 is the floor
        for i in range(5):
            rated_trip(db, db.sedan1, car=4, value=2, created=start + timedelta(minutes=10 * step, seconds=i))
        rating_rules.run_vehicle(db.sedan1)
        assert mult() == pytest.approx(expected)
    for i in range(10):  # value recovers (the whole window of 10 is now good) -> one step back up
        rated_trip(db, db.sedan1, car=4, value=5, created=start + timedelta(hours=2, seconds=i))
    rating_rules.run_vehicle(db.sedan1)
    assert mult() == pytest.approx(0.90)


# ------------------------------------------------------------------ driver rules
def test_driver_reduced_then_restored(db: Seeded) -> None:
    def weight() -> float:
        return float(mysql.scalar("SELECT Priority_Weight FROM Driver WHERE Driver_ID = :d", {"d": db.driver1}))

    start = db_now()
    for i in range(5):
        rated_trip(db, db.sedan1, 4, 4, driver=db.driver1, driver_score=2, created=start - timedelta(hours=5 - i))
    rating_rules.run_driver(db.driver1)
    assert weight() == 0.5 and flags(db.driver1, "ReducedTrips", "Driver")[0]["Status"] == "Open"
    for i in range(5):
        rated_trip(db, db.sedan1, 4, 4, driver=db.driver1, driver_score=5, created=start + timedelta(minutes=5, seconds=i))
    rating_rules.run_driver(db.driver1)
    assert weight() == 1.0 and flags(db.driver1, "ReducedTrips", "Driver")[0]["Status"] == "Resolved"


def test_driver_termination_review_needs_ten_ratings(db: Seeded) -> None:
    for _ in range(9):
        rated_trip(db, db.sedan1, 4, 4, driver=db.driver2, driver_score=1)
    rating_rules.run_driver(db.driver2)
    assert flags(db.driver2, "TerminationReview", "Driver") == []
    rated_trip(db, db.sedan1, 4, 4, driver=db.driver2, driver_score=2)
    rating_rules.run_driver(db.driver2)
    assert len(flags(db.driver2, "TerminationReview", "Driver")) == 1


def test_rule_changes_are_audited(db: Seeded) -> None:
    if not mongo.is_up():
        pytest.skip("MongoDB not running")
    for _ in range(5):
        rated_trip(db, db.sedan1, car=1, value=4)
    rating_rules.run_vehicle(db.sedan1)
    doc = mongo.get_db().audit_log.find_one({"action": "vehicle_to_maintenance"})
    assert doc["before"]["Status"] == "Available" and doc["after"]["Status"] == "Maintenance"
