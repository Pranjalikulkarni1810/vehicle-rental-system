"""Branch management (D5), customer profile update (DFD 1.4) and driver input rules (D20) through the API."""
from __future__ import annotations

from typing import Any

import pytest

from app.db import mysql
from tests.api.test_api import admin, assert_error, client, customer, staff
from tests.helpers import Seeded

NEW_BRANCH = {"branch_name": "Goa Central Branch", "city": "Panaji", "address": "5 MG Road",
              "contact_no": "+91-7000000021", "latitude": 15.4909, "longitude": 73.8278}


# ---------------------------------------------------------------- D5: branches
def test_admin_creates_a_branch_with_default_capacities(db: Seeded) -> None:
    r = client.post("/api/admin/branches", headers=admin(), json=NEW_BRANCH)
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["Branch_Name"], b["City"], b["Address"], b["Contact_No"]) == (
        "Goa Central Branch", "Panaji", "5 MG Road", "+91-7000000021")
    assert (b["Capacity_TwoWheeler"], b["Capacity_FourWheeler"], b["Capacity_Driver"]) == (12, 30, 15)
    assert any(x["id"] == b["Branch_ID"] for x in client.get("/api/branches").json())  # visible to customers


def test_branch_name_and_contact_must_be_unique(db: Seeded) -> None:
    client.post("/api/admin/branches", headers=admin(), json=NEW_BRANCH).raise_for_status()
    assert_error(client.post("/api/admin/branches", headers=admin(), json={**NEW_BRANCH, "contact_no": "080-41111111"}),
                 409, "BRANCH_EXISTS")
    assert_error(client.post("/api/admin/branches", headers=admin(), json={**NEW_BRANCH, "branch_name": "Other"}),
                 409, "CONTACT_TAKEN")


@pytest.mark.parametrize("field,value", [("contact_no", "abc"), ("contact_no", "12"), ("latitude", 95),
                                         ("longitude", -200), ("branch_name", "X"), ("city", ""),
                                         ("capacity_driver", -1)])
def test_invalid_branch_is_refused(db: Seeded, field: str, value: Any) -> None:
    assert_error(client.post("/api/admin/branches", headers=admin(), json={**NEW_BRANCH, field: value}),
                 422, "VALIDATION_ERROR")


def test_admin_edits_name_address_city_and_contact(db: Seeded) -> None:
    r = client.patch(f"/api/admin/branches/{db.branch_b}", headers=admin(),
                     json={"branch_name": "  Majestic   Central ", "address": "1 Station Road", "city": "Bengaluru",
                           "contact_no": "080-42222222"})
    assert r.status_code == 200, r.text
    row = mysql.fetch_one("SELECT * FROM Branch WHERE Branch_ID = :b", {"b": db.branch_b})
    assert row is not None
    assert (row["Branch_Name"], row["Address"], row["Contact_No"]) == ("Majestic Central", "1 Station Road",
                                                                      "080-42222222")


def test_edit_refuses_another_branchs_name_or_contact(db: Seeded) -> None:
    a = mysql.fetch_one("SELECT Branch_Name, Contact_No FROM Branch WHERE Branch_ID = :b", {"b": db.branch_a})
    assert a is not None
    assert_error(client.patch(f"/api/admin/branches/{db.branch_b}", headers=admin(),
                              json={"branch_name": a["Branch_Name"]}), 409, "BRANCH_EXISTS")
    assert_error(client.patch(f"/api/admin/branches/{db.branch_b}", headers=admin(),
                              json={"contact_no": a["Contact_No"]}), 409, "CONTACT_TAKEN")
    # keeping its own values is fine
    assert client.patch(f"/api/admin/branches/{db.branch_a}", headers=admin(),
                        json={"branch_name": a["Branch_Name"]}).status_code == 200


