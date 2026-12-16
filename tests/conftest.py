"""Database tests run against a separate database, never the one the pipeline writes to.

TEST_DATABASE_URL (default: database `quake_test` on the docker compose server) is created if missing.
Tests that need it are skipped when Postgres is not running.
"""

import os

import psycopg
import pytest
from psycopg import sql

from quake import raw

APP_DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake_test")


@pytest.fixture(scope="session")
def test_db_url():
    if TEST_DATABASE_URL == APP_DATABASE_URL:
        pytest.exit("TEST_DATABASE_URL must not point at the pipeline's database", returncode=2)
    try:
        admin = psycopg.connect(APP_DATABASE_URL.rsplit("/", 1)[0] + "/postgres", autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    name = TEST_DATABASE_URL.rsplit("/", 1)[1]
    with admin:
        if not admin.execute("select 1 from pg_database where datname = %s", [name]).fetchone():
            admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        raw.ensure_schema(conn)  # committed once, so a rollback inside a test never drops the tables
    return TEST_DATABASE_URL


def empty_tables(conn):
    conn.execute("truncate raw.usgs_events, raw.bmkg_events, raw.ingest_state, raw.provinces, raw.countries")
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
