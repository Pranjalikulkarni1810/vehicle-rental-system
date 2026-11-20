"""Audit trail in MongoDB: who changed what, with the values before and after.

Audit writes are best effort: if MongoDB is down the business action still
succeeds (MySQL is the source of truth) and a warning is logged.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.db import mongo
from app.util import ser


def log(action: str, entity: str, entity_id: Any, before: Any = None, after: Any = None,
        actor_type: str = "system", actor_id: int | None = None) -> None:
    mongo.safe_insert("audit_log", {
        "actor_type": actor_type, "actor_id": actor_id, "action": action, "entity": entity,
        "entity_id": entity_id, "before": ser(before), "after": ser(after), "ts": datetime.now(timezone.utc),
    })


def recent(entity: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    db = mongo.get_db()
    if db is None:
        return []
    query = {"entity": entity} if entity else {}
    docs = db.audit_log.find(query, {"_id": 0}).sort("ts", -1).limit(limit)
    return [ser(d) for d in docs]
