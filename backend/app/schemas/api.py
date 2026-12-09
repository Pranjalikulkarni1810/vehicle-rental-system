"""Pydantic models for request bodies. The same rules are repeated in the
frontend (zod) so users see errors before they press a button."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

PHONE_RE = re.compile(r"^[6-9]\d{9}$")       # Indian mobile number
LICENCE_RE = re.compile(r"^[A-Z]{2}[0-9A-Z-]{6,16}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # same pattern in frontend/src/lib/validation.ts
CONTACT_RE = re.compile(r"^\+?[0-9][0-9-]{5,13}$")   # branch phone, e.g. +91-7000000001


def _email(v: str) -> str:
    # A simple pattern instead of pydantic's EmailStr: EmailStr refuses reserved
    # domains such as ".test", which our documented demo account uses.
    v = v.strip().lower()
    if len(v) > 120 or not EMAIL_RE.match(v):
        raise ValueError("Enter a valid email address")
    return v


Email = Annotated[str, AfterValidator(_email)]


def _phone(v: str) -> str:
    v = v.strip().replace(" ", "")
    if not PHONE_RE.match(v):
        raise ValueError("Phone must be a 10-digit Indian mobile number starting with 6-9")
    return v


def _licence(v: str) -> str:
    v = v.strip().upper().replace(" ", "")
    if not LICENCE_RE.match(v):
        raise ValueError("Licence number looks wrong (e.g. KA0120200012345)")
    return v


def _contact(v: str) -> str:
    v = v.strip().replace(" ", "")
    if not CONTACT_RE.match(v):
        raise ValueError("Contact number may hold digits and dashes, optionally starting with +, 6-14 characters")
    return v


def _text(min_len: int, max_len: int) -> Callable[[str], str]:
    """Validator: trim (collapse inner spaces), then require min_len..max_len characters."""
    def check(v: str) -> str:
        v = " ".join(v.split())
        if not min_len <= len(v) <= max_len:
            raise ValueError(f"Must be {min_len}-{max_len} characters")
        return v
    return check


# The same rules are enforced by MySQL CHECK constraints (db/schema.sql); for the customer phone MySQL also
# accepts the dataset form +91 followed by 10 digits.
Phone = Annotated[str, AfterValidator(_phone)]
Licence = Annotated[str, AfterValidator(_licence)]
Contact = Annotated[str, AfterValidator(_contact)]
PersonName = Annotated[str, AfterValidator(_text(2, 80))]
BranchName = Annotated[str, AfterValidator(_text(3, 60))]
City = Annotated[str, AfterValidator(_text(2, 40))]
Street = Annotated[str, AfterValidator(_text(3, 200))]


class RegisterIn(BaseModel):
    name: PersonName
    phone: Phone
    email: Email
    password: str = Field(min_length=8, max_length=72)
    licence_no: Licence
    licence_expiry: date

    @field_validator("password")
    @classmethod
    def password_ok(cls, v: str) -> str:
        if not re.search(r"[A-Za-z]", v) or not re.search(r"\d", v):
            raise ValueError("Password needs at least one letter and one digit")
        return v

    @field_validator("licence_expiry")
    @classmethod
    def expiry_future(cls, v: date) -> date:
        if v <= date.today():
            raise ValueError("Licence must not be expired")
        return v


class ProfilePatchIn(BaseModel):
    """PATCH /api/auth/me: name, phone and email only; the licence number is read-only."""
    model_config = ConfigDict(extra="forbid")  # e.g. licence_no -> 422
    name: PersonName | None = None
    phone: Phone | None = None
    email: Email | None = None


class LoginIn(BaseModel):
    email: Email
    password: str


class AdminLoginIn(BaseModel):
    username: str
    password: str


class SearchIn(BaseModel):
    vehicle_class: Literal["TwoWheeler", "FourWheeler"] | None = None
    vehicle_type: str | None = Field(default=None, max_length=30)  # checked against the Vehicle_Type table
    min_seats: int = Field(default=1, ge=1, le=12)
    pickup_branch_id: int
    drop_branch_id: int
    start: datetime
    end: datetime
    est_km: float = Field(gt=0, le=10000)
    driver_requested: bool = False
    min_price: float | None = Field(default=None, ge=0)
    max_price: float | None = Field(default=None, ge=0)
    sort: Literal["best_value", "price_asc", "price_desc", "rating_desc"] = "best_value"


class RecommendIn(BaseModel):
    pickup_branch_id: int
    start: datetime
    end: datetime
    est_km: float = Field(gt=0, le=10000)
    people: int = Field(default=1, ge=1, le=12)
    luggage: Literal["none", "light", "heavy"] = "light"
    budget: float | None = Field(default=None, gt=0, le=1_000_000)


class BookingIn(BaseModel):
    quote_ref: str = Field(min_length=1)
    vehicle_id: int
    driver_requested: bool = False
    accepted_price: float | None = Field(default=None, description="Send the new price after a PRICE_CHANGED error")


class RatingIn(BaseModel):
    trip_id: int
    car_score: int = Field(ge=1, le=5)
    driver_score: int | None = Field(default=None, ge=1, le=5)
    value_score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)


class StartTripIn(BaseModel):
    odometer: int = Field(ge=0)


class CompleteTripIn(BaseModel):
    end_odometer: int = Field(ge=0)
    drop_branch_id: int


class VehicleCreateIn(BaseModel):
    reg_no: str = Field(min_length=6, max_length=12)
    type: str = Field(min_length=1, max_length=30)  # must exist in Vehicle_Type (seats come from there)
    fuel_type: Literal["Petrol", "Diesel", "CNG", "Electric"]
    year_mfg: int = Field(ge=2000, le=2100)
    mileage_km: int = Field(ge=0)
    per_km_price_basic: float | None = Field(default=None, gt=0)
    vehicle_condition: Literal["Excellent", "Good", "Fair", "Poor"] = "Good"
    branch_id: int


class VehiclePatchIn(BaseModel):
    status: Literal["Available", "Maintenance", "Retired"] | None = None
    vehicle_condition: Literal["Excellent", "Good", "Fair", "Poor"] | None = None
    per_km_price_basic: float | None = Field(default=None, gt=0)
    branch_id: int | None = None


class DriverCreateIn(BaseModel):
    name: PersonName
    phone: Phone
    licence_no: Licence
    monthly_salary: float = Field(gt=0)
    branch_id: int


class DriverPatchIn(BaseModel):
    status: Literal["Active", "Suspended", "Terminated"] | None = None
    availability: Literal["Available", "OnTrip", "OffDuty"] | None = None
    monthly_salary: float | None = Field(default=None, gt=0)
    priority_weight: float | None = Field(default=None, ge=0, le=2)


class BranchCreateIn(BaseModel):
    branch_name: BranchName
    city: City
    address: Street  # street part only; the city is in `city`
    contact_no: Contact
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capacity_twowheeler: int = Field(default=12, ge=0)
    capacity_fourwheeler: int = Field(default=30, ge=0)
    capacity_driver: int = Field(default=15, ge=0)


class BranchPatchIn(BaseModel):
    branch_name: BranchName | None = None
    city: City | None = None
    address: Street | None = None
    contact_no: Contact | None = None
    capacity_twowheeler: int | None = Field(default=None, ge=0)
    capacity_fourwheeler: int | None = Field(default=None, ge=0)
    capacity_driver: int | None = Field(default=None, ge=0)


class ServiceIn(BaseModel):
    vehicle_id: int
    service_type: str = Field(min_length=2, max_length=30)
    cost: float = Field(ge=0)
    odometer: int | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=200)


class FlagPatchIn(BaseModel):
    status: Literal["Resolved", "Dismissed"]


class GenerateIn(BaseModel):
    days: int | None = Field(default=None, ge=1, le=7)
