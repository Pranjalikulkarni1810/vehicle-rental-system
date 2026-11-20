"""Branch counter: list bookings, start and complete trips.

Branch staff only see and act on their own branch (403 WRONG_BRANCH otherwise).
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.errors import ApiError
from app.schemas.api import CompleteTripIn, StartTripIn
from app.security import CurrentUser, check_branch, require_staff_or_admin
from app.services import booking
from app.util import IST, page_args, ser, to_naive_utc

router = APIRouter(prefix="/api/admin", tags=["admin: bookings & trips"])


def _day_start_utc(d: date | None) -> datetime | None:
    return None if d is None else to_naive_utc(datetime.combine(d, time.min).replace(tzinfo=IST))


@router.get("/bookings")
def list_bookings(branch_id: int | None = None, status: str | None = None, date_from: date | None = Query(None, alias="from"),
                  date_to: date | None = Query(None, alias="to"), page: int = Query(1, ge=1),
                  page_size: int = Query(25, ge=1, le=100),
                  user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    if user.role == "branch_staff":
        if branch_id is not None:
            check_branch(user, branch_id)
        branch_id = user.branch_id
    if status and status not in ("Reserved", "Active", "Completed", "Cancelled"):
        raise ApiError(422, "BAD_STATUS", "Unknown booking status.")
    limit, offset = page_args(page, page_size)
    to_excl = None
    if date_to is not None:
        from datetime import timedelta

        to_excl = _day_start_utc(date_to + timedelta(days=1))
    items, total = booking.list_admin_bookings(branch_id, status, _day_start_utc(date_from), to_excl, limit, offset)
    return ser({"items": items, "total": total, "page": page, "page_size": limit})


def _check_trip_branch(user: CurrentUser, trip_id: int, use_drop: bool = False) -> dict[str, Any]:
    ctx = booking.trip_context(trip_id)
    if user.role == "branch_staff":
        allowed = {int(ctx["Pickup_Branch_ID"])} | ({int(ctx["Drop_Branch_ID"])} if use_drop else set())
        if user.branch_id not in allowed:
            raise ApiError(403, "WRONG_BRANCH", "You can only manage trips of your own branch.")
    return ctx


@router.post("/trips/{trip_id}/start")
def start_trip(trip_id: int, body: StartTripIn, user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    _check_trip_branch(user, trip_id)
    return ser(booking.start_trip(trip_id, body.odometer, user.id))


@router.get("/trips/{trip_id}/price-preview")
def price_preview(trip_id: int, end_odometer: int = Query(..., ge=0),
                  user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    _check_trip_branch(user, trip_id, use_drop=True)
    return ser(booking.completion_preview(trip_id, end_odometer))


@router.post("/trips/{trip_id}/complete")
def complete_trip(trip_id: int, body: CompleteTripIn,
                  user: CurrentUser = Depends(require_staff_or_admin)) -> dict[str, Any]:
    # The car is returned at the drop counter, so staff of the pickup OR the drop branch may complete it.
    _check_trip_branch(user, trip_id, use_drop=True)
    return ser(booking.complete_trip(trip_id, body.end_odometer, body.drop_branch_id, user.id))
