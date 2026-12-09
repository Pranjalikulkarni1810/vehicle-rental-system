"""Customer endpoints: bookings, cancellation, ratings and loyalty stats."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.db import mysql
from app.schemas.api import BookingIn, RatingIn
from app.security import CurrentUser, require_customer
from app.services import booking, policy, ratings
from app.util import page_args, ser

router = APIRouter(prefix="/api", tags=["customer"])


@router.post("/bookings", status_code=201)
def create_booking(body: BookingIn, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser(booking.create_booking(user.id, body.quote_ref, body.vehicle_id, body.driver_requested,
                                      body.accepted_price))


@router.get("/bookings")
def my_bookings(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    limit, offset = page_args(page, page_size)
    items, total = booking.list_customer_bookings(user.id, limit, offset)
    return ser({"items": items, "total": total, "page": page, "page_size": limit})


@router.get("/bookings/{booking_id}")
def my_booking(booking_id: int, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser(booking.get_booking(booking_id, user.id))


@router.post("/bookings/{booking_id}/cancel")
def cancel(booking_id: int, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser(booking.cancel_booking(booking_id, user.id))


@router.post("/bookings/{booking_id}/return")
def request_return(booking_id: int, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser(booking.request_return(booking_id, user.id))


@router.post("/ratings", status_code=201)
def rate(body: RatingIn, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ratings.submit(user.id, body.trip_id, body.car_score, body.driver_score, body.value_score, body.comment)


@router.get("/me/stats")
def my_stats(user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    row = mysql.fetch_one("SELECT Previous_Trips, Total_Spent, Loyalty_Discount FROM v_customer_stats "
                          "WHERE Customer_ID = :c", {"c": user.id}) or {}
    trips = int(row.get("Previous_Trips") or 0)
    nxt = policy.next_tier(trips)
    return ser({
        "previous_trips": trips, "total_spent": row.get("Total_Spent") or 0,
        "loyalty_discount": float(row.get("Loyalty_Discount") or 0),
        "next_tier": {"trips_needed": nxt[0], "discount": nxt[1], "trips_to_go": nxt[0] - trips} if nxt else None,
        "tiers": [{"trips": t, "discount": d} for t, d in policy.loyalty_tiers()],
    })
