"""One error shape for the whole API: {"error": {"code": ..., "message": ...}}."""
from __future__ import annotations

from typing import Any

# Database rule codes (from SIGNAL in procedures/triggers) -> (HTTP status, plain English).
DB_ERRORS: dict[str, tuple[int, str]] = {
    "VEHICLE_OVERLAP": (409, "This vehicle was just booked by someone else for an overlapping time."),
    "VEHICLE_NOT_AVAILABLE": (409, "This vehicle is not available for booking."),
    "VEHICLE_NOT_AT_PICKUP": (409, "This vehicle will not be at the pickup branch at that time."),
    "VEHICLE_RETIRED": (409, "A retired vehicle cannot be brought back into service."),
    "VEHICLE_NOT_AT_SOURCE": (409, "The vehicle is no longer at the source branch."),
    "VEHICLE_HAS_BOOKINGS": (409, "The vehicle has bookings around the planned date, so it cannot be moved."),
    "VEHICLE_NOT_FOUND": (404, "Vehicle not found."),
    "DRIVER_NOT_ACTIVE": (409, "The driver is not active."),
    "DRIVER_OVERLAP": (409, "The driver already has a trip at that time."),
    "DRIVER_MONTH_LIMIT": (409, "The driver has reached the monthly trip limit."),
    "DRIVER_HOURS_LIMIT": (409, "The driver has reached the monthly working-hours limit."),
    "DRIVER_NOT_AT_PICKUP": (409, "The driver will not be at the pickup branch at that time."),
    "DRIVER_REQUIRED": (422, "A driver was requested but none was given."),
    "DRIVER_NOT_REQUESTED": (422, "A driver was given but not requested."),
    "DRIVER_NOT_AVAILABLE": (409, "The driver is not available at the source branch."),
    "DRIVER_HAS_TRIPS": (409, "The driver has trips around the planned date, so they cannot be moved."),
    "LICENCE_EXPIRED": (422, "Your driving licence expires before the end of this trip."),
    "START_IN_PAST": (422, "The start time is in the past."),
    "SERVICE_DUE": (422, "This vehicle is due for service before this trip can finish."),
    "CUSTOMER_NOT_FOUND": (404, "Customer not found."),
    "TRIP_NOT_FOUND": (404, "Trip not found."),
    "TRIP_NOT_SCHEDULED": (409, "This trip is not waiting to start."),
    "TRIP_NOT_IN_PROGRESS": (409, "This trip is not in progress."),
    "TOO_EARLY_TO_START": (409, "A trip can be started at most 2 hours before its booked start."),
    "ODOMETER_MISMATCH": (422, "The odometer reading does not match our records (tolerance 5 km)."),
    "ODOMETER_INVALID": (422, "The odometer reading is lower than the previous reading."),
    "STAFF_NOT_FOUND": (404, "Staff account not found."),
    "WRONG_BRANCH": (403, "You can only manage bookings of your own branch."),
    "BRANCH_NOT_FOUND": (404, "Branch not found."),
    "BOOKING_NOT_FOUND": (404, "Booking not found."),
    "NOT_OWNER": (403, "This booking belongs to another customer."),
    "NOT_CANCELLABLE": (409, "Only reserved bookings can be cancelled."),
    "RETURN_ALREADY_REQUESTED": (409, "You have already told us this vehicle is returned."),
    "RATING_NOT_ALLOWED": (409, "You can only rate your own completed trips, once."),
    "PLAN_NOT_FOUND": (404, "Relocation plan not found."),
    "PLAN_NOT_APPROVED": (409, "Only approved plans can be executed."),
    "DEAL_NOT_FOUND": (404, "This deal does not exist."),
    "DEAL_NOT_OPEN": (409, "Sorry, this deal has just been taken or withdrawn."),
    "RETURN_NOT_DUE": (409, "This car is lent to the other branch until its planned return date; execute the return on that day."),
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}

    def body(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        err.update(self.extra)
        return {"error": err}


def from_db_code(code: str) -> ApiError:
    status, message = DB_ERRORS.get(code, (409, code.replace("_", " ").capitalize()))
    return ApiError(status, code, message)
