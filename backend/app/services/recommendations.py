"""The "Picked for you" page: rank the cars free for a customer's trip.

match = trip fit x (55 % + 20 % taste (collaborative-filtering model) + 15 % price + 10 % car rating)

Fit multiplies the rest, so a car that does not suit the trip (no room for the suitcases) cannot be
rescued by being cheap or popular.

* trip fit (rules): enough seats without a far-too-big car, boot space for the luggage, comfort for
  long drives, easy parking for short city hops, and the customer's budget;
* taste: ``app.ml.recommender`` scores each car from the customer's past trips (popularity if
  there is no model or no history);
* price: cheaper than the other candidates; rating: the car's average car score.

The candidates and their prices come from the normal search, so every pick has a real quote and
"Book" goes straight to the booking page. The weights are in ``WEIGHTS``.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.db import mysql
from app.ml import recommender
from app.services import availability
from app.services.pricing_core import billing_days

# match = fit x (WEIGHTS["fit"] + taste, price and rating shares); the four add up to 1
WEIGHTS = {"fit": 0.55, "taste": 0.20, "price": 0.15, "rating": 0.10}
TOP_N = 6
LUGGAGE_NEED = {"none": 0, "light": 1, "heavy": 3}
# 0-3 per vehicle type: boot space, long-drive comfort, ease in city traffic
TRAITS: dict[str, dict[str, int]] = {
    "Two-Wheeler": {"boot": 0, "highway": 0, "city": 3},
    "Hatchback": {"boot": 1, "highway": 1, "city": 3},
    "Sedan": {"boot": 2, "highway": 3, "city": 2},
    "MUV": {"boot": 3, "highway": 2, "city": 1},
    "SUV": {"boot": 3, "highway": 3, "city": 1},
}
LONG_KM_PER_DAY = 250
CITY_KM_PER_DAY = 80


@dataclass
class TripNeeds:
    people: int
    luggage: str          # none | light | heavy
    budget: float | None  # most the customer wants to pay, or None


def fit_score(vtype: str, seats: int, needs: TripNeeds, km_per_day: float,
              price: float) -> tuple[float, list[str], list[str]]:
    """0..1, the reasons a customer would like it (best first) and the warnings.

    The score is a weighted mean of seats, luggage (counts twice when there is luggage), road type
    and budget. A boot that is too small is punished squared: suitcases that do not fit matter more
    than a slightly higher price.
    """
    t = TRAITS.get(vtype, {"boot": 1, "highway": 1, "city": 1})
    parts: list[tuple[float, float]] = []  # (score, weight)
    reasons: list[tuple[float, str]] = []
    warnings: list[str] = []

    spare = seats - needs.people
    seat_s = 1.0 if spare <= 2 else max(0.5, 1 - 0.1 * (spare - 2))
    parts.append((seat_s, 1))
    if needs.people > 1 and spare <= 2:
        reasons.append((0.9, f"{seats} seats, right for {needs.people} people"))

    need = LUGGAGE_NEED.get(needs.luggage, 1)
    lug_s = 1.0 if t["boot"] >= need else (t["boot"] / need) ** 2
    parts.append((lug_s, need if need else 1))  # suitcases count 3x, backpacks 2x
    if need == 3 and t["boot"] >= 3:
        reasons.append((1.0, "Big boot for heavy luggage"))
    elif need and t["boot"] == 0:
        warnings.append("No boot: only for a small bag")
    elif t["boot"] < need:
        warnings.append("Small boot: suitcases may not fit")

    if km_per_day >= LONG_KM_PER_DAY:
        road_s = t["highway"] / 3
        if t["highway"] >= 3:
            reasons.append((0.8, f"Comfortable for {km_per_day:.0f} km a day"))
    elif km_per_day <= CITY_KM_PER_DAY:
        road_s = t["city"] / 3
        if t["city"] >= 3:
            reasons.append((0.7, "Easy to park on short city hops"))
    else:
        road_s = (t["highway"] + t["city"]) / 6
    parts.append((road_s, 1))

    if needs.budget is not None:
        if price <= needs.budget:
            budget_s = 1.0
            reasons.append((0.85, f"₹{needs.budget - price:,.0f} under your budget"))
        else:
            budget_s = max(0.0, 1 - (price - needs.budget) / needs.budget * 2)
            warnings.append(f"₹{price - needs.budget:,.0f} over your budget")
        parts.append((budget_s, 1))

    score = sum(s * w for s, w in parts) / sum(w for _, w in parts)
    return score, [text for _, text in sorted(reasons, key=lambda r: -r[0])], warnings


def history(customer_id: int) -> list[dict[str, Any]]:
    """Past and upcoming (not cancelled) bookings, with the car score the customer gave."""
    return mysql.fetch_all(
        "SELECT b.Vehicle_ID, v.Type, b.Pickup_Branch_ID, r.Car_Score FROM Booking b "
        "JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID JOIN Trip t ON t.Booking_ID = b.Booking_ID "
        "LEFT JOIN Rating r ON r.Trip_ID = t.Trip_ID "
        "WHERE b.Customer_ID = :c AND b.Status <> 'Cancelled'", {"c": customer_id})


def recommend(customer_id: int, req: availability.SearchRequest, needs: TripNeeds) -> dict[str, Any]:
    req.min_seats = max(req.min_seats, needs.people)
    found = availability.search(req, customer_id)
    results: list[dict[str, Any]] = found["results"]

    past = history(customer_id)
    hist = [(int(h["Vehicle_ID"]), recommender.trip_weight(h["Car_Score"])) for h in past]
    taste, source = recommender.taste_scores(hist, [r["vehicle"]["id"] for r in results])
    past_types = Counter(h["Type"] for h in past)
    liked_types = {h["Type"] for h in past if h["Car_Score"] is not None and int(h["Car_Score"]) >= 4}

    days = billing_days(req.start, req.end)
    km_per_day = req.est_km / days
    prices = sorted(r["price"] for r in results)
    n = len(prices)
    picks = []
    for r in results:
        v = r["vehicle"]
        fit, reasons, warnings = fit_score(v["type"], int(v["seats"]), needs, km_per_day, r["price"])
        price_s = 1.0 if n == 1 else 1 - prices.index(r["price"]) / (n - 1)
        rating_s = (r["avg_car_score"] or 4.0) / 5
        taste_s = taste.get(v["id"], 0.0)
        match = fit * (WEIGHTS["fit"] + WEIGHTS["taste"] * taste_s + WEIGHTS["price"] * price_s
                       + WEIGHTS["rating"] * rating_s)
        extra: list[str] = []
        if v["type"] in liked_types:
            extra.append(f"You rated a {v['type']} 4★ or more before")
        elif past_types.get(v["type"]):
            extra.append(f"You have rented a {v['type']} before")
        if taste_s >= 0.8 and source == "model":
            extra.append("Customers who rented your past cars also chose this one")
        elif taste_s >= 0.8:
            extra.append("Popular with ROVE customers")
        if price_s >= 0.8 and n > 2:
            extra.append("One of the cheapest for these dates")
        if r["avg_car_score"] and r["avg_car_score"] >= 4.2 and r["rating_count"] >= 5:
            extra.append(f"Rated {r['avg_car_score']:.1f}★ by {r['rating_count']} customers")
        picks.append({**r, "match": round(100 * match), "reasons": (reasons + extra)[:4], "warnings": warnings,
                      "scores": {"fit": round(fit, 3), "taste": round(taste_s, 3), "price": round(price_s, 3),
                                 "rating": round(rating_s, 3)}})
    # A budget is a hard line: every car within it ranks above every car over it. Over-budget cars only fill
    # the list when fewer than TOP_N fit, cheapest first, and carry a warning.
    budget = needs.budget
    within = [p for p in picks if budget is None or p["price"] <= budget]
    over = [p for p in picks if budget is not None and p["price"] > budget]
    within.sort(key=lambda p: (-p["match"], p["price"], p["vehicle"]["id"]))
    over.sort(key=lambda p: (p["price"], -p["match"], p["vehicle"]["id"]))
    for p in over:
        p["over_budget"] = True
    fav = past_types.most_common(1)[0][0] if past_types else None
    return {
        "results": (within + over)[:TOP_N], "considered": n, "lost_reason": found["lost_reason"],
        "within_budget": len(within) if budget is not None else None,
        "profile": {"trips": len(past), "favourite_type": fav, "types": dict(past_types)},
        "taste_source": source, "weights": WEIGHTS, "model": recommender.info(),
    }
