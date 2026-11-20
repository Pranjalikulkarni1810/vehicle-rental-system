"""Rating rules (Section 8.6): act on what customers say.

Run after every new rating (for that vehicle and driver) and nightly for all.
Window = the last RATING_WINDOW ratings; no rule fires with fewer than
RATING_MIN_SAMPLES. Each rule only looks at ratings given AFTER the company
last acted on the same problem (a "fresh start"), so one service or one price
cut is not immediately followed by another based on the same old ratings.
Every automatic change is written to the audit log with before/after values.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.db import mysql
from app.services import audit, policy
from app.util import now_utc

CONDITION_DOWN = {"Excellent": "Good", "Good": "Fair", "Fair": "Poor", "Poor": "Poor"}


# ------------------------------------------------------------------ helpers
def vehicle_ratings(vehicle_id: int, since: datetime | None, limit: int) -> list[dict[str, Any]]:
    return mysql.fetch_all(
        "SELECT r.Car_Score, r.Value_Score, r.Created_At FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID "
        "JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE b.Vehicle_ID = :v AND (:s IS NULL OR r.Created_At > :s) "
        "ORDER BY r.Created_At DESC, r.Rating_ID DESC LIMIT :n", {"v": vehicle_id, "s": since, "n": limit})


def driver_ratings(driver_id: int, since: datetime | None, limit: int) -> list[float]:
    rows = mysql.fetch_all(
        "SELECT r.Driver_Score FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID WHERE t.Driver_ID = :d "
        "AND r.Driver_Score IS NOT NULL AND (:s IS NULL OR r.Created_At > :s) "
        "ORDER BY r.Created_At DESC, r.Rating_ID DESC LIMIT :n", {"d": driver_id, "s": since, "n": limit})
    return [float(r["Driver_Score"]) for r in rows]


def open_flag(entity_type: str, entity_id: int, flag_type: str) -> dict[str, Any] | None:
    return mysql.fetch_one("SELECT * FROM Entity_Flag WHERE Entity_Type = :t AND Entity_ID = :i AND Flag_Type = :f "
                           "AND Status = 'Open'", {"t": entity_type, "i": entity_id, "f": flag_type})


def last_closed_at(entity_type: str, entity_id: int, flag_type: str) -> datetime | None:
    """When the company last closed this kind of flag (start of the "fresh" window)."""
    return mysql.scalar("SELECT MAX(Resolved_At) FROM Entity_Flag WHERE Entity_Type = :t AND Entity_ID = :i "
                        "AND Flag_Type = :f AND Status <> 'Open'", {"t": entity_type, "i": entity_id, "f": flag_type})


def create_flag(entity_type: str, entity_id: int, flag_type: str, reason: str, avg: float | None, n: int | None,
                status: str = "Open") -> int:
    """Insert a flag. The UNIQUE Open_Key column guarantees one Open flag per entity and type."""
    if status == "Open" and open_flag(entity_type, entity_id, flag_type):
        return 0
    fid = mysql.execute(
        "INSERT INTO Entity_Flag (Entity_Type, Entity_ID, Flag_Type, Reason, Avg_Score, Sample_Size, Status, "
        "Created_At, Resolved_At) VALUES (:t, :i, :f, :r, :a, :n, :s, UTC_TIMESTAMP(), "
        "IF(:s = 'Open', NULL, UTC_TIMESTAMP()))",
        {"t": entity_type, "i": entity_id, "f": flag_type, "r": reason[:255],
         "a": None if avg is None else round(avg, 2), "n": n, "s": status})
    audit.log("flag_created", entity_type, entity_id, after={"flag_id": fid, "flag_type": flag_type,
                                                              "reason": reason, "status": status})
    return fid


def close_flag(flag_id: int, status: str = "Resolved", actor_type: str = "system", actor_id: int | None = None) -> None:
    before = mysql.fetch_one("SELECT Status FROM Entity_Flag WHERE Flag_ID = :f", {"f": flag_id})
    mysql.execute("UPDATE Entity_Flag SET Status = :s, Resolved_At = UTC_TIMESTAMP() WHERE Flag_ID = :f",
                  {"s": status, "f": flag_id})
    audit.log("flag_closed", "Entity_Flag", flag_id, before=before, after={"Status": status},
              actor_type=actor_type, actor_id=actor_id)


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs)


# ------------------------------------------------------------------ vehicle rules
def run_vehicle(vehicle_id: int) -> list[str]:
    actions: list[str] = []
    v = mysql.fetch_one("SELECT * FROM Vehicle WHERE Vehicle_ID = :v", {"v": vehicle_id})
    if v is None or v["Status"] == "Retired":
        return actions
    window, min_n = policy.integer("RATING_WINDOW"), policy.integer("RATING_MIN_SAMPLES")

    # 1) low car score -> NeedsService, take out of service, condition one step down
    rows = vehicle_ratings(vehicle_id, last_closed_at("Vehicle", vehicle_id, "NeedsService"), window)
    if len(rows) >= min_n and not open_flag("Vehicle", vehicle_id, "NeedsService"):
        avg = _avg([float(r["Car_Score"]) for r in rows])
        if avg < policy.num("VEHICLE_SERVICE_THRESHOLD"):
            new_status = "Maintenance" if v["Status"] == "Available" else v["Status"]
            new_cond = CONDITION_DOWN[v["Vehicle_Condition"]]
            mysql.execute("UPDATE Vehicle SET Status = :s, Vehicle_Condition = :c WHERE Vehicle_ID = :v",
                          {"s": new_status, "c": new_cond, "v": vehicle_id})
            create_flag("Vehicle", vehicle_id, "NeedsService",
                        f"Average car score {avg:.2f} over the last {len(rows)} ratings is below "
                        f"{policy.num('VEHICLE_SERVICE_THRESHOLD')}", avg, len(rows))
            audit.log("vehicle_to_maintenance", "Vehicle", vehicle_id,
                      before={"Status": v["Status"], "Vehicle_Condition": v["Vehicle_Condition"]},
                      after={"Status": new_status, "Vehicle_Condition": new_cond})
            actions.append(f"vehicle {vehicle_id}: NeedsService (avg car {avg:.2f})")

    # 2) still bad soon after a service -> RetireReview (the admin decides)
    last_service: Any = v["Last_Service_Date"]
    if last_service and last_service >= (now_utc() - timedelta(days=90)).date():
        since = datetime.combine(last_service, datetime.min.time())
        after = vehicle_ratings(vehicle_id, since, window)
        if len(after) >= min_n and not open_flag("Vehicle", vehicle_id, "RetireReview"):
            avg = _avg([float(r["Car_Score"]) for r in after])
            if avg < policy.num("VEHICLE_RETIRE_THRESHOLD"):
                create_flag("Vehicle", vehicle_id, "RetireReview",
                            f"Average car score {avg:.2f} in {len(after)} ratings since the service on "
                            f"{last_service} is below {policy.num('VEHICLE_RETIRE_THRESHOLD')}", avg, len(after))
                actions.append(f"vehicle {vehicle_id}: RetireReview (avg car {avg:.2f})")

    actions += _value_rule(v)
    return actions


def _value_rule(v: dict[str, Any]) -> list[str]:
    """Low value-for-money -> cut the vehicle's price multiplier; recovery -> raise it again."""
    vid = int(v["Vehicle_ID"])
    window, min_n = policy.integer("RATING_WINDOW"), policy.integer("RATING_MIN_SAMPLES")
    last_change = mysql.scalar("SELECT MAX(Created_At) FROM Entity_Flag WHERE Entity_Type = 'Vehicle' "
                               "AND Entity_ID = :v AND Flag_Type = 'PriceReduction'", {"v": vid})
    rows = vehicle_ratings(vid, last_change, window)  # only ratings given since the last price change
    if len(rows) < min_n:
        return []
    avg = _avg([float(r["Value_Score"]) for r in rows])
    mult = float(v["Rating_Price_Multiplier"])
    step, floor = policy.num("PRICE_CUT_STEP"), policy.num("MIN_VEHICLE_PRICE_MULTIPLIER")
    if avg < policy.num("VALUE_PRICE_CUT_THRESHOLD") and mult > floor + 1e-9:
        new = round(max(floor, mult - step), 3)
        reason = f"Value score {avg:.2f} over {len(rows)} ratings: price multiplier {mult:.3f} -> {new:.3f}"
    elif avg >= 3.8 and mult < 1.0 - 1e-9:
        new = round(min(1.0, mult + step), 3)
        reason = f"Value score recovered to {avg:.2f}: price multiplier {mult:.3f} -> {new:.3f}"
    else:
        return []
    mysql.execute("UPDATE Vehicle SET Rating_Price_Multiplier = :m WHERE Vehicle_ID = :v", {"m": new, "v": vid})
    old = open_flag("Vehicle", vid, "PriceReduction")
    if old:
        close_flag(int(old["Flag_ID"]))
    # an Open flag tells the admin about a cut; a restore is recorded as already resolved
    create_flag("Vehicle", vid, "PriceReduction", reason, avg, len(rows), status="Open" if new < mult else "Resolved")
    audit.log("price_multiplier_changed", "Vehicle", vid, before={"Rating_Price_Multiplier": mult},
              after={"Rating_Price_Multiplier": new})
    return [f"vehicle {vid}: {reason}"]


