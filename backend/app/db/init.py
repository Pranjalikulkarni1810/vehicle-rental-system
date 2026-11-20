"""Create the database objects from db/*.sql. Safe to run many times.

Usage:  python -m app.db.init [--database NAME] [--drop]

Why a Python runner and not the ``mysql`` command-line client: it works the
same on Windows, macOS and Linux without installing the MySQL client. It
understands ``DELIMITER $$`` blocks the same way the mysql client does.
"""
from __future__ import annotations

import argparse
import re

import pymysql  # type: ignore[import-untyped]

from app.config import REPO_ROOT, settings
from app.db import mongo

SQL_DIR = REPO_ROOT / "db"
# Order matters: views use the functions, triggers use functions and procedures.
SQL_FILES = ["schema.sql", "seed_policy.sql", "routines.sql", "views.sql", "triggers.sql"]
IGNORABLE_ERRORS = {1061}  # "Duplicate key name": the index already exists on a re-run
TRAILING_COMMENT = re.compile(r"\s--\s.*$")


def split_sql(script: str) -> list[str]:
    """Split a SQL script into statements, honouring DELIMITER lines."""
    statements: list[str] = []
    delimiter = ";"
    buf: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if re.match(r"(?i)^DELIMITER\s+", stripped):
            delimiter = stripped.split()[1]
            continue
        if not buf and (not stripped or stripped.startswith("--")):
            continue  # blank lines and comments between statements
        code = TRAILING_COMMENT.sub("", line).rstrip()
        buf.append(code)
        if code.endswith(delimiter):
            stmt = "\n".join(buf).rstrip()
            statements.append(stmt[: -len(delimiter)].strip())
            buf = []
    if "".join(buf).strip():
        statements.append("\n".join(buf).strip())
    return [s for s in statements if s]


def root_connection(database: str | None = None) -> pymysql.connections.Connection:
    return pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user="root",
        password=settings.mysql_root_password,
        database=database,
        charset="utf8mb4",
        autocommit=True,
        init_command="SET time_zone = '+00:00'",
    )


def create_database(name: str, drop: bool = False) -> None:
    """Create the database and give the app user full rights on it."""
    conn = root_connection()
    try:
        with conn.cursor() as cur:
            if drop:
                cur.execute(f"DROP DATABASE IF EXISTS `{name}`")
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
            cur.execute(
                f"CREATE USER IF NOT EXISTS '{settings.mysql_user}'@'%%' IDENTIFIED BY %s",
                (settings.mysql_password,),
            )
            cur.execute(f"GRANT ALL PRIVILEGES ON `{name}`.* TO '{settings.mysql_user}'@'%'")
    finally:
        conn.close()


def apply_sql_files(database: str, files: list[str] | None = None) -> int:
    """Run each SQL file in order. Returns the number of statements executed."""
    conn = root_connection(database)
    count = 0
    try:
        with conn.cursor() as cur:
            for fname in files or SQL_FILES:
                for stmt in split_sql((SQL_DIR / fname).read_text(encoding="utf-8")):
                    try:
                        cur.execute(stmt)
                        count += 1
                    except pymysql.err.MySQLError as exc:
                        if exc.args and exc.args[0] in IGNORABLE_ERRORS:
                            continue
                        raise RuntimeError(f"{fname}: {exc}\n--- statement ---\n{stmt[:400]}") from exc
    finally:
        conn.close()
    return count


def init_all(database: str | None = None, drop: bool = False, with_mongo: bool = True) -> int:
    name = database or settings.mysql_database
    create_database(name, drop=drop)
    n = apply_sql_files(name)
    if with_mongo:
        mongo.ensure_collections()
    return n


def list_objects(database: str) -> dict[str, list[str]]:
    conn = root_connection(database)
    try:
        with conn.cursor() as cur:
            out: dict[str, list[str]] = {}
            cur.execute(
                "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s ORDER BY 1",
                (database,),
            )
            rows = cur.fetchall()
            out["tables"] = [r[0] for r in rows if r[1] == "BASE TABLE"]
            out["views"] = [r[0] for r in rows if r[1] == "VIEW"]
            cur.execute(
                "SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA=%s "
                "ORDER BY ROUTINE_TYPE, ROUTINE_NAME",
                (database,),
            )
            out["routines"] = [f"{r[1].lower()} {r[0]}" for r in cur.fetchall()]
            cur.execute(
                "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=%s ORDER BY 1",
                (database,),
            )
            out["triggers"] = [r[0] for r in cur.fetchall()]
            return out
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Create or update the database objects from db/*.sql")
    ap.add_argument("--database", default=settings.mysql_database)
    ap.add_argument("--drop", action="store_true", help="drop and recreate the database first")
    args = ap.parse_args()
    n = init_all(args.database, drop=args.drop)
    objs = list_objects(args.database)
    print(f"Applied {n} statements to `{args.database}`.")
    for kind, names in objs.items():
        print(f"  {kind:9s} ({len(names)}): {', '.join(names)}")
    print(f"  mongo    : {'collections and indexes ready' if mongo.is_up() else 'NOT reachable (degraded mode)'}")


if __name__ == "__main__":
    main()