def test_only_admins_manage_branches(db: Seeded) -> None:
    assert_error(client.post("/api/admin/branches", headers=staff(), json=NEW_BRANCH), 403, "FORBIDDEN")
    assert_error(client.patch(f"/api/admin/branches/{db.branch_a}", headers=staff(), json={"city": "X"}),
                 403, "FORBIDDEN")
    assert_error(client.post("/api/admin/branches", headers=customer(db), json=NEW_BRANCH), 403, "FORBIDDEN")
    assert_error(client.post("/api/admin/branches", json=NEW_BRANCH), 401, "NOT_AUTHENTICATED")
    assert_error(client.patch("/api/admin/branches/999999", headers=admin(), json={"city": "Xyz"}),
                 404, "BRANCH_NOT_FOUND")


# ---------------------------------------------------------------- 1.4: profile
def test_customer_updates_name_phone_and_email(db: Seeded) -> None:
    h = customer(db)
    r = client.patch("/api/auth/me", headers=h, json={"name": " Asha  R ", "phone": "98111 22222",
                                                      "email": "Asha.New@Test.in"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["phone"], r.json()["email"]) == ("Asha R", "9811122222", "asha.new@test.in")
    assert client.get("/api/auth/me", headers=h).json()["email"] == "asha.new@test.in"
    # the licence did not change (login with the new email: next test)
    lic =mysql.scalar("SELECT Licence_No FROM Customer WHERE Customer_ID = :c", {"c": db.customer})
    assert lic == "KA0120200001"


def test_profile_change_keeps_login_working(db: Seeded) -> None:
    from tests.helpers import CUSTOMER_PASSWORD

    client.patch("/api/auth/me", headers=customer(db), json={"email": "asha2@test.in"}).raise_for_status()
    assert client.post("/api/auth/login", json={"email": "asha2@test.in", "password": CUSTOMER_PASSWORD}
                       ).status_code == 200


def test_profile_refuses_another_customers_email_or_phone(db: Seeded) -> None:
    h = customer(db)
    assert_error(client.patch("/api/auth/me", headers=h, json={"email": "RAVI@test.in"}), 409, "EMAIL_TAKEN")
    assert_error(client.patch("/api/auth/me", headers=h, json={"phone": "9822222222"}), 409, "PHONE_TAKEN")
    # sending your own current values is not a clash
    assert client.patch("/api/auth/me", headers=h, json={"email": "asha@test.in", "phone": "9811111111"}
                        ).status_code == 200


@pytest.mark.parametrize("body", [{"phone": "12345"}, {"phone": "+919811111111"}, {"email": "not-an-email"},
                                  {"name": "A"}, {"licence_no": "KA0199999999"}, {}])
def test_profile_validation(db: Seeded, body: dict[str, Any]) -> None:
    r = client.patch("/api/auth/me", headers=customer(db), json=body)
    expected = "NOTHING_TO_UPDATE" if body == {} else "VALIDATION_ERROR"
    assert_error(r, 422, expected)


def test_staff_cannot_use_the_customer_profile_endpoint(db: Seeded) -> None:
    assert_error(client.patch("/api/auth/me", headers=staff(), json={"name": "Staff"}), 403, "FORBIDDEN")
    assert_error(client.patch("/api/auth/me", json={"name": "Nobody"}), 401, "NOT_AUTHENTICATED")


# ---------------------------------------------------------------- D20: driver input rules
DRIVER = {"name": "New Driver", "phone": "9876500099", "licence_no": "dl-a-0099", "monthly_salary": 22000}


def test_driver_create_normalises_licence(db: Seeded) -> None:
    r = client.post("/api/admin/drivers", headers=admin(), json={**DRIVER, "branch_id": db.branch_a})
    assert r.status_code == 201, r.text
    assert (r.json()["Licence_No"], r.json()["Phone"]) == ("DL-A-0099", "9876500099")


@pytest.mark.parametrize("field,value", [("phone", "12345"), ("phone", "+919876500099"), ("licence_no", "X1"),
                                         ("licence_no", "KA01_0001")])
def test_driver_create_validates_phone_and_licence(db: Seeded, field: str, value: str) -> None:
    assert_error(client.post("/api/admin/drivers", headers=admin(),
                             json={**DRIVER, "branch_id": db.branch_a, field: value}), 422, "VALIDATION_ERROR")
