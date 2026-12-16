"""Landing is tested on disk. Loading needs Postgres (`docker compose up -d db`); skipped without it.

DB tests run inside one transaction that is rolled back, so they never change your data.
"""

import json
import os
from pathlib import Path

import psycopg
import pytest

from quake import raw

FIXTURES = Path(__file__).parent / "fixtures"
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")


def test_land_same_content_once(tmp_path):
    body = (FIXTURES / "bmkg_gempaterkini.json").read_bytes()
    first = raw.land(tmp_path, "bmkg", "gempaterkini", body)
    second = raw.land(tmp_path, "bmkg", "gempaterkini", body)
    assert first == second
    assert first.read_bytes() == body  # stored byte-for-byte
    assert len(list(tmp_path.rglob("*.json"))) == 1

    raw.land(tmp_path, "bmkg", "gempaterkini", body + b"\n")
    assert len(list(tmp_path.rglob("*.json"))) == 2


@pytest.fixture
def conn():
    try:
        c = psycopg.connect(DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    raw.ensure_schema(c)
    yield c
    c.rollback()
    c.close()


def count(conn, table):
    return conn.execute(f"select count(*) from {table}").fetchone()[0]


@pytest.mark.parametrize(
    ("source", "name", "fixture", "table"),
    [
        ("bmkg", "gempaterkini", "bmkg_gempaterkini.json", "raw.bmkg_events"),
        ("bmkg", "gempadirasakan", "bmkg_gempadirasakan.json", "raw.bmkg_events"),
        ("bmkg", "autogempa", "bmkg_autogempa.json", "raw.bmkg_events"),
        ("usgs", "sample", "usgs_sample.json", "raw.usgs_events"),
    ],
)
def test_loading_twice_adds_no_duplicates(conn, tmp_path, source, name, fixture, table):
    path = raw.land(tmp_path, source, name, (FIXTURES / fixture).read_bytes())
    raw.load_file(conn, path)
    after_first = count(conn, table)
    n, new = raw.load_file(conn, path)
    assert n > 0
    assert new == 0
    assert count(conn, table) == after_first


def test_usgs_revision_is_upserted_and_older_versions_are_ignored(conn, tmp_path):
    doc = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))
    raw.load_file(conn, raw.land(tmp_path, "usgs", "v1", json.dumps(doc).encode()))
    before = count(conn, "raw.usgs_events")
    event = doc["features"][0]
    event_id, mag, updated = event["id"], event["properties"]["mag"], event["properties"]["updated"]

    def magnitude():
        return conn.execute("select magnitude from raw.usgs_events where event_id = %s", [event_id]).fetchone()[0]

    # USGS revises the magnitude and bumps `updated` -> row is updated in place
    # (`updated` far in the future so the test also holds on a DB that already has newer real data)
    event["properties"].update(mag=mag + 0.3, updated=4_102_444_800_000)  # 2100-01-01
    _, new = raw.load_file(conn, raw.land(tmp_path, "usgs", "v2", json.dumps(doc).encode()))
    assert new == 0
    assert count(conn, "raw.usgs_events") == before
    assert magnitude() == pytest.approx(mag + 0.3)

    # Replaying an older file must not undo the revision
    event["properties"].update(mag=mag - 1, updated=updated - 60_000)
    raw.load_file(conn, raw.land(tmp_path, "usgs", "v0", json.dumps(doc).encode()))
    assert magnitude() == pytest.approx(mag + 0.3)
