"""The three novelty features: Relocation Deals, review-based service requests (Smart No lives in booking)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.errors import ApiError
from app.security import CurrentUser, require_admin, require_customer
from app.services import deals, review_issues
from app.util import ser

router = APIRouter(tags=["novelty"])


class OfferIn(BaseModel):
    discount_pct: int = Field(default=deals.DEFAULT_DISCOUNT, ge=10, le=90)


class ManualMoveIn(BaseModel):
    vehicle_id: int = Field(ge=1)
    to_branch_id: int = Field(ge=1)
    planned_date: date
    offer_to_customers: bool = False
    discount_pct: int = Field(default=deals.DEFAULT_DISCOUNT, ge=10, le=90)


class AnalyseIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


# ------------------------------------------------------------------ customers: relocation deals
@router.get("/api/deals")
def open_deals(_: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser({"items": deals.open_deals()})


@router.post("/api/deals/{deal_id}/take", status_code=201)
def take_deal(deal_id: int, user: CurrentUser = Depends(require_customer)) -> dict[str, Any]:
    return ser(deals.take(deal_id, user.id))


# ------------------------------------------------------------------ admins: relocation deals
@router.get("/api/admin/deals")
def admin_deals(status: str | None = None, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser({"items": deals.admin_list(status)})


@router.post("/api/admin/relocation-plans/{plan_id}/offer", status_code=201)
def offer_plan(plan_id: int, body: OfferIn | None = None, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser(deals.offer(plan_id, (body or OfferIn()).discount_pct, user.id))


@router.post("/api/admin/deals/offer-all")
def offer_all(body: OfferIn | None = None, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser(deals.offer_all((body or OfferIn()).discount_pct, user.id))


@router.post("/api/admin/deals/{deal_id}/withdraw")
def withdraw(deal_id: int, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser(deals.withdraw(deal_id, user.id))


@router.post("/api/admin/relocation-plans/manual", status_code=201)
def manual_move(body: ManualMoveIn, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    if body.planned_date < date.today():
        raise ApiError(422, "DATE_IN_PAST", "Pick today or a later day.")
    plan_id = deals.plan_manual_move(body.vehicle_id, body.to_branch_id, body.planned_date, user.id)
    out: dict[str, Any] = {"plan_id": plan_id}
    if body.offer_to_customers:
        out["deal"] = deals.offer(plan_id, body.discount_pct, user.id)
    return ser(out)


# ------------------------------------------------------------------ admins: reviews -> service requests
@router.get("/api/admin/service-requests")
def service_requests(status: str | None = None, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    return ser({"items": review_issues.list_requests(status),
                "complaints_to_open": review_issues.COMPLAINTS_TO_OPEN})


@router.post("/api/admin/service-requests/{request_id}/dismiss")
def dismiss_request(request_id: int, user: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    if not review_issues.dismiss(request_id, user.id):
        raise ApiError(409, "REQUEST_NOT_OPEN", "Only open requests can be dismissed.")
    return {"ok": True}


@router.post("/api/admin/review-analyser")
def analyse(body: AnalyseIn, _: CurrentUser = Depends(require_admin)) -> dict[str, Any]:
    """Try the analyser on any text (used live in the demo)."""
    from app.services.ratings import sentiment
    return {"parts": review_issues.analyse(body.text), "overall": sentiment(body.text)}
