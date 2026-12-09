"""HTTP-level tests through FastAPI's TestClient against the test databases."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import mongo, mysql
from app.main import app
from tests.helpers import (
    ADMIN_PASSWORD,
    CUSTOMER_PASSWORD,
    STAFF_PASSWORD,
    Seeded,
    add_branch,
    db_now,
    insert_booking,
)

client = TestClient(app)


def token(path: str, **body: Any) -> dict[str, str]:
    r = client.post(path, json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def customer(db: Seeded) -> dict[str, str]:
    return token("/api/auth/login", email="asha@test.in", password=CUSTOMER_PASSWORD)


def admin() -> dict[str, str]:
    return token("/api/auth/admin/login", username="admin", password=ADMIN_PASSWORD)


def staff(name: str = "staff_a") -> dict[str, str]:
    return token("/api/auth/admin/login", username=name, password=STAFF_PASSWORD)


def iso(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def search_body(db: Seeded, start: datetime, hours: int = 24, **kw: Any) -> dict[str, Any]:
    body = {"vehicle_type": "Sedan", "pickup_branch_id": db.branch_a, "drop_branch_id": db.branch_a,
            "start": iso(start), "end": iso(start + timedelta(hours=hours)), "est_km": 100}
    body.update(kw)
    return body


def assert_error(r: Any, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    err = r.json()["error"]
    assert err["code"] == code and isinstance(err["message"], str) and err["message"]


# ------------------------------------------------------------------ auth
def test_register_login_me(db: Seeded) -> None:
    body = {"name": "Meera Iyer", "phone": "9876543210", "email": "meera@test.in", "password": "Secret123",
            "licence_no": "KA0120230001234", "licence_expiry": str(date.today() + timedelta(days=900))}
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["email"] == "meera@test.in"
    assert_error(client.post("/api/auth/register", json=body), 409, "EMAIL_TAKEN")
    h = token("/api/auth/login", email="meera@test.in", password="Secret123")
    assert client.get("/api/auth/me", headers=h).json()["role"] == "customer"
    assert_error(client.post("/api/auth/login", json={"email": "meera@test.in", "password": "wrong123"}),
                 401, "BAD_CREDENTIALS")


@pytest.mark.parametrize("field,value", [("password", "allletters"), ("password", "short1"), ("phone", "12345"),
                                         ("licence_expiry", "2020-01-01"), ("email", "not-an-email")])
def test_register_validation(db: Seeded, field: str, value: str) -> None:
    body = {"name": "X Y", "phone": "9876543299", "email": "xy@test.in", "password": "Secret123",
            "licence_no": "KA0120230009999", "licence_expiry": str(date.today() + timedelta(days=900)), field: value}
    assert_error(client.post("/api/auth/register", json=body), 422, "VALIDATION_ERROR")


def test_reserved_test_domain_email_is_accepted(db: Seeded) -> None:
    """The documented demo account uses demo@rental.test; '.test' must be allowed."""
    body = {"name": "Demo Person", "phone": "9876500000", "email": "Someone@Rental.Test", "password": "Secret123",
            "licence_no": "KA0120230005555", "licence_expiry": str(date.today() + timedelta(days=900))}
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["email"] == "someone@rental.test"
    assert client.post("/api/auth/login", json={"email": "someone@rental.test", "password": "Secret123"}).status_code == 200


def test_roles(db: Seeded) -> None:
    assert_error(client.get("/api/admin/vehicles"), 401, "NOT_AUTHENTICATED")
    assert_error(client.get("/api/admin/vehicles", headers=customer(db)), 403, "FORBIDDEN")
    assert_error(client.get("/api/admin/vehicles", headers=staff()), 403, "FORBIDDEN")  # admin only
    assert client.get("/api/admin/vehicles", headers=admin()).status_code == 200
    assert_error(client.get("/api/bookings", headers=admin()), 403, "FORBIDDEN")       # customers only
    assert_error(client.get("/api/admin/bookings", headers={"Authorization": "Bearer junk"}), 401, "INVALID_TOKEN")
    # staff only see their own branch and cannot ask for another one
    r = client.get("/api/admin/bookings", headers=staff())
    assert r.status_code == 200
    assert_error(client.get(f"/api/admin/bookings?branch_id={db.branch_b}", headers=staff()), 403, "WRONG_BRANCH")


# ------------------------------------------------------------------ search
def test_search_validation(db: Seeded) -> None:
    now = db_now()
    assert_error(client.post("/api/search", json=search_body(db, now + timedelta(minutes=20))), 422, "START_TOO_SOON")
    assert_error(client.post("/api/search", json=search_body(db, now + timedelta(days=1), hours=-2)),
                 422, "END_BEFORE_START")
    assert_error(client.post("/api/search", json=search_body(db, now + timedelta(days=1), hours=24 * 31)),
                 422, "TOO_LONG")
    assert_error(client.post("/api/search", json=search_body(db, now + timedelta(days=1), pickup_branch_id=999)),
                 422, "BRANCH_NOT_FOUND")
    assert_error(client.post("/api/search", json=search_body(db, now + timedelta(days=1), est_km=-5)),
                 422, "VALIDATION_ERROR")


def test_search_results_and_lost_demand(db: Seeded) -> None:
    now = db_now()
    r = client.post("/api/search", json=search_body(db, now + timedelta(days=1)))
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert {x["vehicle"]["id"] for x in res} == {db.sedan1, db.sedan2}
    first = res[0]
    assert first["price"] > 0 and first["quote_ref"] and first["valid_until"].endswith("Z")
    assert first["price_breakdown"]["final_price"] == first["price"] and first["explanation"]
    assert "****" in first["vehicle"]["reg_no"]
    # no SUV at Indiranagar -> empty list and a lost_demand event
    r = client.post("/api/search", json=search_body(db, now + timedelta(days=1), vehicle_type="SUV"))
    assert r.json()["results"] == [] and r.json()["lost_reason"] == "NO_VEHICLE"
    # price filter excludes everything
    r = client.post("/api/search", json=search_body(db, now + timedelta(days=1), max_price=10))
    assert r.json()["lost_reason"] == "PRICE_FILTER"
    if mongo.is_up():
        reasons = {d["reason"] for d in mongo.get_db().lost_demand.find()}
        assert {"NO_VEHICLE", "PRICE_FILTER"} <= reasons


def test_search_with_driver(db: Seeded) -> None:
    now = db_now()
    r = client.post("/api/search", json=search_body(db, now + timedelta(days=1), driver_requested=True))
    first = r.json()["results"][0]
    assert first["driver_included"] and first["price_breakdown"]["driver_charge"] == 1200


def test_one_way_search_needs_a_free_day_before_the_next_booking(db: Seeded) -> None:
    start = db_now().replace(hour=4, minute=0, second=0, microsecond=0) + timedelta(days=1)
    # both sedans are booked again from A: sedan1 the evening after the trip, sedan2 two days later
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, start + timedelta(days=1, hours=6),
                   start + timedelta(days=2))
    insert_booking(db.customer, db.sedan2, db.branch_a, db.branch_a, start + timedelta(days=3),
                   start + timedelta(days=4))
    r = client.post("/api/search", json=search_body(db, start, drop_branch_id=db.branch_b))
    assert [x["vehicle"]["id"] for x in r.json()["results"]] == [db.sedan2]


def test_one_way_price_covers_the_planned_return(db: Seeded) -> None:
    """Regression: a one-way quote used to be lower than the return move the booking then planned."""
    c = customer(db)
    far = add_branch("Chennai Central", 13.0827, 80.2707)  # ~330 km by road from the test branches
    start = db_now().replace(hour=4, minute=0, second=0, microsecond=0) + timedelta(days=1)
    insert_booking(db.customer, db.sedan2, db.branch_a, db.branch_a, start + timedelta(days=3),
                   start + timedelta(days=4))
    insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, start + timedelta(days=3, hours=1),
                   start + timedelta(days=4))
    r = client.post("/api/search", headers=c, json=search_body(db, start, hours=6, est_km=20,
                                                               drop_branch_id=far))
    pick = r.json()["results"][0]
    bk = client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"], "vehicle_id": pick["vehicle"]["id"],
                                                       "driver_requested": False})
    assert bk.status_code == 201, bk.text
    plan = mysql.fetch_one("SELECT Cost FROM Relocation_Plan WHERE Booking_ID = :b", {"b": bk.json()["booking_id"]})
    assert plan is not None
    assert bk.json()["est_price"] > float(plan["Cost"])


def test_search_hides_vehicle_in_maintenance(db: Seeded) -> None:
    mysql.execute("UPDATE Vehicle SET Status = 'Maintenance' WHERE Vehicle_ID = :v", {"v": db.sedan2})
    r = client.post("/api/search", json=search_body(db, db_now() + timedelta(days=1)))
    assert [x["vehicle"]["id"] for x in r.json()["results"]] == [db.sedan1]


# ------------------------------------------------------------------ full flow
def test_full_flow_book_start_complete_rate(db: Seeded) -> None:
    c, a = customer(db), staff()
    start = db_now() + timedelta(minutes=90)  # close enough that staff may start it (2-hour rule)
    s = client.post("/api/search", headers=c, json=search_body(db, start, drop_branch_id=db.branch_b,
                                                               driver_requested=True)).json()
    pick = s["results"][0]
    q = client.get(f"/api/quotes/{pick['quote_ref']}", headers=c)
    assert q.status_code == 200 and q.json()["price"] == pick["price"]

    r = client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"], "vehicle_id": pick["vehicle"]["id"],
                                                      "driver_requested": True})
    assert r.status_code == 201, r.text
    bk = r.json()
    assert bk["status"] == "Reserved" and bk["driver_name"] and bk["est_price"] == pick["price"]
    assert_error(client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"],
                                                               "vehicle_id": pick["vehicle"]["id"],
                                                               "driver_requested": True}), 409, "QUOTE_USED")

    trip = bk["trip_id"]
    assert_error(client.post(f"/api/admin/trips/{trip}/start", headers=staff("staff_b"), json={"odometer": 10000}),
                 403, "WRONG_BRANCH")
    assert_error(client.post(f"/api/admin/trips/{trip}/start", headers=a, json={"odometer": 9000}),
                 422, "ODOMETER_MISMATCH")
    assert client.post(f"/api/admin/trips/{trip}/start", headers=a, json={"odometer": 10000}).json()["status"] == "Active"

    # the customer says the car is back; it shows up first, flagged, on the staff list
    assert client.get(f"/api/bookings/{bk['booking_id']}", headers=c).json()["can_request_return"] is True
    back = client.post(f"/api/bookings/{bk['booking_id']}/return", headers=c)
    assert back.status_code == 200, back.text
    assert back.json()["return_requested_at"] and back.json()["can_request_return"] is False
    assert back.json()["status"] == "Active"
    assert_error(client.post(f"/api/bookings/{bk['booking_id']}/return", headers=c), 409, "RETURN_ALREADY_REQUESTED")
    first = client.get("/api/admin/bookings", headers=a).json()["items"][0]
    assert first["booking_id"] == bk["booking_id"] and first["return_requested_at"]

    preview = client.get(f"/api/admin/trips/{trip}/price-preview?end_odometer=10500", headers=a).json()
    assert preview["extra_km"] > 0 and preview["final_price"] > preview["est_price"]
    done = client.post(f"/api/admin/trips/{trip}/complete", headers=a,
                       json={"end_odometer": 10500, "drop_branch_id": db.branch_b})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "Completed" and done.json()["final_price"] == preview["final_price"]
    v = mysql.fetch_one("SELECT Branch_ID, Mileage_KM FROM Vehicle WHERE Vehicle_ID = :v", {"v": pick["vehicle"]["id"]})
    assert v == {"Branch_ID": db.branch_b, "Mileage_KM": 10500}

    assert_error(client.post("/api/ratings", headers=c, json={"trip_id": trip, "car_score": 5, "value_score": 4}),
                 422, "DRIVER_SCORE_REQUIRED")
    r = client.post("/api/ratings", headers=c, json={"trip_id": trip, "car_score": 5, "driver_score": 4,
                                                     "value_score": 4, "comment": "Very clean car, great driver!"})
    assert r.status_code == 201, r.text
    assert_error(client.post("/api/ratings", headers=c, json={"trip_id": trip, "car_score": 5, "driver_score": 4,
                                                              "value_score": 4}), 409, "ALREADY_RATED")
    if mongo.is_up():
        doc = mongo.get_db().rating_comments.find_one({"trip_id": trip})
        assert doc["rating_id"] == r.json()["rating_id"] and doc["sentiment"]["label"] == "positive"
    mine = client.get("/api/bookings", headers=c).json()["items"]
    assert mine[0]["rated"] is True
    stats = client.get("/api/me/stats", headers=c).json()
    assert stats["previous_trips"] == 1 and stats["next_tier"]["trips_needed"] == 3


def test_cancel_with_fee_preview(db: Seeded) -> None:
    c = customer(db)
    s = client.post("/api/search", headers=c, json=search_body(db, db_now() + timedelta(hours=5))).json()
    pick = s["results"][0]
    bk = client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"],
                                                       "vehicle_id": pick["vehicle"]["id"]}).json()
    assert bk["cancel_fee_if_now"] == pytest.approx(round(0.2 * pick["price"], 2))
    r = client.post(f"/api/bookings/{bk['booking_id']}/cancel", headers=c)
    assert r.status_code == 200 and r.json()["payment_status"] == "PartiallyRefunded"
    assert_error(client.post(f"/api/bookings/{bk['booking_id']}/cancel", headers=c), 409, "NOT_CANCELLABLE")


def test_price_changed_needs_confirmation(db: Seeded) -> None:
    c = customer(db)
    s = client.post("/api/search", headers=c, json=search_body(db, db_now() + timedelta(days=2))).json()
    pick = s["results"][0]
    mysql.execute("UPDATE Vehicle SET Per_KM_Price_Basic = Per_KM_Price_Basic * 1.3 WHERE Vehicle_ID = :v",
                  {"v": pick["vehicle"]["id"]})
    body = {"quote_ref": pick["quote_ref"], "vehicle_id": pick["vehicle"]["id"]}
    r = client.post("/api/bookings", headers=c, json=body)
    assert_error(r, 409, "PRICE_CHANGED")
    new_price = r.json()["error"]["new_price"]
    assert new_price > pick["price"]
    r = client.post("/api/bookings", headers=c, json={**body, "accepted_price": new_price})
    assert r.status_code == 201 and r.json()["est_price"] == new_price


def test_quote_errors(db: Seeded) -> None:
    c = customer(db)
    assert_error(client.post("/api/bookings", headers=c, json={"quote_ref": "nonsense", "vehicle_id": 1}),
                 404, "QUOTE_NOT_FOUND")
    s = client.post("/api/search", headers=c, json=search_body(db, db_now() + timedelta(days=2))).json()
    pick = s["results"][0]
    other = db.sedan1 if pick["vehicle"]["id"] != db.sedan1 else db.sedan2
    assert_error(client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"], "vehicle_id": other}),
                 422, "QUOTE_MISMATCH")
    other_customer = token("/api/auth/login", email="ravi@test.in", password=CUSTOMER_PASSWORD)
    assert_error(client.post("/api/bookings", headers=other_customer,
                             json={"quote_ref": pick["quote_ref"], "vehicle_id": pick["vehicle"]["id"]}),
                 403, "QUOTE_NOT_YOURS")


def test_unknown_route_has_error_shape(db: Seeded) -> None:
    assert_error(client.get("/api/does-not-exist"), 404, "NOT_FOUND")


def test_works_when_mongo_is_down(db: Seeded, monkeypatch: pytest.MonkeyPatch) -> None:
    """Degraded mode: search and booking still work with a signed quote token."""
    monkeypatch.setattr(mongo, "get_db", lambda: None)
    c = customer(db)
    s = client.post("/api/search", headers=c, json=search_body(db, db_now() + timedelta(days=3))).json()
    pick = s["results"][0]
    assert pick["quote_ref"].startswith("jwt:")
    r = client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"],
                                                      "vehicle_id": pick["vehicle"]["id"]})
    assert r.status_code == 201, r.text
    assert client.get("/api/health").json()["mongo"] is False


def test_admin_endpoints_load(db: Seeded) -> None:
    h = admin()
    for path in ("/api/admin/reports/kpi", "/api/admin/reports/supply-demand", "/api/admin/reports/ratings",
                 "/api/admin/drivers", "/api/admin/flags", "/api/admin/relocation-plans", "/api/admin/ml/runs",
                 "/api/admin/ml/forecast", "/api/admin/maintenance", "/api/admin/branches", "/api/health"):
        r = client.get(path, headers=h)
        assert r.status_code == 200, (path, r.text)


def test_retire_is_permanent_via_api(db: Seeded) -> None:
    h = admin()
    assert client.patch(f"/api/admin/vehicles/{db.sedan2}", headers=h, json={"status": "Retired"}).status_code == 200
    assert_error(client.patch(f"/api/admin/vehicles/{db.sedan2}", headers=h, json={"status": "Available"}),
                 409, "VEHICLE_RETIRED")


def test_openapi_lists_every_endpoint() -> None:
    paths = client.get("/openapi.json").json()["paths"]
    expected = [
        "/api/auth/register", "/api/auth/login", "/api/auth/admin/login", "/api/auth/me", "/api/branches",
        "/api/vehicle-types", "/api/search", "/api/quotes/{quote_ref}", "/api/bookings", "/api/bookings/{booking_id}",
        "/api/bookings/{booking_id}/cancel", "/api/bookings/{booking_id}/return", "/api/ratings", "/api/me/stats", "/api/admin/bookings",
        "/api/admin/trips/{trip_id}/start", "/api/admin/trips/{trip_id}/complete", "/api/admin/vehicles",
        "/api/admin/vehicles/{vehicle_id}", "/api/admin/drivers", "/api/admin/drivers/{driver_id}",
        "/api/admin/branches", "/api/admin/branches/{branch_id}", "/api/admin/maintenance", "/api/admin/flags",
        "/api/admin/flags/{flag_id}", "/api/admin/relocation-plans", "/api/admin/relocation-plans/generate",
        "/api/admin/relocation-plans/{plan_id}/approve", "/api/admin/relocation-plans/{plan_id}/reject",
        "/api/admin/relocation-plans/{plan_id}/execute", "/api/admin/ml/forecast", "/api/admin/ml/runs",
        "/api/admin/ml/retrain", "/api/admin/ml/price-explain", "/api/admin/reports/kpi",
        "/api/admin/reports/supply-demand", "/api/admin/reports/ratings", "/api/admin/jobs/nightly", "/api/health"]
    missing = [p for p in expected if p not in paths]
    assert not missing, missing
