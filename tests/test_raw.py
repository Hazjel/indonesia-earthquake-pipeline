"""Landing is tested on disk. Loading uses the separate test database (see conftest.py)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from quake import raw

FIXTURES = Path(__file__).parent / "fixtures"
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


def test_land_reuses_only_the_latest_identical_file(tmp_path):
    a, b = b'{"v": "A"}', b'{"v": "B"}'
    first_a = raw.land(tmp_path, "bmkg", "autogempa", a, now=T0)
    raw.land(tmp_path, "bmkg", "autogempa", b, now=T0.replace(minute=10))
    third = raw.land(tmp_path, "bmkg", "autogempa", a, now=T0.replace(minute=20))
    assert third != first_a  # A -> B -> A: the second A is a new, later file...
    assert max(tmp_path.glob("*/*/*.json")) == third  # ...so replay ends on A, like the live run


def test_bmkg_file_name_must_name_a_known_feed(conn, tmp_path):
    day = tmp_path / "bmkg" / "2026-12-16"
    day.mkdir(parents=True)
    legacy = day / "autogempa_b851d0559c23.json"  # naming from before db177a3: never published, all files renamed
    legacy.write_text(json.dumps(bmkg_doc("autogempa")))
    with pytest.raises(ValueError):
        raw.load_file(conn, legacy)


def test_bmkg_snapshot_with_two_events_in_the_same_second_is_rejected(conn, tmp_path):
    doc = bmkg_doc("gempaterkini")
    first, second = doc["Infogempa"]["gempa"][:2]
    second["DateTime"] = first["DateTime"]  # a different quake, same origin second
    with pytest.raises(ValueError):
        raw.load_file(conn, raw.land(tmp_path, "bmkg", "gempaterkini", json.dumps(doc).encode()))


def test_checkpoint_never_moves_backwards(conn):
    raw.set_state(conn, "test-checkpoint", T0.replace(hour=11))
    raw.set_state(conn, "test-checkpoint", T0)  # an older run finishing last
    assert raw.get_state(conn, "test-checkpoint") == T0.replace(hour=11)


def test_payload_the_database_rejects_is_quarantined_and_the_session_recovers(conn, tmp_path):
    # Valid JSON, valid fields, but a NUL character that PostgreSQL's jsonb refuses.
    from quake.__main__ import load

    doc = usgs_doc()
    doc["features"][0]["properties"]["note"] = "a" + chr(0) + "b"
    bad = raw.land(tmp_path, "usgs", "bad", json.dumps(doc).encode())
    assert load(conn, bad, quarantine=True) is False
    assert bad.with_name(bad.name + ".bad").exists()
    good = raw.land(tmp_path, "usgs", "good", json.dumps(usgs_doc()).encode())
    assert load(conn, good, quarantine=True) is True  # the failed transaction was rolled back


@pytest.mark.parametrize("folder, stem", [("2026-02-30", "100000"), ("2026-12-16", "256199")])
def test_bmkg_snapshot_time_must_be_a_real_date_and_time(conn, tmp_path, folder, stem):
    day = tmp_path / "bmkg" / folder
    day.mkdir(parents=True)
    path = day / f"{stem}_autogempa_b851d0559c23.json"
    path.write_text(json.dumps(bmkg_doc("autogempa")))
    with pytest.raises(ValueError, match="real snapshot"):
        raw.load_file(conn, path)
