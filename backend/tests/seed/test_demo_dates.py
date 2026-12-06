"""The demo scenario must not depend on the calendar date.

The team dataset has future reservations for almost every car (up to Jan 2027), so a demo
that only looked for "idle" cars broke once the real date moved into that window. These tests
move the clock (Python via time-machine, MySQL via SET timestamp on every connection), import
the dataset at that date, set up the demo and run the full 7-step rehearsal.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
import time_machine
from sqlalchemy import event

from app.db import mysql
from app.seed import import_dataset
from app.seed import scenario_demo as sd
from tests import helpers
from tests.conftest import TEST_DB


@pytest.fixture()
def db_follows_clock() -> Iterator[None]:
    """Make NOW()/UTC_TIMESTAMP() in MySQL follow Python's (travelled) clock."""
    engine = mysql.get_engine()

    def set_timestamp(dbapi_conn: Any, _record: Any, _proxy: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("SET timestamp = %s", (time.time(),))
        cur.close()

    event.listen(engine, "checkout", set_timestamp)
    try:
        yield
    finally:
        event.remove(engine, "checkout", set_timestamp)
        mysql.use_database(TEST_DB)  # new pool: no connection keeps the travelled timestamp
        helpers.truncate_all()


def freed_ids() -> list[int]:
    return [int(r["Booking_ID"]) for r in mysql.fetch_all(
        "SELECT Booking_ID FROM Booking WHERE Quote_Ref = :f ORDER BY Booking_ID", {"f": sd.FREED})]


@pytest.mark.parametrize("days_later", [30, 182], ids=["1-month-later", "6-months-later"])
def test_demo_sets_up_and_rehearses_at_a_later_date(days_later: int, db_follows_clock: None) -> None:
    later = datetime.now(timezone.utc) + timedelta(days=days_later)
    with time_machine.travel(later, tick=True):
        report = import_dataset.run()  # the whole dataset, as make seed loads it
        assert report["imported_rows"]["Booking"] > 0
        # no reservation may start before "now" (they are imported as no-shows)
        assert mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Status = 'Reserved' "
                            "AND Start_Date < UTC_TIMESTAMP()") == 0

        first = sd.run()
        assert len(first["stockout"]["short_free"]) == 2
        assert first["stockout"]["spare_free"] >= 3
        chosen = freed_ids()

        second = sd.run()  # same cars and the same freed reservations on every run
        for key in ("bad_sedan", "overpriced_hatchback"):
            assert second[key]["vehicle_id"] == first[key]["vehicle_id"]
        assert second["stockout"]["short_free"] == first["stockout"]["short_free"]
        assert freed_ids() == chosen

        sd.reset()  # puts back exactly the rows it cancelled
        assert freed_ids() == []
        if chosen:
            rows = mysql.fetch_all(
                "SELECT b.Status, b.Quote_Ref, t.Status AS Trip_Status FROM Booking b JOIN Trip t "
                f"ON t.Booking_ID = b.Booking_ID WHERE b.Booking_ID IN ({', '.join(map(str, chosen))})")
            assert {(r["Status"], r["Quote_Ref"], r["Trip_Status"]) for r in rows} == {("Reserved", None, "Scheduled")}

        from app.seed import demo_rehearsal

        demo_rehearsal.results.clear()
        assert demo_rehearsal.main() == 0, [r for r in demo_rehearsal.results if not r[1]]
