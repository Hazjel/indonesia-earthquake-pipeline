"""Landing is tested on disk. Loading needs Postgres (`docker compose up -d db`); skipped without it.

DB tests run inside one transaction that is rolled back, so they never change your data.
Their fixtures get test-only keys (USGS ids "test-...", BMKG year 1999), so a first load is a real insert
even on a database that already holds the real events.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from quake import raw

FIXTURES = Path(__file__).parent / "fixtures"
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")
T0 = datetime(2026, 12, 16, 10, 0, 0, tzinfo=UTC)


def test_land_same_content_once_and_in_time_order(tmp_path):
    body = (FIXTURES / "bmkg_gempaterkini.json").read_bytes()
    first = raw.land(tmp_path, "bmkg", "gempaterkini", body, now=T0)
    again = raw.land(tmp_path, "bmkg", "gempaterkini", body, now=T0.replace(minute=10))
    assert again == first  # same content, same day: the first file is reused
    assert first.read_bytes() == body  # stored byte-for-byte
    assert first.name.startswith("100000_gempaterkini_")

    changed = raw.land(tmp_path, "bmkg", "gempaterkini", body + b"\n", now=T0.replace(minute=20))
    assert changed.name.startswith("102000_")
    assert sorted(tmp_path.rglob("*.json")) == [first, changed]  # sorted == fetch order
    assert not list(tmp_path.rglob("*.tmp"))  # temp file was renamed away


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


def usgs_doc():
    doc = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))
    for f in doc["features"]:
        f["id"] = "test-" + f["id"]
    return doc


def bmkg_doc(feed):
    doc = json.loads((FIXTURES / f"bmkg_{feed}.json").read_text(encoding="utf-8"))
    gempa = doc["Infogempa"]["gempa"]
    for item in gempa if isinstance(gempa, list) else [gempa]:
        item["DateTime"] = "1999" + item["DateTime"][4:]
    return doc


def value(conn, sql, key):
    return conn.execute(sql, [key]).fetchone()[0]


@pytest.mark.parametrize(
    ("source", "name", "make_doc"),
    [
        ("bmkg", "gempaterkini", lambda: bmkg_doc("gempaterkini")),
        ("bmkg", "gempadirasakan", lambda: bmkg_doc("gempadirasakan")),
        ("bmkg", "autogempa", lambda: bmkg_doc("autogempa")),
        ("usgs", "sample", usgs_doc),
    ],
)
def test_loading_twice_adds_no_duplicates(conn, tmp_path, source, name, make_doc):
    path = raw.land(tmp_path, source, name, json.dumps(make_doc()).encode())
    n, new = raw.load_file(conn, path)
    assert n > 0 and new == n  # first load inserts every row
    assert raw.load_file(conn, path) == (n, 0)  # second load inserts nothing


def test_usgs_revision_is_upserted_and_older_versions_are_ignored(conn, tmp_path):
    doc = usgs_doc()
    raw.load_file(conn, raw.land(tmp_path, "usgs", "v1", json.dumps(doc).encode()))
    event = doc["features"][0]
    mag, updated = event["properties"]["mag"], event["properties"]["updated"]
    sql = "select magnitude from raw.usgs_events where event_id = %s"

    # USGS revises the magnitude and bumps `updated` -> the row is updated in place
    event["properties"].update(mag=mag + 0.3, updated=updated + 60_000)
    assert raw.load_file(conn, raw.land(tmp_path, "usgs", "v2", json.dumps(doc).encode()))[1] == 0
    assert value(conn, sql, event["id"]) == pytest.approx(mag + 0.3)

    # Replaying an older file must not undo the revision
    event["properties"].update(mag=mag - 1, updated=updated - 60_000)
    raw.load_file(conn, raw.land(tmp_path, "usgs", "v0", json.dumps(doc).encode()))
    assert value(conn, sql, event["id"]) == pytest.approx(mag + 0.3)


def test_bmkg_replay_keeps_the_latest_snapshot(conn, tmp_path):
    # BMKG revises a magnitude between two snapshots on the same day. Replaying the landed files in
    # sorted order (what `quake reload` does) must end with the later value, whatever the content hashes.
    old, new = bmkg_doc("autogempa"), bmkg_doc("autogempa")
    new["Infogempa"]["gempa"]["Magnitude"] = "4.1"
    raw.land(tmp_path, "bmkg", "autogempa", json.dumps(old).encode(), now=T0)
    raw.land(tmp_path, "bmkg", "autogempa", json.dumps(new).encode(), now=T0.replace(minute=10))
    for path in sorted(tmp_path.glob("*/*/*.json")):
        raw.load_file(conn, path)
    key = old["Infogempa"]["gempa"]["DateTime"]
    sql = "select magnitude from raw.bmkg_events where feed = 'autogempa' and event_time_utc = %s"
    assert value(conn, sql, key) == 4.1


def test_checkpoint_roundtrip(conn):
    assert raw.get_state(conn, "test-checkpoint") is None
    raw.set_state(conn, "test-checkpoint", T0)
    raw.set_state(conn, "test-checkpoint", T0.replace(hour=11))
    assert raw.get_state(conn, "test-checkpoint") == T0.replace(hour=11)


def test_invalid_response_is_quarantined(conn, tmp_path):
    # e.g. an HTML block page served with HTTP 200: not loaded, kept as .bad, ignored by `reload`
    from quake.__main__ import load

    path = raw.land(tmp_path, "bmkg", "gempaterkini", b"<html>blocked</html>")
    assert load(conn, path, quarantine=True) is False
    assert not path.exists()
    assert path.with_name(path.name + ".bad").exists()
    assert not list(tmp_path.glob("*/*/*.json"))
