"""Reference lists, vehicle search and quote details (public / customer)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.db import mysql
from app.schemas.api import RecommendIn, SearchIn
from app.security import CurrentUser, optional_customer, require_customer
from app.services import availability, booking, recommendations
from app.util import ser, to_naive_utc

router = APIRouter(prefix="/api", tags=["search"])


@router.get("/branches")
def branches() -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        "SELECT Branch_ID AS id, Branch_Name AS name, City AS city, Address AS address, Latitude AS lat, "
        "Longitude AS lng, Contact_No AS contact_no, Capacity_TwoWheeler AS capacity_two_wheeler, "
        "Capacity_FourWheeler AS capacity_four_wheeler, Capacity_Driver AS capacity_driver FROM Branch ORDER BY Branch_ID")
    return ser(rows)


@router.get("/vehicle-types")
def vehicle_types() -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        "SELECT Type AS type, Seating_Cap AS seats, Base_Rate AS base_rate_per_km, Vehicle_Class AS vehicle_class "
        "FROM Vehicle_Type ORDER BY Base_Rate")
    return ser(rows)


@router.post("/search")
def search(body: SearchIn, user: CurrentUser | None = Depends(optional_customer)) -> dict[str, Any]:
    req = availability.SearchRequest(
        pickup=body.pickup_branch_id, drop=body.drop_branch_id, start=to_naive_utc(body.start),
        end=to_naive_utc(body.end), est_km=body.est_km, driver_requested=body.driver_requested,
        vehicle_class=body.vehicle_class, vehicle_type=body.vehicle_type, min_seats=body.min_seats,
        min_price=body.min_price, max_price=body.max_price, sort=body.sort)
    return ser(availability.search(req, user.id if user else None))


@router.post("/recommendations")
def recommend(body: RecommendIn, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    """Picked for you: cars free for this round trip, ranked by fit, taste (ML), price and rating."""
    req = availability.SearchRequest(pickup=body.pickup_branch_id, drop=body.pickup_branch_id,
                                     start=to_naive_utc(body.start), end=to_naive_utc(body.end), est_km=body.est_km)
    needs = recommendations.TripNeeds(people=body.people, luggage=body.luggage, budget=body.budget)
    return ser(recommendations.recommend(user.id, req, needs))


@router.get("/quotes/{quote_ref}")
def get_quote(quote_ref: str, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    doc = booking.load_quote(quote_ref)
    booking.check_quote_owner(doc, user.id)
    return ser(booking.quote_view(doc))
