"""Fleet master data: vehicles, drivers, branches, maintenance and flags.

There is no DELETE for vehicles: history must be kept, so a vehicle is retired
instead (and the database trigger makes retirement permanent).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.exc import IntegrityError

from app.db import mysql
from app.db.mysql import DbRuleError, call_proc
from app.errors import ApiError, from_db_code
from app.ml import rating_models
from app.schemas.api import (
    BranchCreateIn,
    BranchPatchIn,
    DriverCreateIn,
    DriverPatchIn,
    FlagPatchIn,
    ServiceIn,
    VehicleCreateIn,
    VehiclePatchIn,
)
from app.security import CurrentUser, require_admin, require_staff_or_admin
from app.services import audit, policy, rating_rules
from app.util import page_args, ser

router = APIRouter(prefix="/api/admin", tags=["admin: fleet"])


# ------------------------------------------------------------------ vehicles
@router.get("/vehicles")
def list_vehicles(branch_id: int | None = None, type: str | None = None, status: str | None = None,
                  flagged: bool = False, q: str | None = None, page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=100), _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    limit, offset = page_args(page, page_size)
    where = (" WHERE (:b IS NULL OR v.Branch_ID = :b) AND (:t IS NULL OR v.Type = :t) AND (:s IS NULL OR v.Status = :s)"
             " AND (:q IS NULL OR v.Reg_No LIKE CONCAT('%', :q, '%'))"
             " AND (:f = 0 OR EXISTS (SELECT 1 FROM Entity_Flag f WHERE f.Entity_Type = 'Vehicle'"
             "      AND f.Entity_ID = v.Vehicle_ID AND f.Status = 'Open'))")
    params = {"b": branch_id, "t": type, "s": status, "f": int(flagged), "q": q}
    rows = mysql.fetch_all(
        "SELECT v.*, br.Branch_Name, "
        " (SELECT GROUP_CONCAT(f.Flag_Type) FROM Entity_Flag f WHERE f.Entity_Type = 'Vehicle' "
        "   AND f.Entity_ID = v.Vehicle_ID AND f.Status = 'Open') AS Open_Flags "
        "FROM v_vehicle_status v JOIN Branch br ON br.Branch_ID = v.Branch_ID" + where +
        " ORDER BY v.Vehicle_ID LIMIT :l OFFSET :o", {**params, "l": limit, "o": offset})
    total = mysql.scalar("SELECT COUNT(*) FROM v_vehicle_status v" + where, params)
    stats = rating_models.vehicle_stats([int(r["Vehicle_ID"]) for r in rows])
    items = []
    for r in rows:
        item = {k.lower(): v for k, v in r.items()}
        item["open_flags"] = r["Open_Flags"].split(",") if r["Open_Flags"] else []
        st = stats.get(int(r["Vehicle_ID"]), {})
        item["avg_car_score"] = round(st["car"], 2) if st.get("car") else None
        item["avg_value_score"] = round(st["value"], 2) if st.get("value") else None
        items.append(item)
    return ser({"items": items, "total": int(total), "page": page, "page_size": limit})


@router.post("/vehicles", status_code=201)
def create_vehicle(body: VehicleCreateIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    base = mysql.scalar("SELECT Base_Rate FROM Vehicle_Type WHERE Type = :t", {"t": body.type})
    if base is None:
        raise ApiError(422, "BAD_TYPE", "Unknown vehicle type.")
    try:
        vid = mysql.execute(
            "INSERT INTO Vehicle (Reg_No, Type, Fuel_Type, Year_Mfg, Mileage_KM, Next_Service_KM, "
            "Last_Service_Date, Per_KM_Price_Basic, Vehicle_Condition, Branch_ID) VALUES (:r, :t, :f, :y, :m, "
            ":ns, UTC_DATE(), :p, :c, :b)",
            {"r": body.reg_no.upper().replace(" ", ""), "t": body.type, "f": body.fuel_type,
             "y": body.year_mfg, "m": body.mileage_km, "ns": body.mileage_km + policy.integer("SERVICE_INTERVAL_KM"),
             "p": body.per_km_price_basic or float(base), "c": body.vehicle_condition, "b": body.branch_id})
    except IntegrityError as exc:
        raise ApiError(409, "VEHICLE_EXISTS", "A vehicle with this registration number (or bad branch) exists.") from exc
    audit.log("vehicle_created", "Vehicle", vid, actor_type="admin", actor_id=user.id, after=body.model_dump())
    return ser(mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": vid}))


@router.patch("/vehicles/{vehicle_id}")
def update_vehicle(vehicle_id: int, body: VehiclePatchIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    before = mysql.fetch_one("SELECT * FROM Vehicle WHERE Vehicle_ID = :v", {"v": vehicle_id})
    if before is None:
        raise from_db_code("VEHICLE_NOT_FOUND")
    changes = {"Status": body.status, "Vehicle_Condition": body.vehicle_condition,
               "Per_KM_Price_Basic": body.per_km_price_basic, "Branch_ID": body.branch_id}
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ApiError(422, "NOTHING_TO_UPDATE", "No fields to update.")
    if body.status == "Retired" and mysql.scalar(
            "SELECT COUNT(*) FROM Booking WHERE Vehicle_ID = :v AND Status IN ('Reserved','Active')", {"v": vehicle_id}):
        raise ApiError(409, "VEHICLE_HAS_BOOKINGS", "Cancel or finish this vehicle's live bookings before retiring it.")
    sets = ", ".join(f"{col} = :{col}" for col in changes)  # column names come from our own whitelist above
    try:
        mysql.execute(f"UPDATE Vehicle SET {sets} WHERE Vehicle_ID = :vid", {**changes, "vid": vehicle_id})
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    if body.status == "Retired":
        for flag in mysql.fetch_all("SELECT Flag_ID FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = :v "
                                    "AND Status = 'Open'", {"v": vehicle_id}):
            rating_rules.close_flag(int(flag["Flag_ID"]), "Resolved", "admin", user.id)
    audit.log("vehicle_updated", "Vehicle", vehicle_id, actor_type="admin", actor_id=user.id,
              before={k: before[k] for k in changes}, after=changes)
    return ser(mysql.fetch_one("SELECT * FROM v_vehicle_status WHERE Vehicle_ID = :v", {"v": vehicle_id}))


# ------------------------------------------------------------------ drivers
@router.get("/drivers")
def list_drivers(branch_id: int | None = None, status: str | None = None,
                 _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    rows = mysql.fetch_all(
        "SELECT d.*, br.Branch_Name, COALESCE(l.Trips_This_Month, 0) AS Trips_This_Month, "
        "COALESCE(l.Hours_Booked, 0) AS Hours_Booked, "
        "(SELECT GROUP_CONCAT(f.Flag_Type) FROM Entity_Flag f WHERE f.Entity_Type = 'Driver' "
        "  AND f.Entity_ID = d.Driver_ID AND f.Status = 'Open') AS Open_Flags "
        "FROM Driver d JOIN Branch br ON br.Branch_ID = d.Branch_ID "
        "LEFT JOIN v_driver_month_load l ON l.Driver_ID = d.Driver_ID AND l.Month = DATE_FORMAT(UTC_DATE(), '%Y-%m') "
        "WHERE (:b IS NULL OR d.Branch_ID = :b) AND (:s IS NULL OR d.Status = :s) ORDER BY d.Driver_ID",
        {"b": branch_id, "s": status})
    stats = rating_models.driver_stats([int(r["Driver_ID"]) for r in rows])
    predicted = rating_models.predicted_driver_scores([int(r["Driver_ID"]) for r in rows])
    items = []
    for r in rows:
        item = {k.lower(): v for k, v in r.items()}
        item["open_flags"] = r["Open_Flags"].split(",") if r["Open_Flags"] else []
        st = stats.get(int(r["Driver_ID"]), {})
        item["avg_driver_score"] = round(st["mean"], 2) if st.get("mean") else None
        item["rating_count"] = st.get("n", 0)
        item["predicted_driver_score"] = predicted.get(int(r["Driver_ID"]))
        items.append(item)
    return ser({"items": items, "total": len(items), "limits": {
        "min_trips": policy.integer("MIN_TRIPS_PER_MONTH_DRIVER"),
        "max_trips": policy.integer("MAX_TRIPS_PER_MONTH_DRIVER"),
        "max_hours": policy.num("MAX_DRIVER_HOURS_PER_MONTH")}})


@router.post("/drivers", status_code=201)
def create_driver(body: DriverCreateIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    count = mysql.scalar("SELECT COUNT(*) FROM Driver WHERE Branch_ID = :b AND Status <> 'Terminated'",
                         {"b": body.branch_id})
    cap = mysql.scalar("SELECT Capacity_Driver FROM Branch WHERE Branch_ID = :b", {"b": body.branch_id})
    if cap is None:
        raise from_db_code("BRANCH_NOT_FOUND")
    if int(count) >= int(cap):
        raise ApiError(409, "BRANCH_FULL", "This branch already has its maximum number of drivers.")
    try:
        did = mysql.execute("INSERT INTO Driver (Name, Phone, Licence_No, Monthly_Salary, Joined_On, Branch_ID) "
                            "VALUES (:n, :p, :l, :s, UTC_DATE(), :b)",
                            {"n": body.name, "p": body.phone, "l": body.licence_no.upper(), "s": body.monthly_salary,
                             "b": body.branch_id})
    except IntegrityError as exc:
        raise ApiError(409, "DRIVER_EXISTS", "A driver with this licence number already exists.") from exc
    audit.log("driver_created", "Driver", did, actor_type="admin", actor_id=user.id, after=body.model_dump())
    return ser(mysql.fetch_one("SELECT * FROM Driver WHERE Driver_ID = :d", {"d": did}))


@router.patch("/drivers/{driver_id}")
def update_driver(driver_id: int, body: DriverPatchIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    before = mysql.fetch_one("SELECT * FROM Driver WHERE Driver_ID = :d", {"d": driver_id})
    if before is None:
        raise ApiError(404, "DRIVER_NOT_FOUND", "Driver not found.")
    changes = {"Status": body.status, "Availability": body.availability, "Monthly_Salary": body.monthly_salary,
               "Priority_Weight": body.priority_weight}
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ApiError(422, "NOTHING_TO_UPDATE", "No fields to update.")
    sets = ", ".join(f"{col} = :{col}" for col in changes)  # whitelisted column names
    mysql.execute(f"UPDATE Driver SET {sets} WHERE Driver_ID = :did", {**changes, "did": driver_id})
    audit.log("driver_updated", "Driver", driver_id, actor_type="admin", actor_id=user.id,
              before={k: before[k] for k in changes}, after=changes)
    return ser(mysql.fetch_one("SELECT * FROM Driver WHERE Driver_ID = :d", {"d": driver_id}))


# ------------------------------------------------------------------ branches
@router.get("/branches")
def admin_branches(_: CurrentUser = Depends(require_admin)) -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        "SELECT b.*, "
        " (SELECT Total FROM v_branch_stock s WHERE s.Branch_ID = b.Branch_ID AND s.Vehicle_Class = 'TwoWheeler') AS Two_Total,"
        " (SELECT Total FROM v_branch_stock s WHERE s.Branch_ID = b.Branch_ID AND s.Vehicle_Class = 'FourWheeler') AS Four_Total,"
        " (SELECT COUNT(*) FROM Driver d WHERE d.Branch_ID = b.Branch_ID AND d.Status = 'Active') AS Drivers "
        "FROM Branch b ORDER BY b.Branch_ID")
    return ser([{k.lower(): v for k, v in r.items()} for r in rows])


BRANCH_COLUMNS = {"branch_name": "Branch_Name", "city": "City", "address": "Address", "contact_no": "Contact_No",
                  "latitude": "Latitude", "longitude": "Longitude", "capacity_twowheeler": "Capacity_TwoWheeler",
                  "capacity_fourwheeler": "Capacity_FourWheeler", "capacity_driver": "Capacity_Driver"}


def _branch_unique(name: str | None, contact: str | None, branch_id: int | None = None) -> None:
    """Friendly 409s for the two UNIQUE columns (the index still decides if two admins race)."""
    for col, value, code, msg in (("Branch_Name", name, "BRANCH_EXISTS", "A branch with this name already exists."),
                                  ("Contact_No", contact, "CONTACT_TAKEN", "Another branch has this contact number.")):
        if value is not None and mysql.scalar(
                f"SELECT COUNT(*) FROM Branch WHERE {col} = :v AND Branch_ID <> :b", {"v": value, "b": branch_id or 0}):
            raise ApiError(409, code, msg)


@router.post("/branches", status_code=201)
def create_branch(body: BranchCreateIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    _branch_unique(body.branch_name, body.contact_no)
    values = {BRANCH_COLUMNS[k]: v for k, v in body.model_dump().items()}
    cols = ", ".join(values)
    try:
        bid = mysql.execute(f"INSERT INTO Branch ({cols}) VALUES ({', '.join(':' + c for c in values)})", values)
    except IntegrityError as exc:
        raise ApiError(409, "BRANCH_EXISTS", "Branch name or contact number is already used.") from exc
    audit.log("branch_created", "Branch", bid, actor_type="admin", actor_id=user.id, after=body.model_dump())
    return ser(mysql.fetch_one("SELECT * FROM Branch WHERE Branch_ID = :b", {"b": bid}))


@router.patch("/branches/{branch_id}")
def update_branch(branch_id: int, body: BranchPatchIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    changes = {BRANCH_COLUMNS[k]: v for k, v in body.model_dump().items() if v is not None}
    before = mysql.fetch_one("SELECT * FROM Branch WHERE Branch_ID = :b", {"b": branch_id})
    if before is None:
        raise from_db_code("BRANCH_NOT_FOUND")
    if not changes:
        raise ApiError(422, "NOTHING_TO_UPDATE", "No fields to update.")
    _branch_unique(body.branch_name, body.contact_no, branch_id)
    sets = ", ".join(f"{col} = :{col}" for col in changes)
    try:
        mysql.execute(f"UPDATE Branch SET {sets} WHERE Branch_ID = :bid", {**changes, "bid": branch_id})
    except IntegrityError as exc:
        raise ApiError(409, "BRANCH_EXISTS", "Branch name or contact number is already used.") from exc
    audit.log("branch_updated", "Branch", branch_id, actor_type="admin", actor_id=user.id,
              before={k: before[k] for k in changes}, after=changes)
    return ser(mysql.fetch_one("SELECT * FROM Branch WHERE Branch_ID = :b", {"b": branch_id}))


# ------------------------------------------------------------------ maintenance
@router.get("/maintenance")
def list_maintenance(vehicle_id: int | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, le=100),
                     user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    limit, offset = page_args(page, page_size)
    branch = user.branch_id if user.role == "branch_staff" else None
    where = " WHERE (:v IS NULL OR m.Vehicle_ID = :v) AND (:b IS NULL OR v.Branch_ID = :b)"
    params = {"v": vehicle_id, "b": branch}
    rows = mysql.fetch_all("SELECT m.*, v.Reg_No, v.Type, v.Branch_ID FROM Maintenance m JOIN Vehicle v "
                           "ON v.Vehicle_ID = m.Vehicle_ID" + where +
                           " ORDER BY m.Service_Date DESC, m.Maint_ID DESC LIMIT :l OFFSET :o",
                           {**params, "l": limit, "o": offset})
    total = mysql.scalar("SELECT COUNT(*) FROM Maintenance m JOIN Vehicle v ON v.Vehicle_ID = m.Vehicle_ID" + where,
                         params)
    return ser({"items": [{k.lower(): v for k, v in r.items()} for r in rows], "total": int(total),
                "page": page, "page_size": limit})


@router.post("/maintenance", status_code=201)
def log_service(body: ServiceIn, user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    v = mysql.fetch_one("SELECT Branch_ID, Status, Mileage_KM FROM Vehicle WHERE Vehicle_ID = :v", {"v": body.vehicle_id})
    if v is None:
        raise from_db_code("VEHICLE_NOT_FOUND")
    if user.role == "branch_staff" and user.branch_id != v["Branch_ID"]:
        raise ApiError(403, "WRONG_BRANCH", "This vehicle is at another branch.")
    try:
        call_proc("sp_log_service", [body.vehicle_id, body.service_type, body.cost, body.odometer, body.remarks])
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    after = mysql.fetch_one("SELECT Status, Vehicle_Condition, Next_Service_KM, Last_Service_Date FROM Vehicle "
                            "WHERE Vehicle_ID = :v", {"v": body.vehicle_id})
    audit.log("service_logged", "Vehicle", body.vehicle_id, actor_type="staff", actor_id=user.id,
              before={"Status": v["Status"]}, after=after)
    return ser({"vehicle_id": body.vehicle_id, **{k.lower(): val for k, val in (after or {}).items()}})


# ------------------------------------------------------------------ flags
@router.get("/flags")
def list_flags(status: str | None = "Open", entity_type: str | None = None, flag_type: str | None = None,
               _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    rows = mysql.fetch_all(
        "SELECT f.*, CASE f.Entity_Type WHEN 'Vehicle' THEN v.Reg_No ELSE d.Name END AS Entity_Name, "
        "v.Type AS Vehicle_Type, v.Status AS Vehicle_Status, v.Rating_Price_Multiplier, d.Priority_Weight, "
        "d.Status AS Driver_Status FROM Entity_Flag f "
        "LEFT JOIN Vehicle v ON f.Entity_Type = 'Vehicle' AND v.Vehicle_ID = f.Entity_ID "
        "LEFT JOIN Driver d ON f.Entity_Type = 'Driver' AND d.Driver_ID = f.Entity_ID "
        "WHERE (:s IS NULL OR f.Status = :s) AND (:e IS NULL OR f.Entity_Type = :e) AND (:t IS NULL OR f.Flag_Type = :t) "
        "ORDER BY f.Created_At DESC, f.Flag_ID DESC LIMIT 500",
        {"s": status or None, "e": entity_type, "t": flag_type})
    return ser({"items": [{k.lower(): v for k, v in r.items() if k != "Open_Key"} for r in rows], "total": len(rows)})


@router.patch("/flags/{flag_id}")
def update_flag(flag_id: int, body: FlagPatchIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    flag = mysql.fetch_one("SELECT * FROM Entity_Flag WHERE Flag_ID = :f", {"f": flag_id})
    if flag is None:
        raise ApiError(404, "FLAG_NOT_FOUND", "Flag not found.")
    if flag["Status"] != "Open":
        raise ApiError(409, "FLAG_CLOSED", "This flag is already closed.")
    rating_rules.close_flag(flag_id, body.status, "admin", user.id)
    return ser(mysql.fetch_one("SELECT * FROM Entity_Flag WHERE Flag_ID = :f", {"f": flag_id}))


@router.get("/audit")
def audit_log(entity: str | None = None, limit: int = Query(50, ge=1, le=200),
              _: CurrentUser = Depends(require_admin)) -> list[dict[str, Any]]:
    return audit.recent(entity, limit)

