"""Landing is tested on disk. Loading uses the separate test database (see conftest.py)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from quake import raw

FIXTURES = Path(__file__).parent / "fixtures"
INATEWS = FIXTURES / "inatews_live30event.xml"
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


@pytest.mark.parametrize("newest_first", [False, True])
def test_bmkg_replay_keeps_the_latest_snapshot(conn, tmp_path, newest_first):
    # BMKG revises a magnitude between two snapshots. Whatever order the files are loaded in (`quake reload` sorts them,
    # but it can be stopped half-way), the later snapshot's value must stay. The path in front of the date may differ.
    old, new = bmkg_doc("autogempa"), bmkg_doc("autogempa")
    new["Infogempa"]["gempa"]["Magnitude"] = "4.1"
    paths = [raw.land(tmp_path / "z", "bmkg", "autogempa", json.dumps(old).encode(), now=T0),
             raw.land(tmp_path / "a", "bmkg", "autogempa", json.dumps(new).encode(), now=T0.replace(minute=10))]
    for path in reversed(paths) if newest_first else paths:
        raw.load_file(conn, path)
    key = old["Infogempa"]["gempa"]["DateTime"]
    sql = "select magnitude from raw.bmkg_events where feed = 'autogempa' and event_time_utc = %s"
    assert value(conn, sql, key) == 4.1


def test_within_one_second_the_bmkg_snapshot_loaded_last_counts(conn, tmp_path):
    # The names of two files from the same second differ only in a hash, which says nothing about their order.
    doc = bmkg_doc("autogempa")
    quake = doc["Infogempa"]["gempa"]
    sql = "select magnitude from raw.bmkg_events where feed = 'autogempa' and event_time_utc = %s"
    for magnitude in ("4.1", "4.2", "4.1"):
        quake["Magnitude"] = magnitude
        raw.load_file(conn, raw.land(tmp_path, "bmkg", "autogempa", json.dumps(doc).encode(), now=T0))
        assert value(conn, sql, quake["DateTime"]) == float(magnitude)


def test_new_bmkg_content_waits_to_be_published_since_the_first_change(conn, tmp_path):
    def waiting():
        return raw.get_state(conn, raw.UNPUBLISHED)

    raw.load_file(conn, raw.land(tmp_path, "usgs", "sample", json.dumps(usgs_doc()).encode()))
    assert waiting() is None  # the hourly USGS run always publishes, so it needs no such row

    doc = bmkg_doc("autogempa")
    path = raw.land(tmp_path, "bmkg", "autogempa", json.dumps(doc).encode(), now=T0)
    raw.load_file(conn, path)
    assert waiting() is not None
    conn.execute("delete from raw.ingest_state")  # what a publish does
    raw.load_file(conn, path)  # the next snapshot: BMKG still says the same
    assert waiting() is None

    doc["Infogempa"]["gempa"]["Magnitude"] = "4.1"  # a revised number is new content too
    raw.load_file(conn, raw.land(tmp_path, "bmkg", "autogempa", json.dumps(doc).encode(), now=T0.replace(minute=10)))
    assert waiting() is not None
    conn.execute("update raw.ingest_state set value = %s", [T0])
    raw.load_file(conn, raw.land(tmp_path, "inatews", "live30event", INATEWS.read_bytes(), T0, ".xml"))
    assert waiting() == T0  # still the first change: later ones do not make it look younger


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


@pytest.mark.parametrize("folder, stem", [
    ("2026-02-30", "100000"), ("2026-12-16", "256199"),
    ("2026-2-9", "100000"), ("２０２６-12-16", "100000"),  # not as land() writes it; fullwidth digits
])
def test_bmkg_snapshot_time_must_be_a_real_date_and_time(conn, tmp_path, folder, stem):
    day = tmp_path / "bmkg" / folder
    day.mkdir(parents=True)
    path = day / f"{stem}_autogempa_b851d0559c23.json"
    path.write_text(json.dumps(bmkg_doc("autogempa")))
    with pytest.raises(ValueError, match="real snapshot"):
        raw.load_file(conn, path)


def test_inatews_snapshot_lands_as_xml_and_loads_once(conn, tmp_path):
    body = (FIXTURES / "inatews_live30event.xml").read_bytes()
    path = raw.land(tmp_path, "inatews", "live30event", body, now=T0, suffix=".xml")
    assert path.name.startswith("100000_live30event_") and path.suffix == ".xml" and path.read_bytes() == body
    assert raw.load_file(conn, path) == (6, 6)
    assert raw.load_file(conn, path) == (6, 0)


@pytest.mark.parametrize("newest_first", [False, True])
def test_inatews_replay_keeps_the_latest_snapshot(conn, tmp_path, newest_first):
    # BMKG revises a magnitude between two snapshots. Whatever order the files are loaded in (a replay of an old
    # archive after newer data, or a reload stopped half-way), the later snapshot's value must stay.
    body = (FIXTURES / "inatews_live30event.xml").read_bytes()
    revised = body.replace(b"<mag>4.4</mag>", b"<mag>4.5</mag>")
    old = raw.land(tmp_path, "inatews", "live30event", body, now=T0, suffix=".xml")
    new = raw.land(tmp_path, "inatews", "live30event", revised, now=T0.replace(minute=10), suffix=".xml")
    for path in [new, old] if newest_first else [old, new]:
        raw.load_file(conn, path)
    assert value(conn, "select magnitude from raw.inatews_events where event_id = %s", "bmg2026yqfb") == 4.5


def test_inatews_snapshot_with_a_duplicate_id_is_rejected(conn, tmp_path):
    body = (FIXTURES / "inatews_live30event.xml").read_bytes().replace(b"bmg2026ypry", b"bmg2026yqfb")
    path = raw.land(tmp_path, "inatews", "live30event", body, suffix=".xml")
    with pytest.raises(ValueError, match="duplicate event id"):
        raw.load_file(conn, path)


def test_inatews_file_name_must_follow_the_landing_layout(conn, tmp_path):
    day = tmp_path / "inatews" / "2026-12-17"
    day.mkdir(parents=True)
    odd = day / "live30event.xml"
    odd.write_bytes((FIXTURES / "inatews_live30event.xml").read_bytes())
    with pytest.raises(ValueError, match="file name"):
        raw.load_file(conn, odd)


@pytest.mark.parametrize(("folder", "name"), [
    ("2026-02-30", "100000_live30event_0123456789ab.xml"),
    ("2026-12-17", "256199_live30event_0123456789ab.xml"),
])
def test_inatews_snapshot_time_must_be_a_real_date_and_time(conn, tmp_path, folder, name):
    day = tmp_path / "inatews" / folder
    day.mkdir(parents=True)
    (day / name).write_bytes((FIXTURES / "inatews_live30event.xml").read_bytes())
    with pytest.raises(ValueError, match="date/time"):
        raw.load_file(conn, day / name)


def test_inatews_file_above_the_size_limit_is_refused(conn, tmp_path, monkeypatch):
    from quake import inatews

    path = raw.land(tmp_path, "inatews", "live30event", (FIXTURES / "inatews_live30event.xml").read_bytes(),
                    suffix=".xml")
    monkeypatch.setattr(inatews, "MAX_BYTES", 100)
    with pytest.raises(ValueError, match="larger than"):
        raw.load_file(conn, path)


def test_inatews_file_with_an_unknown_encoding_is_quarantined(conn, tmp_path):
    from quake.__main__ import load

    body = b'<?xml version="1.0" encoding="x-unknown"?><Infogempa></Infogempa>'
    path = raw.land(tmp_path, "inatews", "live30event", body, suffix=".xml")
    assert load(conn, path, quarantine=True) is False
    assert path.with_name(path.name + ".bad").exists() and not path.exists()


def test_bmkg_file_must_be_json(conn, tmp_path):
    # `reload` also picks up *.xml; an .xml file in bmkg/ is not a BMKG snapshot, whatever it contains
    day = tmp_path / "bmkg" / "2026-12-16"
    day.mkdir(parents=True)
    path = day / "100000_autogempa_b851d0559c23.xml"
    path.write_text(json.dumps(bmkg_doc("autogempa")))
    with pytest.raises(ValueError, match="file name"):
        raw.load_file(conn, path)
