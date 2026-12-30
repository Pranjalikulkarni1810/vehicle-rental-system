"""Demo data for the novelty features (safe to re-run).

    python -m app.seed.demo_novelty

1. Relocation Deals: plans a few car moves between nearby cities, towards the city with the higher demand
   forecast for that day, and offers them to customers at 50-70 % off.
2. Review insights: adds sample review comments (marked demo_seed in MongoDB) to real completed trips of
   three cars, so the analyser opens service requests for AC, brakes and interior.
The dataset has no comment texts, so these comments are SAMPLE data for the demo, not real reviews.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from app.db import mongo, mysql
from app.services import availability, deals, review_issues
from app.services.ratings import sentiment
from app.util import local_date, now_utc

PAIRS = [("Bengaluru", "Mysuru"), ("Mumbai", "Pune"), ("Chennai", "Bengaluru"), ("Kochi", "Thiruvananthapuram"),
         ("Delhi", "Jaipur"), ("Hyderabad", "Vijayawada"), ("Ahmedabad", "Surat"), ("Kozhikode", "Kochi")]
DISCOUNTS = [50, 60, 70]

COMPLAINTS = {
    "AC": ["The AC was not cooling at all, very hot inside.", "Nice car but the AC is weak, had to keep windows open.",
           "AC stopped working after an hour."],
    "Brakes": ["Brakes squeak loudly every time I stop.", "The brakes feel weak, felt unsafe on the ghat road."],
    "Interior": ["Seats were dirty and there was a bad smell inside.", "Interior not clean, stains on the back seat."],
}
SINGLES = ["Steering pulls slightly to the left.", "Great drive, no issues with the engine.",
           "Smooth car and clean interior, would book again."]


def _branch(city: str) -> int | None:
    return mysql.scalar("SELECT Branch_ID FROM Branch WHERE City = :c", {"c": city})


def seed_deals(admin_id: int) -> int:
    if mysql.scalar("SELECT COUNT(*) FROM Relocation_Deal WHERE Status = 'Open' AND Pickup_At > UTC_TIMESTAMP()") >= 4:
        return 0
    rng = random.Random(7)
    made = 0
    for i, (a, b) in enumerate(PAIRS):
        fa, fb = _branch(a), _branch(b)
        if not fa or not fb:
            continue
        day = local_date(now_utc()) + timedelta(days=1 + i % 3)
        fc = {r["Branch_ID"]: float(r["Predicted_Bookings"]) for r in mysql.fetch_all(
            "SELECT Branch_ID, Predicted_Bookings FROM Demand_Forecast WHERE Vehicle_Class = 'FourWheeler' "
            "AND Forecast_Date = :d AND Branch_ID IN (:a, :b)", {"d": day, "a": fa, "b": fb})}
        src, dst, dst_city = (fb, fa, a) if fc.get(fa, 0) > fc.get(fb, 0) else (fa, fb, b)
        start, end = deals.deal_window(day)
        km = float(mysql.scalar("SELECT fn_road_km(:a, :b)", {"a": src, "b": dst}))
        cars = [c for c in availability.candidates(availability.SearchRequest(pickup=src, drop=dst, start=start,
                                                                              end=end, est_km=km))
                if c["Vehicle_Class"] == "FourWheeler"]
        if not cars:
            continue
        car = rng.choice(cars)
        plan = deals.plan_manual_move(int(car["Vehicle_ID"]), dst, day, admin_id)
        need = fc.get(dst)
        reason = (f"Forecast: {dst_city} expects {need:.1f} car bookings on {day:%d %b}" if need is not None
                  else f"{dst_city} needs more cars on {day:%d %b}")
        mysql.execute("UPDATE Relocation_Plan SET Reason = :r WHERE Plan_ID = :p", {"r": reason, "p": plan})
        deals.offer(plan, DISCOUNTS[i % len(DISCOUNTS)], admin_id)
        made += 1
    return made


def seed_reviews() -> int:
    db = mongo.get_db()
    if db is None:
        return 0
    db.rating_comments.delete_many({"demo_seed": True})
    texts = [t for ts in COMPLAINTS.values() for t in ts]
    mysql.execute("DELETE FROM Service_Request WHERE Last_Comment IN (" + ", ".join(f":t{i}" for i in range(len(texts)))
                  + ")", {f"t{i}": t for i, t in enumerate(texts)})
    # cars with several completed, rated trips and no service in the last week
    cars = mysql.fetch_all(
        "SELECT b.Vehicle_ID, COUNT(*) n FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID "
        "JOIN Booking b ON b.Booking_ID = t.Booking_ID JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID "
        "JOIN Vehicle_Type vt ON vt.Type = v.Type "
        "WHERE vt.Vehicle_Class = 'FourWheeler' AND v.Status = 'Available' AND (v.Last_Service_Date IS NULL OR v.Last_Service_Date < UTC_DATE() - INTERVAL 7 DAY) "
        "GROUP BY b.Vehicle_ID HAVING n >= 4 ORDER BY b.Vehicle_ID LIMIT 4")
    added = 0
    now = datetime.now(timezone.utc)
    plan = list(COMPLAINTS.items())
    for idx, car in enumerate(cars):
        vid = int(car["Vehicle_ID"])
        ratings = mysql.fetch_all(
            "SELECT r.Rating_ID, r.Trip_ID, r.Customer_ID, t.Driver_ID FROM Rating r JOIN Trip t ON t.Trip_ID = r.Trip_ID "
            "JOIN Booking b ON b.Booking_ID = t.Booking_ID WHERE b.Vehicle_ID = :v ORDER BY r.Rating_ID DESC LIMIT 4",
            {"v": vid})
        texts = plan[idx][1] if idx < len(plan) else SINGLES
        for k, (r, text) in enumerate(zip(ratings, texts, strict=False)):
            parts = review_issues.analyse(text)
            db.rating_comments.insert_one({
                "rating_id": int(r["Rating_ID"]), "trip_id": int(r["Trip_ID"]), "vehicle_id": vid,
                "driver_id": r["Driver_ID"], "customer_id": int(r["Customer_ID"]), "comment": text,
                "sentiment": sentiment(text), "parts": parts, "created_at": now - timedelta(days=6 - 2 * k),
                "demo_seed": True})
            review_issues.raise_requests(vid, parts)
            added += 1
    return added


def main() -> None:
    admin_id = mysql.scalar("SELECT Admin_ID FROM Admin_User WHERE Role = 'Admin' ORDER BY Admin_ID LIMIT 1")
    d = seed_deals(int(admin_id))
    r = seed_reviews()
    open_requests = mysql.scalar("SELECT COUNT(*) FROM Service_Request WHERE Status = 'Open'")
    print(f"relocation deals offered: {d}; sample review comments added: {r}; open service requests: {open_requests}")


if __name__ == "__main__":
    main()
