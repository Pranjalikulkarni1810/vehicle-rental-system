"""Saving a customer's rating: comment to MongoDB first, then the scores to MySQL.

If MongoDB fails, the rating is still saved with Comment_Ref = NULL and a
warning is logged - MySQL is the source of truth.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from bson import ObjectId
from sqlalchemy.exc import IntegrityError
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from app.db import mongo, mysql
from app.db.mysql import DbRuleError
from app.errors import ApiError, from_db_code
from app.services import audit, rating_rules

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _vader() -> SentimentIntensityAnalyzer:
    return SentimentIntensityAnalyzer()


def sentiment(text: str) -> dict[str, Any]:
    compound = _vader().polarity_scores(text)["compound"]
    label = "positive" if compound >= 0.05 else "negative" if compound <= -0.05 else "neutral"
    return {"compound": compound, "label": label}


def submit(customer_id: int, trip_id: int, car: int, driver: int | None, value: int,
           comment: str | None) -> dict[str, Any]:
    trip = mysql.fetch_one(
        "SELECT t.Trip_ID, t.Status, t.Driver_ID, b.Customer_ID, b.Vehicle_ID FROM Trip t "
        "JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE t.Trip_ID = :t", {"t": trip_id})
    if trip is None or int(trip["Customer_ID"]) != customer_id:
        raise ApiError(404, "TRIP_NOT_FOUND", "Trip not found.")
    if trip["Driver_ID"] is not None and driver is None:
        raise ApiError(422, "DRIVER_SCORE_REQUIRED", "Please rate the driver too.")
    if trip["Driver_ID"] is None and driver is not None:
        raise ApiError(422, "NO_DRIVER_ON_TRIP", "This trip had no driver to rate.")
    if mysql.scalar("SELECT COUNT(*) FROM Rating WHERE Trip_ID = :t", {"t": trip_id}):
        raise ApiError(409, "ALREADY_RATED", "You have already rated this trip.")

    from app.services import review_issues  # local import: review_issues uses sentiment() from this module

    comment_ref = None
    text = (comment or "").strip()
    parts = review_issues.analyse(text) if text else []
    if text:
        # rating_id is unknown until MySQL inserts the row, so use a unique placeholder first
        comment_ref = mongo.safe_insert("rating_comments", {
            "rating_id": f"pending-trip-{trip_id}", "trip_id": trip_id, "vehicle_id": int(trip["Vehicle_ID"]),
            "driver_id": trip["Driver_ID"], "customer_id": customer_id, "comment": text,
            "sentiment": sentiment(text), "parts": parts, "created_at": datetime.now(timezone.utc)})
        if comment_ref is None:
            log.warning("Comment for trip %s not stored: MongoDB unavailable", trip_id)

    try:
        rating_id = mysql.execute(
            "INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Driver_Score, Value_Score, Comment_Ref) "
            "VALUES (:t, :c, :car, :d, :v, :ref)",
            {"t": trip_id, "c": customer_id, "car": car, "d": driver, "v": value, "ref": comment_ref})
    except (DbRuleError, IntegrityError) as exc:
        _drop_comment(comment_ref)
        if isinstance(exc, DbRuleError):
            raise from_db_code(exc.code) from exc
        raise ApiError(409, "ALREADY_RATED", "You have already rated this trip.") from exc

    if comment_ref:
        db = mongo.get_db()
        if db is not None:
            db.rating_comments.update_one({"_id": ObjectId(comment_ref)}, {"$set": {"rating_id": rating_id}})
    audit.log("rating_created", "Rating", rating_id, actor_type="customer", actor_id=customer_id,
              after={"trip_id": trip_id, "car": car, "driver": driver, "value": value})
    actions = rating_rules.run_for_trip(trip_id)
    if comment_ref and parts:  # the comment is stored: see if it adds up to a service request
        actions += [f"Service request: {r['part']} on vehicle {r['vehicle_id']} ({r['mentions']} complaints)"
                    for r in review_issues.raise_requests(int(trip["Vehicle_ID"]), parts)]
    return {"rating_id": rating_id, "comment_ref": comment_ref, "comment_saved": bool(comment_ref) or not text,
            "rule_actions": actions, "parts_mentioned": parts}


def _drop_comment(ref: str | None) -> None:
    if not ref:
        return
    db = mongo.get_db()
    if db is not None:
        db.rating_comments.delete_one({"_id": ObjectId(ref)})
