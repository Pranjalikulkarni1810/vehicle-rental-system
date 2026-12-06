"""UNIQUE and CHECK constraints added for the report's candidate keys and the "third validation layer"
(docs/REPORT_GAP.md A9, E3, D20), tested straight against MySQL without the API in front."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError

from app.db import mysql
from tests.helpers import Seeded, add_customer, db_now, insert_booking

CHECK_VIOLATED, DUPLICATE_KEY = 3819, 1062


def mysql_errno(exc: pytest.ExceptionInfo[DBAPIError]) -> int:
    return int(exc.value.orig.args[0])  # type: ignore[union-attr]


def rated_trip(db: Seeded, vehicle: int, days_ago: int, comment_ref: str | None) -> int:
    """A completed past trip of db.customer, rated with the given Comment_Ref; returns the Rating_ID."""
    start = db_now() - timedelta(days=days_ago)
    _, trip = insert_booking(db.customer, vehicle, db.branch_a, db.branch_a, start, start + timedelta(hours=5),
                             status="Completed")
    return mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score, Comment_Ref) "
                         "VALUES (:t, :c, 4, 4, :r)", {"t": trip, "c": db.customer, "r": comment_ref})


def refused(sql: str, params: dict[str, Any], errno: int) -> None:
    with pytest.raises(DBAPIError) as exc:
        mysql.execute(sql, params)
    assert mysql_errno(exc) == errno, exc.value


# ---------------------------------------------------------------- A9: candidate keys
def test_branch_contact_is_unique(db: Seeded) -> None:
    contact = mysql.scalar("SELECT Contact_No FROM Branch WHERE Branch_ID = :b", {"b": db.branch_a})
    refused("UPDATE Branch SET Contact_No = :c WHERE Branch_ID = :b", {"c": contact, "b": db.branch_b}, DUPLICATE_KEY)


def test_rating_comment_ref_is_unique_but_null_is_repeatable(db: Seeded) -> None:
    rated_trip(db, db.sedan1, 10, "65a000000000000000000001")
    with pytest.raises(DBAPIError) as exc:
        rated_trip(db, db.sedan2, 10, "65a000000000000000000001")
    assert mysql_errno(exc) == DUPLICATE_KEY
    rated_trip(db, db.sedan1, 20, None)  # NULLs never clash
    rated_trip(db, db.sedan2, 20, None)


# ---------------------------------------------------------------- E3: customer formats
@pytest.mark.parametrize("email", ["not-an-email", "a@b", "a b@c.in", "@c.in"])
def test_customer_email_format_is_checked(db: Seeded, email: str) -> None:
    refused("UPDATE Customer SET Email = :e WHERE Customer_ID = :c", {"e": email, "c": db.customer}, CHECK_VIOLATED)


@pytest.mark.parametrize("licence", ["K1234567", "ka0120200001", "KA01", "KA01_2020_0001"])
def test_customer_licence_format_is_checked(db: Seeded, licence: str) -> None:
    refused("UPDATE Customer SET Licence_No = :l WHERE Customer_ID = :c", {"l": licence, "c": db.customer},
            CHECK_VIOLATED)


def test_valid_customer_formats_pass(db: Seeded) -> None:
    # dataset style (+91 phone, DL-.. licence) and API style both pass
    add_customer("Dataset Style", "customer9@example.com", "+919184935163", "DL-45-356787-00001", date(2032, 1, 1))
    add_customer("Api Style", "api@rental.test", "9876543210", "KA0120230001234", date(2032, 1, 1))


@pytest.mark.parametrize("phone", ["+919811111111", "+910123456789", "9811111111", "6000000000"])
def test_customer_phone_accepts_both_forms(db: Seeded, phone: str) -> None:
    """Dataset form (+91 followed by 10 digits) and API form (10 digits starting with 6-9) - REPORT_GAP E3b."""
    mysql.execute("UPDATE Customer SET Phone = :p WHERE Customer_ID = :c", {"p": phone, "c": db.customer})


@pytest.mark.parametrize("phone", ["5811111111", "981111111", "98111111111", "+91981111111", "+9198111111111",
                                   "919811111111", "+44 9811111111", "98111-11111", "+91-9811111111"])
def test_customer_phone_format_is_checked(db: Seeded, phone: str) -> None:
    refused("UPDATE Customer SET Phone = :p WHERE Customer_ID = :c", {"p": phone, "c": db.customer}, CHECK_VIOLATED)


# ---------------------------------------------------------------- D20: driver formats
@pytest.mark.parametrize("phone", ["12345", "5876543210", "98765432101", "+919876543210"])
def test_driver_phone_format_is_checked(db: Seeded, phone: str) -> None:
    refused("UPDATE Driver SET Phone = :p WHERE Driver_ID = :d", {"p": phone, "d": db.driver1}, CHECK_VIOLATED)


def test_driver_phone_may_be_null(db: Seeded) -> None:
    mysql.execute("UPDATE Driver SET Phone = NULL WHERE Driver_ID = :d", {"d": db.driver1})


@pytest.mark.parametrize("licence", ["D1234567", "drv-931896-0001", "DL-1"])
def test_driver_licence_format_is_checked(db: Seeded, licence: str) -> None:
    refused("UPDATE Driver SET Licence_No = :l WHERE Driver_ID = :d", {"l": licence, "d": db.driver1}, CHECK_VIOLATED)


def test_dataset_driver_licence_passes(db: Seeded) -> None:
    mysql.execute("UPDATE Driver SET Licence_No = 'DRV-931896-0001' WHERE Driver_ID = :d", {"d": db.driver1})
