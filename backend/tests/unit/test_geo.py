from __future__ import annotations

import pytest

from app.services.geo import build_matrix, haversine_km, trip_hours


def test_haversine_indiranagar_to_majestic() -> None:
    # about 7.5 km in a straight line
    assert haversine_km(12.9784, 77.6408, 12.9767, 77.5713) == pytest.approx(7.54, abs=0.05)


def test_road_matrix_symmetric_with_factor() -> None:
    m = build_matrix({1: (12.9784, 77.6408), 2: (12.9767, 77.5713), 8: (13.1989, 77.7068)}, 1.30)
    assert m[(1, 1)] == 0
    assert m[(1, 2)] == m[(2, 1)] == pytest.approx(round(7.54 * 1.3, 1), abs=0.1)
    assert m[(2, 8)] > 30  # Majestic to the airport is a long way


def test_trip_hours() -> None:
    assert trip_hours(90, 30) == 3
