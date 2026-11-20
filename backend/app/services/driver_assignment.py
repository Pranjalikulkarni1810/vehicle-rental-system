"""Choose a driver for a booking window (Section 8.4).

Eligible = active, not off duty, will be at the pickup branch at the start
(fn_driver_branch_at), no overlapping trip, under the monthly trip and hour
caps, and (our extra rule) any later trip of theirs starts where this one ends.

score = Priority_Weight x (0.55 x predicted_driver_score/5
                           + 0.30 x below_minimum
                           + 0.15 x (1 - trips_this_month / MAX_TRIPS))
Highest score wins; ties go to the lowest Driver_ID. The winner and the score
parts are written to the audit log.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from app.db import mysql
from app.ml import rating_models
from app.services import audit, policy


@dataclass
class DriverChoice:
    driver_id: int
    name: str
    monthly_salary: float
    score: float
    parts: dict[str, float]


def booking_driver_hours(start: datetime, end: datetime) -> float:
    """Same rule as the SQL function fn_booking_driver_hours."""
    minutes = (end - start).total_seconds() / 60
    days = max(1, math.ceil(minutes / 1440))
    return min(minutes / 60, days * policy.num("MAX_DRIVER_HOURS_PER_DAY"))


def eligible_drivers(pickup: int, drop: int, start: datetime, end: datetime) -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        "SELECT d.Driver_ID, d.Name, d.Priority_Weight, d.Monthly_Salary, "
        "       COALESCE(l.Trips_This_Month, 0) AS Trips_This_Month, COALESCE(l.Hours_Booked, 0) AS Hours_Booked "
        "  FROM Driver d "
        "  LEFT JOIN v_driver_month_load l ON l.Driver_ID = d.Driver_ID AND l.Month = DATE_FORMAT(:s, '%Y-%m') "
        " WHERE d.Status = 'Active' AND d.Availability <> 'OffDuty' "
        "   AND fn_driver_branch_at(d.Driver_ID, :s) = :p "
        "   AND NOT EXISTS (SELECT 1 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
        "                    WHERE t.Driver_ID = d.Driver_ID AND t.Status <> 'Cancelled' "
        "                      AND b.Start_Date < :e AND b.End_Date > :s) "
        "   AND COALESCE((SELECT b.Pickup_Branch_ID FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
        "                  WHERE t.Driver_ID = d.Driver_ID AND t.Status IN ('Scheduled','InProgress') "
        "                    AND b.Start_Date >= :e ORDER BY b.Start_Date LIMIT 1), :q) = :q "
        " ORDER BY d.Driver_ID",
        {"s": start, "e": end, "p": pickup, "q": drop})
    max_trips = policy.integer("MAX_TRIPS_PER_MONTH_DRIVER")
    max_hours = policy.num("MAX_DRIVER_HOURS_PER_MONTH")
    hours = booking_driver_hours(start, end)
    return [r for r in rows
            if int(r["Trips_This_Month"]) < max_trips and float(r["Hours_Booked"]) + hours <= max_hours]


def score_driver(row: dict[str, Any], predicted: float) -> tuple[float, dict[str, float]]:
    max_trips = policy.integer("MAX_TRIPS_PER_MONTH_DRIVER")
    trips = int(row["Trips_This_Month"])
    parts = {
        "priority_weight": float(row["Priority_Weight"]),
        "predicted_driver_score": predicted,
        "rating_part": 0.55 * predicted / 5,
        "below_minimum_part": 0.30 * (1.0 if trips < policy.integer("MIN_TRIPS_PER_MONTH_DRIVER") else 0.0),
        "load_part": 0.15 * (1 - trips / max_trips),
    }
    score = parts["priority_weight"] * (parts["rating_part"] + parts["below_minimum_part"] + parts["load_part"])
    return round(score, 6), {k: round(v, 4) for k, v in parts.items()}


def choose(pickup: int, drop: int, start: datetime, end: datetime, write_audit: bool = True) -> DriverChoice | None:
    rows = eligible_drivers(pickup, drop, start, end)
    if not rows:
        return None
    predicted = rating_models.predicted_driver_scores([int(r["Driver_ID"]) for r in rows])
    best: DriverChoice | None = None
    for r in rows:  # rows are ordered by Driver_ID, so ">" keeps the lowest id on a tie
        score, parts = score_driver(r, predicted.get(int(r["Driver_ID"]), rating_models.DEFAULT_SCORE))
        if best is None or score > best.score:
            best = DriverChoice(int(r["Driver_ID"]), r["Name"], float(r["Monthly_Salary"]), score, parts)
    if best is not None and write_audit:
        audit.log("driver_chosen", "Driver", best.driver_id, after={**asdict(best), "pickup": pickup,
                                                                   "start": start, "candidates": len(rows)})
    return best
