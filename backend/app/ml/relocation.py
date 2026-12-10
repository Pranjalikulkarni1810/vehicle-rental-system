"""Model 2: relocation optimizer - move cars and drivers so supply meets demand.

For each resource class k (TwoWheeler, FourWheeler, Driver) and each day d in
the look-ahead window we solve a small integer program:

    minimise   sum_ij cost[i,j] * x[i,j]  +  PENALTY * sum_j u[j]
    subject to S[j] + inflow(j) - outflow(j) + u[j] >= Dm[j]        (meet demand, or pay the penalty)
               outflow(i) <= max(0, S[i] - Dm[i])                   (never strip a branch below its own demand)
               inflow(j) - outflow(j) <= max(0, Cap[j] - T[j])      (never fill a branch above capacity)
               x[i,i] = 0,  x, u >= 0 and integer

x[i,j] = number moved from branch i to j, u[j] = unmet bookings at j.
The empty trips are paid by the company, so cost = road km x running cost
(+ the hourly cost of the person who drives it). Solved with
scipy.optimize.milp (HiGHS); if that fails we fall back to a greedy matching.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from app.db import mongo, mysql
from app.ml import forecast, registry
from app.services import audit, geo, policy
from app.util import IST

CLASSES = ("TwoWheeler", "FourWheeler", "Driver")


@dataclass
class Problem:
    branches: list[int]
    supply: np.ndarray        # S: free units at 06:00
    demand: np.ndarray        # Dm: ceil(forecast x safety)
    total: np.ndarray         # T: all units located at the branch (for capacity)
    capacity: np.ndarray
    cost: np.ndarray          # n x n rupees per unit moved


@dataclass
class Solution:
    moves: np.ndarray         # n x n integers
    unmet: np.ndarray
    method: str
    status: str
    total_cost: float = 0.0
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ the optimisation itself
def solve(p: Problem, penalty: float) -> Solution:
    n = len(p.branches)
    nx = n * n
    c = np.concatenate([p.cost.flatten(), np.full(n, penalty)])
    rows, lo, hi = [], [], []
    for j in range(n):
        # inflow(j) - outflow(j) + u[j] >= Dm[j] - S[j]
        a = np.zeros(nx + n)
        for i in range(n):
            a[i * n + j] += 1  # into j
            a[j * n + i] -= 1  # out of j
        a[nx + j] = 1
        rows.append(a)
        lo.append(p.demand[j] - p.supply[j])
        hi.append(np.inf)
        # outflow(i) <= max(0, S[i] - Dm[i])
        b = np.zeros(nx + n)
        b[j * n:(j + 1) * n] = 1
        rows.append(b)
        lo.append(-np.inf)
        hi.append(max(0.0, p.supply[j] - p.demand[j]))
        # inflow(j) - outflow(j) <= max(0, Cap[j] - T[j])
        cap = np.zeros(nx + n)
        for i in range(n):
            cap[i * n + j] += 1
            cap[j * n + i] -= 1
        rows.append(cap)
        lo.append(-np.inf)
        hi.append(max(0.0, p.capacity[j] - p.total[j]))
    ub = np.full(nx + n, np.inf)
    for i in range(n):
        ub[i * n + i] = 0  # x[i,i] = 0
    try:
        res = milp(c, constraints=LinearConstraint(np.array(rows), lo, hi), integrality=np.ones(nx + n),
                   bounds=Bounds(np.zeros(nx + n), ub), options={"time_limit": 20})
    except Exception as exc:  # solver crashed -> greedy
        sol = greedy(p)
        sol.notes.append(f"MILP error: {exc}")
        return sol
    if not res.success or res.x is None:
        sol = greedy(p)
        sol.notes.append(f"MILP status: {res.message}")
        return sol
    x = np.rint(res.x[:nx]).astype(int).reshape(n, n)
    u = np.rint(res.x[nx:]).astype(int)
    return Solution(x, u, "milp", "optimal", float((p.cost * x).sum()))


def greedy(p: Problem) -> Solution:
    """Fallback: largest deficit first, filled from the nearest branch with spare units."""
    n = len(p.branches)
    x = np.zeros((n, n), dtype=int)
    spare = np.maximum(0, p.supply - p.demand).astype(int)
    room = np.maximum(0, p.capacity - p.total).astype(int)
    deficit = np.maximum(0, p.demand - p.supply).astype(int)
    for j in np.argsort(-deficit):
        for i in np.argsort(p.cost[:, j]):
            if i == j:
                continue
            k = int(min(deficit[j], spare[i], room[j]))
            if k > 0:
                x[i, j] += k
                deficit[j] -= k
                spare[i] -= k
                room[j] -= k
    return Solution(x, deficit, "greedy", "fallback", float((p.cost * x).sum()))


def unmet_of(p: Problem, x: np.ndarray | None = None) -> int:
    x = np.zeros_like(p.cost, dtype=int) if x is None else x
    after = p.supply + x.sum(axis=0) - x.sum(axis=1)
    return int(np.maximum(0, p.demand - after).sum())


# ------------------------------------------------------------------ building the problem from the database
def six_am_utc(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time()).replace(tzinfo=IST).astimezone(timezone.utc).replace(
        tzinfo=None) + timedelta(hours=6)


def day_window_utc(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, datetime.min.time()).replace(tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
    return start, start + timedelta(days=1)


def vehicle_units(cls: str, day: date) -> list[dict[str, Any]]:
    t6 = six_am_utc(day)
    s, e = day_window_utc(day)
    return mysql.fetch_all(
        "SELECT v.Vehicle_ID AS id, fn_vehicle_branch_at(v.Vehicle_ID, :t) AS branch, v.Branch_ID AS now_branch, "
        "  v.Status, v.KMs_To_Service, "
        "  NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = v.Vehicle_ID AND b.Status IN ('Reserved','Active') "
        "              AND b.Start_Date < :e AND b.End_Date > :s) AS free_day, "
        # a car may be LENT to another branch only if its next booking is far enough away
        # (RELOCATION_MIN_FREE_DAYS); sp_execute_relocation then plans its return automatically
        "  NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = v.Vehicle_ID AND b.Status IN ('Reserved','Active') "
        "              AND b.End_Date > :t AND b.Start_Date < :free_until) AS no_future, "
        "  EXISTS (SELECT 1 FROM Relocation_Plan rp WHERE rp.Vehicle_ID = v.Vehicle_ID "
        "          AND rp.Status IN ('Proposed','Approved')) AS planned "
        "FROM v_vehicle_status v WHERE v.Status <> 'Retired' AND v.Vehicle_Class = :k",
        {"t": t6, "s": s, "e": e, "k": cls,
         "free_until": e + timedelta(days=policy.integer("RELOCATION_MIN_FREE_DAYS"))})


def driver_units(day: date) -> list[dict[str, Any]]:
    t6 = six_am_utc(day)
    s, e = day_window_utc(day)
    return mysql.fetch_all(
        "SELECT d.Driver_ID AS id, fn_driver_branch_at(d.Driver_ID, :t) AS branch, d.Branch_ID AS now_branch, "
        "  d.Status, d.Availability, "
        "  COALESCE(l.Hours_Booked, 0) AS hours, COALESCE(l.Trips_This_Month, 0) AS trips, "
        "  NOT EXISTS (SELECT 1 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE t.Driver_ID = d.Driver_ID "
        "              AND t.Status IN ('Scheduled','InProgress') AND b.Start_Date < :e AND b.End_Date > :s) AS free_day, "
        "  NOT EXISTS (SELECT 1 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE t.Driver_ID = d.Driver_ID "
        "              AND t.Status IN ('Scheduled','InProgress') AND b.End_Date > :t) AS no_future, "
        "  EXISTS (SELECT 1 FROM Relocation_Plan rp WHERE rp.Driver_ID = d.Driver_ID "
        "          AND rp.Status IN ('Proposed','Approved')) AS planned "
        "FROM Driver d LEFT JOIN v_driver_month_load l ON l.Driver_ID = d.Driver_ID AND l.Month = DATE_FORMAT(:t, '%Y-%m') "
        "WHERE d.Status = 'Active'", {"t": t6, "s": s, "e": e})


def forecasts_for(day: date) -> dict[tuple[int, str], float]:
    rows = mysql.fetch_all("SELECT Branch_ID, Vehicle_Class, Predicted_Bookings FROM Demand_Forecast "
                           "WHERE Forecast_Date = :d", {"d": day})
    return {(int(r["Branch_ID"]), r["Vehicle_Class"]): float(r["Predicted_Bookings"]) for r in rows}


def driver_request_rates() -> dict[int, float]:
    rows = mysql.fetch_all(
        "SELECT b.Pickup_Branch_ID AS br, AVG(b.Driver_Requested) AS rate FROM Booking b JOIN Vehicle v "
        "ON v.Vehicle_ID = b.Vehicle_ID JOIN Vehicle_Type vt ON vt.Type = v.Type "
        "WHERE vt.Vehicle_Class = 'FourWheeler' GROUP BY b.Pickup_Branch_ID")
    return {int(r["br"]): float(r["rate"] or 0) for r in rows}


def hourly_cost() -> float:
    avg = mysql.scalar("SELECT AVG(Monthly_Salary) FROM Driver WHERE Status = 'Active'")
    return float(avg or 22000) / (26 * 8)


def cost_matrix(branches: list[int], cls: str) -> np.ndarray:
    speed = policy.num("AVG_SPEED_KMPH")
    hourly = hourly_cost()
    if cls == "Driver":
        per_km = policy.num("DRIVER_TRAVEL_COST_PER_KM")
    else:
        per_km = float(mysql.scalar("SELECT AVG(Operating_Cost_Per_KM) FROM Vehicle_Type WHERE Vehicle_Class = :c",
                                    {"c": cls}))
    n = len(branches)
    m = np.zeros((n, n))
    for a, i in enumerate(branches):
        for b, j in enumerate(branches):
            if i != j:
                km = geo.road_km(i, j)
                m[a, b] = round(km * per_km + (km / speed) * hourly, 2)  # someone drives it there
    return m


def build_problem(cls: str, day: date, shift: dict[int, int], fc: dict[tuple[int, str], float],
                  rates: dict[int, float]) -> tuple[Problem, list[dict[str, Any]]]:
    brs = mysql.fetch_all("SELECT * FROM Branch ORDER BY Branch_ID")
    branches = [int(b["Branch_ID"]) for b in brs]
    cap_col = {"TwoWheeler": "Capacity_TwoWheeler", "FourWheeler": "Capacity_FourWheeler", "Driver": "Capacity_Driver"}
    units = driver_units(day) if cls == "Driver" else vehicle_units(cls, day)
    safety = policy.num("DEMAND_SAFETY_FACTOR")
    supply, total, demand = [], [], []
    for b in branches:
        here = [u for u in units if u["branch"] == b]
        if cls == "Driver":
            free = [u for u in here if u["Availability"] != "OffDuty" and u["free_day"]
                    and int(u["trips"]) < policy.integer("MAX_TRIPS_PER_MONTH_DRIVER")]
            need = math.ceil(fc.get((b, "FourWheeler"), 0) * rates.get(b, 0.25) * 1.2)
        else:
            free = [u for u in here if u["Status"] == "Available" and u["free_day"]]
            need = math.ceil(fc.get((b, cls), 0) * safety)
        supply.append(len(free) + shift.get(b, 0))
        total.append(len(here) + shift.get(b, 0))
        demand.append(need)
    p = Problem(branches, np.array(supply, float), np.array(demand, float), np.array(total, float),
                np.array([float(br[cap_col[cls]]) for br in brs]), cost_matrix(branches, cls))
    return p, units


# ------------------------------------------------------------------ concrete plans
def pick_units(units: list[dict[str, Any]], src: int, count: int, km: float, cls: str, taken: set[int]) -> list[int]:
    """Choose which cars/drivers to move: physically at the source now (so the plan can be
    executed straight away), free all day, no later bookings, not already planned."""
    pool = [u for u in units if u["branch"] == src and int(u["now_branch"]) == src and u["free_day"]
            and u["no_future"] and not u["planned"] and int(u["id"]) not in taken]
    if cls == "Driver":
        pool = [u for u in pool if u["Availability"] == "Available"]
        pool.sort(key=lambda u: (float(u["hours"]), int(u["id"])))  # fewest booked hours first
    else:
        pool = [u for u in pool if u["Status"] == "Available" and int(u["KMs_To_Service"]) > km + 200]
        pool.sort(key=lambda u: (-int(u["KMs_To_Service"]), int(u["id"])))  # most km left before service first
    return [int(u["id"]) for u in pool[:count]]


def reason_text(cls: str, day: date, p: Problem, i: int, j: int, names: dict[int, str]) -> str:
    label = {"TwoWheeler": "two-wheeler bookings", "FourWheeler": "four-wheeler bookings",
             "Driver": "driver requests"}[cls]
    spare = int(max(0, p.supply[i] - p.demand[i]))
    return (f"{names[p.branches[j]]} expects {int(p.demand[j])} {label} on {day.strftime('%d %b')} "
            f"but has {int(p.supply[j])} free; {names[p.branches[i]]} has {spare} spare")[:255]


def generate_plans(days: int | None = None, write: bool = True, actor_id: int | None = None) -> dict[str, Any]:
    """Solve day by day for the look-ahead window and write Proposed plans."""
    lookahead = days or policy.integer("RELOCATION_LOOKAHEAD_DAYS")
    today = datetime.now(timezone.utc).astimezone(IST).date()
    target_days = [today + timedelta(days=k) for k in range(1, lookahead + 1)]
    penalty = policy.num("RELOCATION_UNMET_PENALTY")
    names = {int(r["Branch_ID"]): r["Branch_Name"] for r in mysql.fetch_all("SELECT Branch_ID, Branch_Name FROM Branch")}
    if not forecasts_for(target_days[-1]):
        forecast.forecast_next()  # make sure demand numbers exist
    rates = driver_request_rates()
    if write:  # older proposals for these days are replaced by this run
        mysql.execute("UPDATE Relocation_Plan SET Status = 'Expired' WHERE Status = 'Proposed' AND Planned_Date >= :d",
                      {"d": target_days[0]})
    plans: list[dict[str, Any]] = []
    summary: dict[str, Any] = {"days": [], "unmet_before": 0, "unmet_after": 0, "total_cost": 0.0, "methods": set()}
    chart: list[dict[str, Any]] = []
    for cls in CLASSES:
        shift: dict[int, int] = {}  # virtual moves of earlier days, applied before solving the next day
        taken: set[int] = set()
        for day in target_days:
            fc = forecasts_for(day)
            p, units = build_problem(cls, day, shift, fc, rates)
            sol = solve(p, penalty)
            before = unmet_of(p)
            actual = np.zeros_like(sol.moves)  # moves that found a concrete car/driver (may be fewer)
            day_cost = 0.0
            for a, i in enumerate(p.branches):
                for b, j in enumerate(p.branches):
                    k = int(sol.moves[a, b])
                    if k <= 0:
                        continue
                    km = geo.road_km(i, j)
                    ids = pick_units(units, i, k, km, cls, taken)
                    for uid in ids:
                        taken.add(uid)
                        day_cost += float(p.cost[a, b])
                        plans.append({"Resource_Type": "Driver" if cls == "Driver" else "Vehicle",
                                      "Vehicle_ID": None if cls == "Driver" else uid,
                                      "Driver_ID": uid if cls == "Driver" else None, "From_Branch_ID": i,
                                      "To_Branch_ID": j, "Planned_Date": day, "Distance_KM": km,
                                      "Cost": float(p.cost[a, b]), "Reason": reason_text(cls, day, p, a, b, names),
                                      "class": cls})
                    shift[i] = shift.get(i, 0) - len(ids)
                    shift[j] = shift.get(j, 0) + len(ids)
                    actual[a, b] = len(ids)
            after = unmet_of(p, actual)
            moved = p.supply + actual.sum(axis=0) - actual.sum(axis=1)
            for a, b_id in enumerate(p.branches):
                chart.append({"class": cls, "date": day.isoformat(), "branch_id": b_id, "branch_name": names[b_id],
                              "supply_before": int(p.supply[a]), "supply_after": int(moved[a]),
                              "demand": int(p.demand[a]), "capacity": int(p.capacity[a])})
            summary["days"].append({"class": cls, "date": day.isoformat(), "unmet_before": before,
                                    "unmet_after": after, "cost": round(day_cost, 2), "method": sol.method,
                                    "moves": int(actual.sum()), "optimal_moves": int(sol.moves.sum()),
                                    "notes": sol.notes})
            summary["unmet_before"] += before
            summary["unmet_after"] += after
            summary["total_cost"] += day_cost
            summary["methods"].add(sol.method)
    summary["methods"] = sorted(summary["methods"])
    summary["total_cost"] = round(summary["total_cost"], 2)
    summary["estimated_value"] = round((summary["unmet_before"] - summary["unmet_after"]) * penalty
                                       - summary["total_cost"], 2)
    summary["plans"] = len(plans)
    summary["unmet_penalty"] = penalty
    summary["chart"] = chart
    if write:
        run_id = registry.record_run("relocation", datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"),
                                     {k: v for k, v in summary.items() if k != "chart"}, None, len(plans))
        for pl in plans:
            pl["Model_Run_ID"] = run_id
            pl["id"] = mysql.execute(
                "INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, Driver_ID, From_Branch_ID, To_Branch_ID, "
                "Planned_Date, Distance_KM, Cost, Reason, Model_Run_ID, Status) VALUES (:Resource_Type, :Vehicle_ID, "
                ":Driver_ID, :From_Branch_ID, :To_Branch_ID, :Planned_Date, :Distance_KM, :Cost, :Reason, "
                ":Model_Run_ID, 'Proposed')", pl)
        summary["run_id"] = run_id
        mongo.safe_insert("ml_run_logs", {"model": "relocation", "started_at": datetime.now(timezone.utc),
                                          "finished_at": datetime.now(timezone.utc), "params": {"days": lookahead},
                                          "metrics": summary, "notes": f"{len(plans)} plans proposed"})
        audit.log("relocation_generated", "Relocation_Plan", run_id, actor_type="admin" if actor_id else "system",
                  actor_id=actor_id, after={"plans": len(plans), "total_cost": summary["total_cost"]})
    summary["proposals"] = plans
    return summary


def latest_summary() -> dict[str, Any] | None:
    db = mongo.get_db()
    if db is None:
        return None
    doc = db.ml_run_logs.find_one({"model": "relocation"}, sort=[("started_at", -1)])
    return doc["metrics"] if doc else None


def expire_stale() -> int:
    """Plans whose date has passed and were never executed become Expired."""
    today = datetime.now(timezone.utc).astimezone(IST).date()
    return mysql.execute("UPDATE Relocation_Plan SET Status = 'Expired' WHERE Status IN ('Proposed','Approved') "
                         "AND Planned_Date < :d", {"d": today})
