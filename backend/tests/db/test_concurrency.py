"""20 people try to book the same car for the same window at the same moment.

Exactly one must win. The row lock (SELECT ... FOR UPDATE on the Vehicle row
inside sp_create_booking) makes the others wait; when they continue they see
the winner's booking and are refused.
"""
from __future__ import annotations

import threading
from datetime import timedelta

from app.db import mysql
from app.db.mysql import DbRuleError, call_proc
from tests.helpers import Seeded, db_now

THREADS = 20


def test_twenty_threads_one_winner(db: Seeded) -> None:
    now = db_now()
    start, end = now + timedelta(days=2), now + timedelta(days=3)
    barrier = threading.Barrier(THREADS)
    results: list[str] = []
    lock = threading.Lock()

    def attempt() -> None:
        barrier.wait()  # release all threads together
        try:
            call_proc("sp_create_booking", [db.customer, db.sedan1, db.branch_a, db.branch_a, start, end,
                                            120, False, None, 2600, None], out_params=1)
            outcome = "OK"
        except DbRuleError as exc:
            outcome = exc.code
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=attempt) for _ in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)

    assert len(results) == THREADS
    assert results.count("OK") == 1, results
    assert set(results) - {"OK"} <= {"VEHICLE_NOT_AVAILABLE", "VEHICLE_OVERLAP"}, results

    # Final proof: no two live bookings of any vehicle overlap.
    overlaps = mysql.scalar(
        "SELECT COUNT(*) FROM Booking a JOIN Booking b ON a.Vehicle_ID = b.Vehicle_ID AND a.Booking_ID < b.Booking_ID "
        "WHERE a.Status IN ('Reserved','Active') AND b.Status IN ('Reserved','Active') "
        "AND a.Start_Date < b.End_Date AND a.End_Date > b.Start_Date")
    assert overlaps == 0
    assert mysql.scalar("SELECT COUNT(*) FROM Booking WHERE Vehicle_ID = :v", {"v": db.sedan1}) == 1
