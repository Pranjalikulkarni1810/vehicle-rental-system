"""Distances between branches.

Road distance = straight-line (haversine) distance x ROAD_DISTANCE_FACTOR,
because roads are never straight. The 8x8 matrix is cached.
"""
from __future__ import annotations

import math
from functools import lru_cache

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points on Earth, in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def road_km_between(a: tuple[float, float], b: tuple[float, float], factor: float) -> float:
    return round(haversine_km(a[0], a[1], b[0], b[1]) * factor, 1)


def build_matrix(coords: dict[int, tuple[float, float]], factor: float) -> dict[tuple[int, int], float]:
    return {(i, j): (0.0 if i == j else road_km_between(coords[i], coords[j], factor))
            for i in coords for j in coords}


@lru_cache(maxsize=1)
def _db_matrix() -> dict[tuple[int, int], float]:
    from app.db import mysql
    from app.services import policy

    rows = mysql.fetch_all("SELECT Branch_ID, Latitude, Longitude FROM Branch")
    coords = {int(r["Branch_ID"]): (float(r["Latitude"]), float(r["Longitude"])) for r in rows}
    return build_matrix(coords, policy.num("ROAD_DISTANCE_FACTOR"))


def clear_cache() -> None:
    _db_matrix.cache_clear()


def road_km(from_branch: int, to_branch: int) -> float:
    """Road distance between two branches (0 for the same branch)."""
    if from_branch == to_branch:
        return 0.0
    matrix = _db_matrix()
    if (from_branch, to_branch) not in matrix:  # branch added since the cache was built
        clear_cache()
        matrix = _db_matrix()
    return matrix[(from_branch, to_branch)]


def trip_hours(km: float, avg_speed_kmph: float) -> float:
    return km / avg_speed_kmph
