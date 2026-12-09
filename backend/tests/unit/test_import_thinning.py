"""The importer thins the dataset's future reservations so searches find free cars."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.seed.import_dataset import thin_future


def booking(i: int, start: datetime, hours: int, status: str = "Reserved") -> dict:  # type: ignore[type-arg]
    return {"Booking_ID": i, "Start_Date": start, "End_Date": start + timedelta(hours=hours),
            "Status": status, "Payment_Status": "Pending"}


def booked_share(rows: list[dict], vehicles: int, days: int) -> float:  # type: ignore[type-arg]
    hours = sum((b["End_Date"] - b["Start_Date"]).total_seconds() / 3600 for b in rows if b["Status"] == "Reserved")
    return hours / (vehicles * days * 24)


def test_future_month_is_thinned_to_the_share() -> None:
    now = datetime(2026, 12, 1)
    # 10 cars, December fully booked in 24-hour bookings (31 per car)
    rows = [booking(c * 100 + d, datetime(2026, 12, 1) + timedelta(days=d), 24) for c in range(10) for d in range(31)]
    cancelled = thin_future(rows, now, n_vehicles=10, share=0.35)
    assert booked_share(rows, 10, 31) <= 0.35
    assert booked_share(rows, 10, 31) > 0.30  # cancels only what it must
    assert cancelled == sum(b["Status"] == "Cancelled" for b in rows)
    assert all(b["Payment_Status"] == "Refunded" for b in rows if b["Status"] == "Cancelled")


def test_past_completed_and_quiet_months_are_left_alone() -> None:
    now = datetime(2026, 12, 1)
    rows = [booking(1, datetime(2026, 11, 5), 24), booking(2, datetime(2026, 12, 5), 48, "Completed"),
            booking(3, datetime(2027, 1, 5), 24)]
    assert thin_future(rows, now, n_vehicles=10, share=0.35) == 0
    assert [b["Status"] for b in rows] == ["Reserved", "Completed", "Reserved"]


def test_same_result_every_time() -> None:
    now = datetime(2026, 12, 1)
    make = lambda: [booking(i, now + timedelta(hours=i), 24) for i in range(300)]  # noqa: E731
    a, b = make(), make()
    thin_future(a, now, 5)
    thin_future(b, now, 5)
    assert [x["Status"] for x in a] == [x["Status"] for x in b]
