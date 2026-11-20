"""MongoDB access for the flexible, append-only data.

MySQL is the source of truth. If MongoDB is down the app keeps working:
``get_db()`` returns None and callers skip the Mongo part (degraded mode).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from pymongo import ASCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import settings

log = logging.getLogger(__name__)

# collection name -> list of (index keys, options)
INDEXES: dict[str, list[tuple[list[tuple[str, int]], dict[str, Any]]]] = {
    "rating_comments": [
        ([("vehicle_id", ASCENDING)], {}),
        ([("driver_id", ASCENDING)], {}),
        ([("rating_id", ASCENDING)], {"unique": True}),
    ],
    "quote_events": [
        ([("created_at", ASCENDING)], {}),
        ([("vehicle_id", ASCENDING)], {}),
        ([("converted", ASCENDING)], {}),
    ],
    "lost_demand": [([("branch_id", ASCENDING), ("requested_start", ASCENDING)], {})],
    "audit_log": [([("ts", ASCENDING)], {}), ([("entity", ASCENDING)], {})],
    "ml_run_logs": [([("model", ASCENDING), ("started_at", ASCENDING)], {})],
}

_client: MongoClient | None = None
_db_name: str = settings.mongo_database
_down_until: float = 0.0  # after a failure, do not retry for a few seconds


def use_database(name: str) -> None:
    """Point the app at another Mongo database (used by the tests)."""
    global _db_name
    _db_name = name


def current_name() -> str:
    return _db_name


def _client_or_none() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(
            host=settings.mongo_host,
            port=settings.mongo_port,
            serverSelectionTimeoutMS=settings.mongo_timeout_ms,
            connectTimeoutMS=settings.mongo_timeout_ms,
            tz_aware=True,
        )
    return _client


def get_db() -> Database | None:
    """Return the Mongo database, or None if Mongo is unreachable right now."""
    global _down_until
    if time.monotonic() < _down_until:
        return None
    try:
        client = _client_or_none()
        client.admin.command("ping")
        return client[_db_name]
    except PyMongoError as exc:
        log.warning("MongoDB unavailable (%s); continuing in degraded mode", exc.__class__.__name__)
        _down_until = time.monotonic() + 10
        return None


def reset_down_timer() -> None:
    global _down_until
    _down_until = 0.0


def is_up() -> bool:
    return get_db() is not None


def ensure_collections() -> bool:
    """Create collections and indexes (idempotent). Returns False if Mongo is down."""
    db = get_db()
    if db is None:
        return False
    existing = set(db.list_collection_names())
    for name, indexes in INDEXES.items():
        if name not in existing:
            db.create_collection(name)
        for keys, opts in indexes:
            db[name].create_index(keys, **opts)
    return True


def safe_insert(collection: str, doc: dict[str, Any]) -> str | None:
    """Insert a document; return its id as a string, or None if Mongo failed."""
    db = get_db()
    if db is None:
        return None
    try:
        return str(db[collection].insert_one(doc).inserted_id)
    except PyMongoError as exc:
        log.warning("Mongo insert into %s failed: %s", collection, exc)
        return None
