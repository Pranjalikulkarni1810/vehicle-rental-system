"""Shared test fixtures.

All tests run against THROW-AWAY databases (``vehicle_rental_test`` in MySQL
and ``vehicle_rental_logs_test`` in MongoDB), never the real ones. The schema
is rebuilt once per test session from db/*.sql; each test that asks for the
``db`` fixture starts from a small, known set of rows.
"""
from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

os.environ.setdefault("SCHEDULER_ENABLED", "false")

from app.config import settings  # noqa: E402
from app.db import init as db_init  # noqa: E402
from app.db import mongo, mysql  # noqa: E402
from tests import helpers  # noqa: E402

TEST_DB = settings.mysql_test_database
TEST_MONGO = settings.mongo_test_database


@pytest.fixture(scope="session", autouse=True)
def _test_databases(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Rebuild the test schema once and point the whole app at it."""
    from app.ml import registry

    registry.set_models_dir(tmp_path_factory.mktemp("models"))  # empty: tests start without models
    db_init.init_all(TEST_DB, drop=True, with_mongo=False)
    mysql.use_database(TEST_DB)
    mongo.use_database(TEST_MONGO)
    client_db = mongo.get_db()
    if client_db is not None:
        client_db.client.drop_database(TEST_MONGO)
        mongo.ensure_collections()
    yield


@pytest.fixture()
def db() -> helpers.Seeded:
    """Empty all tables, then insert the small fixture data set."""
    helpers.truncate_all()
    mongo.reset_down_timer()
    mdb = mongo.get_db()
    if mdb is not None:
        for name in mongo.INDEXES:
            mdb[name].delete_many({})
    from app.services import policy

    policy.clear_cache()
    return helpers.seed_minimal()