# ------------------------------------------------------------------ driver rules
def run_driver(driver_id: int) -> list[str]:
    actions: list[str] = []
    d = mysql.fetch_one("SELECT * FROM Driver WHERE Driver_ID = :d", {"d": driver_id})
    if d is None or d["Status"] == "Terminated":
        return actions
    window, min_n = policy.integer("RATING_WINDOW"), policy.integer("RATING_MIN_SAMPLES")
    reduced = open_flag("Driver", driver_id, "ReducedTrips")
    weight = float(d["Priority_Weight"])

    if reduced is None:
        scores = driver_ratings(driver_id, last_closed_at("Driver", driver_id, "ReducedTrips"), window)
        if len(scores) >= min_n and _avg(scores) < policy.num("DRIVER_REDUCE_THRESHOLD"):
            avg = _avg(scores)
            mysql.execute("UPDATE Driver SET Priority_Weight = 0.50 WHERE Driver_ID = :d", {"d": driver_id})
            create_flag("Driver", driver_id, "ReducedTrips",
                        f"Average driver score {avg:.2f} over {len(scores)} ratings; assignment priority halved",
                        avg, len(scores))
            audit.log("driver_priority_changed", "Driver", driver_id, before={"Priority_Weight": weight},
                      after={"Priority_Weight": 0.5})
            actions.append(f"driver {driver_id}: ReducedTrips (avg {avg:.2f})")
    else:
        scores = driver_ratings(driver_id, reduced["Created_At"], window)  # ratings since the reduction
        if len(scores) >= min_n and _avg(scores) >= 3.5:
            mysql.execute("UPDATE Driver SET Priority_Weight = 1.00 WHERE Driver_ID = :d", {"d": driver_id})
            close_flag(int(reduced["Flag_ID"]))
            audit.log("driver_priority_changed", "Driver", driver_id, before={"Priority_Weight": weight},
                      after={"Priority_Weight": 1.0})
            actions.append(f"driver {driver_id}: priority restored (avg {_avg(scores):.2f})")

    last10 = driver_ratings(driver_id, None, 10)
    if len(last10) >= 10 and _avg(last10) < policy.num("DRIVER_TERMINATION_THRESHOLD") \
            and not open_flag("Driver", driver_id, "TerminationReview"):
        avg = _avg(last10)
        create_flag("Driver", driver_id, "TerminationReview",
                    f"Average driver score {avg:.2f} over the last 10 ratings is below "
                    f"{policy.num('DRIVER_TERMINATION_THRESHOLD')}", avg, 10)
        actions.append(f"driver {driver_id}: TerminationReview (avg {avg:.2f})")
    return actions


def run_for_trip(trip_id: int) -> list[str]:
    row = mysql.fetch_one("SELECT b.Vehicle_ID, t.Driver_ID FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
                          "WHERE t.Trip_ID = :t", {"t": trip_id})
    if row is None:
        return []
    actions = run_vehicle(int(row["Vehicle_ID"]))
    if row["Driver_ID"]:
        actions += run_driver(int(row["Driver_ID"]))
    return actions


def run_all() -> list[str]:
    actions: list[str] = []
    for r in mysql.fetch_all("SELECT Vehicle_ID FROM Vehicle WHERE Status <> 'Retired' ORDER BY Vehicle_ID"):
        actions += run_vehicle(int(r["Vehicle_ID"]))
    for r in mysql.fetch_all("SELECT Driver_ID FROM Driver WHERE Status <> 'Terminated' ORDER BY Driver_ID"):
        actions += run_driver(int(r["Driver_ID"]))
    return actions
