"""Every query in db/queries_for_viva.sql must at least run without a SQL error."""
from __future__ import annotations

from app.db import mysql
from app.db.init import SQL_DIR, split_sql
from tests.helpers import Seeded


def test_all_viva_queries_run(db: Seeded) -> None:
    statements = split_sql((SQL_DIR / "queries_for_viva.sql").read_text(encoding="utf-8"))
    assert len(statements) == 20
    for stmt in statements:
        mysql.fetch_all(stmt)


def test_overlap_check_uses_index(db: Seeded) -> None:
    plan = mysql.fetch_all(
        "EXPLAIN SELECT 1 FROM Booking b WHERE b.Vehicle_ID = 1 AND b.Status IN ('Reserved','Active') "
        "AND b.Start_Date < '2026-12-05' AND b.End_Date > '2026-12-04'")
    possible = plan[0]["possible_keys"] or ""
    assert "ix_booking_vehicle_window" in possible or "uq_booking_vehicle_start" in possible
