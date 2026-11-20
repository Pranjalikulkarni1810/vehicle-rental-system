"""Registration and login for customers and staff."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.exc import IntegrityError

from app.db import mysql
from app.errors import ApiError
from app.schemas.api import AdminLoginIn, LoginIn, RegisterIn
from app.security import CurrentUser, create_token, current_user, hash_password, verify_password
from app.util import ser

router = APIRouter(prefix="/api/auth", tags=["auth"])


def customer_profile(customer_id: int) -> dict[str, Any]:
    row = mysql.fetch_one(
        "SELECT c.Customer_ID AS id, c.Name AS name, c.Email AS email, c.Phone AS phone, c.Licence_No AS licence_no, "
        "c.Licence_Expiry AS licence_expiry, c.Discount_Flag AS discount_flag, c.Created_At AS created_at "
        "FROM Customer c WHERE c.Customer_ID = :c", {"c": customer_id})
    if row is None:
        raise ApiError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")
    row["role"] = "customer"
    row["discount_flag"] = bool(row["discount_flag"])
    return ser(row)


def staff_profile(admin_id: int) -> dict[str, Any]:
    row = mysql.fetch_one(
        "SELECT a.Admin_ID AS id, a.Username AS username, a.Role, a.Branch_ID AS branch_id, b.Branch_Name AS branch_name "
        "FROM Admin_User a LEFT JOIN Branch b ON b.Branch_ID = a.Branch_ID WHERE a.Admin_ID = :a", {"a": admin_id})
    if row is None:
        raise ApiError(404, "STAFF_NOT_FOUND", "Staff account not found.")
    row["role"] = "admin" if row.pop("Role") == "Admin" else "branch_staff"
    return row


@router.post("/register", status_code=201)
def register(body: RegisterIn) -> dict[str, Any]:
    for col, value, code, msg in (("Email", body.email, "EMAIL_TAKEN", "This email is already registered."),
                                  ("Phone", body.phone, "PHONE_TAKEN", "This phone number is already registered."),
                                  ("Licence_No", body.licence_no, "LICENCE_TAKEN", "This licence is already registered.")):
        if mysql.scalar(f"SELECT COUNT(*) FROM Customer WHERE {col} = :v", {"v": value}):
            raise ApiError(409, code, msg)
    try:
        cid = mysql.execute(
            "INSERT INTO Customer (Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry) "
            "VALUES (:n, :p, :e, :h, :l, :x)",
            {"n": body.name.strip(), "p": body.phone, "e": body.email.lower(), "h": hash_password(body.password),
             "l": body.licence_no, "x": body.licence_expiry})
    except IntegrityError as exc:  # a parallel registration won the race
        raise ApiError(409, "ALREADY_REGISTERED", "Email, phone or licence is already registered.") from exc
    return {"token": create_token(cid, "customer"), "user": customer_profile(cid)}


@router.post("/login")
def login(body: LoginIn) -> dict[str, Any]:
    row = mysql.fetch_one("SELECT Customer_ID, Password_Hash FROM Customer WHERE Email = :e", {"e": body.email.lower()})
    if row is None or not verify_password(body.password, row["Password_Hash"]):
        raise ApiError(401, "BAD_CREDENTIALS", "Wrong email or password.")
    cid = int(row["Customer_ID"])
    return {"token": create_token(cid, "customer"), "user": customer_profile(cid)}


@router.post("/admin/login")
def admin_login(body: AdminLoginIn) -> dict[str, Any]:
    row = mysql.fetch_one("SELECT Admin_ID, Password_Hash, Role, Branch_ID FROM Admin_User WHERE Username = :u",
                          {"u": body.username})
    if row is None or not verify_password(body.password, row["Password_Hash"]):
        raise ApiError(401, "BAD_CREDENTIALS", "Wrong username or password.")
    role = "admin" if row["Role"] == "Admin" else "branch_staff"
    token = create_token(int(row["Admin_ID"]), role, row["Branch_ID"])
    return {"token": token, "user": staff_profile(int(row["Admin_ID"]))}


@router.get("/me")
def me(user: CurrentUser = Depends(current_user)) -> dict[str, Any]:
    return customer_profile(user.id) if user.role == "customer" else staff_profile(user.id)
