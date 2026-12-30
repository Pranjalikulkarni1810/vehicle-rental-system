"""The three novelty features: Relocation Deals, Smart No and review-based service requests."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.db import mongo, mysql
from app.util import local_date, now_utc
from tests.api.test_api import admin, assert_error, client, customer, search_body, token
from tests.helpers import CUSTOMER_PASSWORD, Seeded, db_now, insert_booking


def _tomorrow_ist() -> date:
    return (now_utc().replace(tzinfo=None) + timedelta(hours=5, minutes=30)).date() + timedelta(days=1)


def _customer2() -> dict[str, str]:
    return token("/api/auth/login", email="ravi@test.in", password=CUSTOMER_PASSWORD)


# ------------------------------------------------------------------ 1. Relocation Deals
def test_relocation_deal_customer_or_company(db: Seeded) -> None:
    a, c, c2 = admin(), customer(db), _customer2()
    # an admin plans a move of sedan2 from branch A to branch B tomorrow and offers it to customers at 60 % off
    r = client.post("/api/admin/relocation-plans/manual", headers=a,
                    json={"vehicle_id": db.sedan2, "to_branch_id": db.branch_b, "planned_date": str(_tomorrow_ist()),
                          "offer_to_customers": True, "discount_pct": 60})
    assert r.status_code == 201, r.text
    plan_id, deal = r.json()["plan_id"], r.json()["deal"]
    assert deal["status"] == "Open" and deal["deal_price"] < deal["normal_price"]
    assert deal["normal_price"] * 0.4 <= deal["deal_price"] <= deal["normal_price"] * 0.4 + 10  # rounded up to Rs 10
    assert_error(client.post(f"/api/admin/relocation-plans/{plan_id}/offer", headers=a, json={}),
                 409, "DEAL_ALREADY_OPEN")  # one open deal per move (uq_deal_one_open)

    listed = client.get("/api/deals", headers=c).json()["items"]
    assert [d["deal_id"] for d in listed] == [deal["deal_id"]]
    assert "*" in listed[0]["vehicle"]["reg_no"] and listed[0]["to"]["id"] == db.branch_b

    # a customer takes it: a one-way booking A -> B at the deal price; the move costs the company nothing
    t = client.post(f"/api/deals/{deal['deal_id']}/take", headers=c)
    assert t.status_code == 201, t.text
    bk = t.json()
    assert bk["est_price"] == deal["deal_price"]
    assert (bk["pickup_branch_id"], bk["drop_branch_id"]) == (db.branch_a, db.branch_b)
    plan = mysql.fetch_one("SELECT Status, Cost FROM Relocation_Plan WHERE Plan_ID = :p", {"p": plan_id})
    assert plan["Status"] == "Executed" and float(plan["Cost"]) == 0
    assert_error(client.post(f"/api/deals/{deal['deal_id']}/take", headers=c2), 409, "DEAL_NOT_OPEN")
    assert client.get("/api/deals", headers=c2).json()["items"] == []

    # the customer cancels: trigger trg_deal_reopen_on_cancel reopens the deal and restores the move's cost
    assert client.post(f"/api/bookings/{bk['booking_id']}/cancel", headers=c).status_code == 200
    d = mysql.fetch_one("SELECT Status, Booking_ID, Plan_Cost FROM Relocation_Deal WHERE Deal_ID = :d",
                        {"d": deal["deal_id"]})
    plan = mysql.fetch_one("SELECT Status, Cost FROM Relocation_Plan WHERE Plan_ID = :p", {"p": plan_id})
    assert d["Status"] == "Open" and d["Booking_ID"] is None
    assert plan["Status"] == "Approved" and plan["Cost"] == d["Plan_Cost"]

    # option 2: the company moves it with its own driver instead; the open deal is withdrawn
    ex = client.post(f"/api/admin/relocation-plans/{plan_id}/execute", headers=a)
    assert ex.status_code == 200, ex.text
    assert mysql.scalar("SELECT Status FROM Relocation_Deal WHERE Deal_ID = :d", {"d": deal["deal_id"]}) == "Withdrawn"
    assert mysql.scalar("SELECT Branch_ID FROM Vehicle WHERE Vehicle_ID = :v", {"v": db.sedan2}) == db.branch_b


def test_deal_rules(db: Seeded) -> None:
    a = admin()
    pid = client.post("/api/admin/relocation-plans/manual", headers=a,
                      json={"vehicle_id": db.sedan1, "to_branch_id": db.branch_b,
                            "planned_date": str(_tomorrow_ist())}).json()["plan_id"]
    assert client.post(f"/api/admin/relocation-plans/{pid}/offer", headers=a, json={"discount_pct": 5}).status_code == 422
    deal = client.post(f"/api/admin/relocation-plans/{pid}/offer", headers=a, json={"discount_pct": 50}).json()
    w = client.post(f"/api/admin/deals/{deal['deal_id']}/withdraw", headers=a)
    assert w.status_code == 200 and w.json()["status"] == "Withdrawn"
    assert_error(client.post(f"/api/admin/deals/{deal['deal_id']}/withdraw", headers=a), 409, "DEAL_NOT_OPEN")
    assert_error(client.post(f"/api/deals/{deal['deal_id']}/take", headers=customer(db)), 409, "DEAL_NOT_OPEN")
    assert_error(client.post("/api/admin/relocation-plans/manual", headers=a,
                             json={"vehicle_id": db.sedan1, "to_branch_id": db.branch_a,
                                   "planned_date": str(_tomorrow_ist())}), 422, "SAME_BRANCH")
    # a database CHECK guards the price too, whatever program writes the row
    with pytest.raises(Exception, match="ck_deal_price"):  # noqa: B017 - the driver error class varies
        mysql.execute("UPDATE Relocation_Deal SET Deal_Price = Normal_Price + 1 WHERE Deal_ID = :d",
                      {"d": deal["deal_id"]})


# ------------------------------------------------------------------ 2. Smart No
def test_smart_no_suggests_bookable_alternatives(db: Seeded) -> None:
    c = customer(db)
    start = db_now() + timedelta(days=2)
    res = client.post("/api/search", headers=c, json=search_body(db, start, hours=6)).json()["results"]
    pick = next(r for r in res if r["vehicle"]["id"] == db.sedan1)
    # someone else books the same car for an overlapping time before we confirm
    insert_booking(db.customer2, db.sedan1, db.branch_a, db.branch_a, start - timedelta(hours=1),
                   start + timedelta(hours=3))
    r = client.post("/api/bookings", headers=c, json={"quote_ref": pick["quote_ref"], "vehicle_id": db.sedan1})
    assert_error(r, 409, "VEHICLE_OVERLAP")
    alts = r.json()["error"]["alternatives"]
    kinds = {a["kind"] for a in alts}
    assert "similar_car" in kinds and "same_car_new_time" in kinds
    later = next(a for a in alts if a["kind"] == "same_car_new_time")
    assert later["vehicle"]["id"] == db.sedan1 and "later" in later["label"]
    # every suggestion is a real quote: booking it works
    ok = client.post("/api/bookings", headers=c, json={"quote_ref": later["quote_ref"], "vehicle_id": db.sedan1})
    assert ok.status_code == 201, ok.text


# ------------------------------------------------------------------ 3. Reviews -> service requests
def test_review_analyser_finds_parts(db: Seeded) -> None:
    r = client.post("/api/admin/review-analyser", headers=admin(),
                    json={"text": "Great car, no issues with the engine. But the AC was not cooling and seats were dirty"})
    parts = {p["part"]: p["complaint"] for p in r.json()["parts"]}
    assert parts == {"Engine": False, "AC": True, "Interior": True}


@pytest.mark.skipif(not mongo.is_up(), reason="comments live in MongoDB")
def test_two_complaints_open_a_service_request_and_a_service_closes_it(db: Seeded) -> None:
    a = admin()
    past = db_now() - timedelta(days=3)
    for cust, email, text in [(db.customer, "asha@test.in", "The AC was not cooling at all."),
                              (db.customer2, "ravi@test.in", "Nice drive but AC is weak, very hot inside")]:
        _, trip = insert_booking(cust, db.sedan1, db.branch_a, db.branch_a, past, past + timedelta(hours=4),
                                 status="Completed")
        past -= timedelta(days=1)
        h = token("/api/auth/login", email=email, password=CUSTOMER_PASSWORD)
        r = client.post("/api/ratings", headers=h, json={"trip_id": trip, "car_score": 2, "value_score": 3,
                                                         "comment": text})
        assert r.status_code == 201, r.text
        assert any(p["part"] == "AC" and p["complaint"] for p in r.json()["parts_mentioned"])

    items = client.get("/api/admin/service-requests?status=Open", headers=a).json()["items"]
    assert len(items) == 1 and items[0]["part"] == "AC" and items[0]["mentions"] == 2
    assert len(items[0]["evidence"]) == 2
    # logging a service for the car closes the request (sp_log_service)
    s = client.post("/api/admin/maintenance", headers=a, json={"vehicle_id": db.sedan1, "service_type": "AC repair",
                                                              "cost": 1800})
    assert s.status_code == 201, s.text
    assert client.get("/api/admin/service-requests?status=Open", headers=a).json()["items"] == []
    assert mysql.scalar("SELECT Status FROM Service_Request WHERE Request_ID = :r",
                        {"r": items[0]["request_id"]}) == "Done"


def test_expired_forecast_is_refreshed_when_the_page_opens(db: Seeded) -> None:
    today = local_date(now_utc())
    mysql.execute("DELETE FROM Demand_Forecast")
    mysql.execute("INSERT INTO Demand_Forecast (Branch_ID, Vehicle_Class, Forecast_Date, Predicted_Bookings, Generated_At) "
                  "SELECT Branch_ID, 'FourWheeler', :d, 1, UTC_TIMESTAMP() FROM Branch", {"d": today - timedelta(days=14)})
    r = client.get("/api/admin/ml/forecast", headers=admin())
    assert r.status_code == 200, r.text
    assert {f["forecast_date"] for f in r.json()["forecast"]} == {str(today + timedelta(days=i)) for i in range(7)}
