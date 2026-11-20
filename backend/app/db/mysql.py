"""MySQL access: one SQLAlchemy engine plus tiny helpers around raw SQL.

We deliberately write the important SQL by hand with ``text()`` so that every
query is visible (and explainable in the viva). Parameters are always bound
(``:name``), never pasted into the string, which prevents SQL injection.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from app.config import settings

# MySQL error number used by SIGNAL SQLSTATE '45000' in our procedures/triggers.
SIGNAL_ERRNO = 1644


class DbRuleError(Exception):
    """A business rule refused by the database (e.g. VEHICLE_OVERLAP)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def build_url(database: str | None = None, user: str | None = None, password: str | None = None) -> str:
    return (
        f"mysql+pymysql://{user or settings.mysql_user}:{password or settings.mysql_password}"
        f"@{settings.mysql_host}:{settings.mysql_port}/{database or settings.mysql_database}?charset=utf8mb4"
    )


def _make_engine(database: str | None = None) -> Engine:
    eng = create_engine(build_url(database), pool_pre_ping=True, pool_size=10, max_overflow=30, pool_recycle=1800)

    @event.listens_for(eng, "connect")
    def _utc_session(dbapi_conn: Any, _record: Any) -> None:
        # All timestamps are UTC, even if a local MySQL install uses another zone.
        cur = dbapi_conn.cursor()
        cur.execute("SET time_zone = '+00:00'")
        cur.close()

    return eng


_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _make_engine()
    return _engine


def use_database(database: str) -> None:
    """Point the app at another database (used by the tests)."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = _make_engine(database)


def rule_code(exc: BaseException) -> str | None:
    """Return the SIGNAL message (e.g. 'VEHICLE_OVERLAP') or None for other errors."""
    orig = getattr(exc, "orig", exc)
    args: tuple[Any, ...] = tuple(getattr(orig, "args", ()))
    if len(args) >= 2 and args[0] == SIGNAL_ERRNO:
        return str(args[1])
    return None


@contextmanager
def connect() -> Iterator[Connection]:
    """A connection inside a transaction that commits on success, rolls back on error.

    Database rule errors are re-raised as DbRuleError so callers can map them to HTTP codes.
    """
    try:
        with get_engine().begin() as conn:
            yield conn
    except DBAPIError as exc:
        code = rule_code(exc)
        if code:
            raise DbRuleError(code) from exc
        raise


def fetch_all(sql: str, params: dict[str, Any] | None = None, conn: Connection | None = None) -> list[dict[str, Any]]:
    if conn is not None:
        return [dict(r._mapping) for r in conn.execute(text(sql), params or {})]
    with connect() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), params or {})]


def fetch_one(sql: str, params: dict[str, Any] | None = None, conn: Connection | None = None) -> dict[str, Any] | None:
    rows = fetch_all(sql, params, conn)
    return rows[0] if rows else None


def scalar(sql: str, params: dict[str, Any] | None = None, conn: Connection | None = None) -> Any:
    row = fetch_one(sql, params, conn)
    return None if row is None else next(iter(row.values()))


def execute(sql: str, params: dict[str, Any] | None = None, conn: Connection | None = None) -> int:
    """Run INSERT/UPDATE/DELETE; returns lastrowid for inserts (else rowcount)."""
    if conn is not None:
        res = conn.execute(text(sql), params or {})
        return int(res.lastrowid or res.rowcount or 0)
    with connect() as c:
        res = c.execute(text(sql), params or {})
        return int(res.lastrowid or res.rowcount or 0)


def call_proc(name: str, args: Sequence[Any], out_params: int = 0) -> list[Any]:
    """CALL a stored procedure and return its OUT parameters.

    OUT parameters are passed as MySQL user variables (@out0, @out1, ...) and read
    back with a SELECT on the same connection. The procedure manages its own
    transaction (START TRANSACTION / COMMIT), so we run it on a raw autocommit-style
    connection to avoid nesting transactions.
    """
    params = {f"a{i}": v for i, v in enumerate(args)}
    raw = get_engine().raw_connection()
    try:
        cur = raw.cursor()
        try:
            # The raw PyMySQL cursor uses %(name)s placeholders.
            sql = _to_pyformat(name, len(args), out_params)
            cur.execute(sql, params)
            outs: list[Any] = []
            if out_params:
                cur.execute("SELECT " + ", ".join(f"@out{i}" for i in range(out_params)))
                outs = list(cur.fetchone() or [])
            raw.commit()
            return outs
        finally:
            cur.close()
    except Exception as exc:
        try:
            raw.rollback()
        except Exception:  # connection may already be broken
            pass
        code = rule_code(exc)
        if code:
            raise DbRuleError(code) from exc
        raise
    finally:
        raw.close()


def _to_pyformat(name: str, n_in: int, n_out: int) -> str:
    parts = [f"%(a{i})s" for i in range(n_in)] + [f"@out{i}" for i in range(n_out)]
    return f"CALL {name}({', '.join(parts)})"
