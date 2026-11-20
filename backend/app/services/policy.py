"""Business constants from the MySQL Policy table.

Code never hard-codes a business number; it asks this module. Values are
cached for 60 seconds so we do not hit the database on every price quote.
"""
from __future__ import annotations

import json
import time
from typing import Any

from app.db import mysql

_CACHE_SECONDS = 60
_cache: dict[str, str] = {}
_loaded_at: float = 0.0


def clear_cache() -> None:
    global _loaded_at
    _cache.clear()
    _loaded_at = 0.0


def _all() -> dict[str, str]:
    global _loaded_at
    if not _cache or time.monotonic() - _loaded_at > _CACHE_SECONDS:
        rows = mysql.fetch_all("SELECT Policy_Key, Policy_Value FROM Policy")
        _cache.clear()
        _cache.update({r["Policy_Key"]: r["Policy_Value"] for r in rows})
        _loaded_at = time.monotonic()
    return _cache


def get_raw(key: str) -> str:
    values = _all()
    if key not in values:
        raise KeyError(f"Policy key {key} is missing; run python -m app.db.init")
    return values[key]


def num(key: str) -> float:
    return float(get_raw(key))


def integer(key: str) -> int:
    return int(float(get_raw(key)))


def loyalty_tiers() -> list[tuple[int, float]]:
    """[(completed trips, discount), ...] sorted by threshold."""
    tiers: list[Any] = json.loads(get_raw("LOYALTY_TIERS"))
    return sorted((int(t), float(d)) for t, d in tiers)


def loyalty_rate(previous_trips: int) -> float:
    """Same rule as the SQL function fn_loyalty_discount (a test keeps them in sync)."""
    rate = 0.0
    for threshold, discount in loyalty_tiers():
        if previous_trips >= threshold:
            rate = max(rate, discount)
    return rate


def next_tier(previous_trips: int) -> tuple[int, float] | None:
    """The next loyalty tier the customer has not reached yet, or None."""
    for threshold, discount in loyalty_tiers():
        if previous_trips < threshold:
            return threshold, discount
    return None


def all_policies() -> list[dict[str, Any]]:
    return mysql.fetch_all("SELECT Policy_Key, Policy_Value, Description FROM Policy ORDER BY Policy_Key")
