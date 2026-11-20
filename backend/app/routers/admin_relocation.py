"""Relocation plans: generate (optimizer), approve, reject, execute."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.db import mysql
from app.db.mysql import DbRuleError, call_proc
from app.errors import ApiError, from_db_code
from app.ml import relocation
from app.schemas.api import GenerateIn
from app.security import CurrentUser, require_admin
from app.services import audit
from app.util import ser

router = APIRouter(prefix="/api/admin/relocation-plans", tags=["admin: relocation"])

PLAN_SELECT = (
    "SELECT rp.*, fb.Branch_Name AS From_Branch_Name, tb.Branch_Name AS To_Branch_Name, v.Reg_No, v.Type AS Vehicle_Type, "
    "d.Name AS Driver_Name FROM Relocation_Plan rp JOIN Branch fb ON fb.Branch_ID = rp.From_Branch_ID "
    "JOIN Branch tb ON tb.Branch_ID = rp.To_Branch_ID LEFT JOIN Vehicle v ON v.Vehicle_ID = rp.Vehicle_ID "
    "LEFT JOIN Driver d ON d.Driver_ID = rp.Driver_ID")


def _plan(plan_id: int) -> dict[str, Any]:
    row = mysql.fetch_one(PLAN_SELECT + " WHERE rp.Plan_ID = :p", {"p": plan_id})
    if row is None:
        raise from_db_code("PLAN_NOT_FOUND")
    return row


@router.get("")
def list_plans(status: str | None = None, resource_type: str | None = None, include_history: bool = False,
               _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    # Historical manual moves from the simulator are hidden unless asked for.
    rows = mysql.fetch_all(
        PLAN_SELECT + " WHERE (:s IS NULL OR rp.Status = :s) AND (:r IS NULL OR rp.Resource_Type = :r) "
        "AND (:h = 1 OR rp.Model_Run_ID IS NOT NULL) ORDER BY rp.Planned_Date DESC, rp.Plan_ID DESC LIMIT 300",
        {"s": status, "r": resource_type, "h": int(include_history)})
    return ser({"items": [{k.lower(): v for k, v in r.items()} for r in rows], "summary": relocation.latest_summary()})


@router.post("/generate")
def generate(body: GenerateIn | None = None, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    summary = relocation.generate_plans(days=body.days if body else None, actor_id=user.id)
    summary.pop("proposals", None)
    return ser(summary)


def _decide(plan_id: int, new_status: str, user: CurrentUser) -> dict[str, Any]:
    plan = _plan(plan_id)
    if plan["Status"] != "Proposed":
        raise ApiError(409, "PLAN_NOT_PROPOSED", f"Only proposed plans can be {new_status.lower()}.")
    mysql.execute("UPDATE Relocation_Plan SET Status = :s, Decided_By = :a WHERE Plan_ID = :p",
                  {"s": new_status, "a": user.id, "p": plan_id})
    audit.log(f"plan_{new_status.lower()}", "Relocation_Plan", plan_id, actor_type="admin", actor_id=user.id,
              before={"Status": "Proposed"}, after={"Status": new_status})
    return ser({k.lower(): v for k, v in _plan(plan_id).items()})


@router.post("/{plan_id}/approve")
def approve(plan_id: int, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return _decide(plan_id, "Approved", user)


@router.post("/{plan_id}/reject")
def reject(plan_id: int, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return _decide(plan_id, "Rejected", user)


@router.post("/{plan_id}/execute")
def execute(plan_id: int, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    try:
        call_proc("sp_execute_relocation", [plan_id, user.id])
    except DbRuleError as exc:
        raise from_db_code(exc.code) from exc
    plan = _plan(plan_id)
    audit.log("plan_executed", "Relocation_Plan", plan_id, actor_type="admin", actor_id=user.id,
              after={"Status": "Executed", "cost": plan["Cost"], "to": plan["To_Branch_ID"]})
    return ser({k.lower(): v for k, v in plan.items()})
