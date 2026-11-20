"""Small helpers shared by services and routers.

Time rule of the whole project: the database stores NAIVE datetimes that are
always UTC. The API speaks ISO 8601 with a trailing "Z". The UI converts to
Asia/Kolkata for display.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_utc() -> datetime:
    """Current time as naive UTC, without microseconds (MySQL DATETIME has none)."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def to_naive_utc(dt: datetime) -> datetime:
    """Accept an aware or naive datetime; naive values are taken to be UTC already."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def local_date(dt_utc: datetime) -> date:
    """The Bengaluru calendar date of a naive-UTC datetime."""
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(IST).date()


def local_dt(dt_utc: datetime) -> datetime:
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(IST)


def is_weekend_trip(start_utc: datetime) -> bool:
    """Friday evening to Sunday (local time) counts as a weekend trip."""
    loc = local_dt(start_utc)
    return loc.weekday() >= 5 or (loc.weekday() == 4 and loc.hour >= 16)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat() + "Z"


def ser(obj: Any) -> Any:
    """Make query results JSON friendly: datetimes -> ISO 'Z', Decimal -> float."""
    if isinstance(obj, dict):
        return {k: ser(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [ser(v) for v in obj]
    if isinstance(obj, datetime):
        return iso(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, timedelta):
        return obj.total_seconds()
    return obj


def snake(row: dict[str, Any]) -> dict[str, Any]:
    """Turn MySQL column names (Vehicle_ID) into API names (vehicle_id)."""
    return {k.lower(): v for k, v in row.items()}


def page_args(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    return page_size, (page - 1) * page_size
