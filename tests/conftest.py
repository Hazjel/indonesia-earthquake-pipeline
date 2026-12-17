"""Database tests run against a separate database, never the one the pipeline writes to.

TEST_DATABASE_URL (default: database `quake_test` on the docker compose server) is created if missing.
Its database name must end in `_test`, and every wipe first checks, on the open connection, that it
really is connected to that database. Comparing URLs alone is not enough: `localhost` and `127.0.0.1`
reach the same server. Tests that need Postgres are skipped when it is not running.
"""

import os

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from quake import raw

APP_DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake_test")
TEST_DB_NAME = conninfo_to_dict(TEST_DATABASE_URL).get("dbname", "")


@pytest.fixture(scope="session")
def test_db_url():
    app_db_name = conninfo_to_dict(APP_DATABASE_URL).get("dbname")
    # Both names must be explicit: without one, libpq falls back to PGDATABASE or the user name, and the
    # "app" and "test" URLs could silently mean the same database.
    if not app_db_name or not TEST_DB_NAME.endswith("_test") or TEST_DB_NAME == app_db_name:
        pytest.exit("DATABASE_URL and TEST_DATABASE_URL need explicit, different database names; "
                    "the test one must end in _test", returncode=2)
    try:
        admin = psycopg.connect(make_conninfo(TEST_DATABASE_URL, dbname="postgres"), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        if os.environ.get("CI"):  # set by GitHub Actions: a missing database must fail the job, not skip tests
            pytest.exit("Postgres not reachable in CI", returncode=3)
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    with admin:
        if not admin.execute("select 1 from pg_database where datname = %s", [TEST_DB_NAME]).fetchone():
            admin.execute(sql.SQL("create database {}").format(sql.Identifier(TEST_DB_NAME)))
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        raw.ensure_schema(conn)  # committed once, so a rollback inside a test never drops the tables
    return TEST_DATABASE_URL


def empty_tables(conn):
    connected_to = conn.execute("select current_database()").fetchone()[0]
    if connected_to != TEST_DB_NAME:
        raise RuntimeError(f"refusing to wipe tables in {connected_to!r}: not the test database")
    conn.execute("truncate raw.usgs_events, raw.bmkg_events, raw.inatews_events, raw.ingest_state, "
                 "raw.provinces, raw.countries")
    conn.commit()


@pytest.fixture
def conn(test_db_url):
    """A connection to the empty test database. Whatever a test commits is wiped afterwards."""
    c = psycopg.connect(test_db_url)
    empty_tables(c)
    yield c
    c.rollback()
    empty_tables(c)
    c.close()
