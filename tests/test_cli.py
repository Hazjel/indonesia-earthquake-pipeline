"""End-to-end scenarios through `quake` itself, with USGS faked and a temp data dir.

These runs commit, like the real CLI. They only touch test data (USGS ids "test-...", BMKG year 1999,
checkpoint names "test-..."), which the fixture deletes afterwards.
"""

import json

import httpx
import psycopg
import pytest

import quake.__main__ as cli
from quake import raw, usgs
from test_raw import DATABASE_URL, bmkg_doc, usgs_doc


@pytest.fixture
def db(monkeypatch, tmp_path):
    try:
        conn = psycopg.connect(DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cli, "CHECKPOINT", "test-recent")
    monkeypatch.setattr(cli, "CHECKPOINT_FULL", "test-full")
    yield conn
    conn.rollback()
    conn.execute("delete from raw.usgs_events where event_id like 'test-%'")
    conn.execute("delete from raw.bmkg_events where event_time_utc < '2000-01-01'")
    conn.execute("delete from raw.ingest_state where name like 'test-%'")
    conn.commit()
    conn.close()


@pytest.fixture
def fake_usgs(monkeypatch):
    """Records every request; set `fail_on` to make the n-th request (1-based) fail like a network error."""
    calls = []

    def fetch(client, start, end, updated_after=None):
        calls.append({"start": start, "end": end, "updated_after": updated_after})
        if len(calls) == fetch.fail_on:
            raise httpx.ConnectError("network down")
        return json.dumps(usgs_doc()).encode()

    fetch.fail_on = None
    fetch.calls = calls
    monkeypatch.setattr(usgs, "fetch", fetch)
    return fetch


def state(conn, name):
    conn.rollback()  # see what other connections committed
    return raw.get_state(conn, name)


def test_narrow_backfill_does_not_start_incremental(db, fake_usgs):
    cli.main(["backfill", "--start", "2026-01-01"])
    assert state(db, "test-recent") is None and state(db, "test-full") is None
    with pytest.raises(SystemExit, match="no USGS checkpoint"):
        cli.main(["usgs"])


def test_full_backfill_starts_both_incremental_modes(db, fake_usgs):
    cli.main(["backfill"])
    assert len(fake_usgs.calls) == 11  # 2016 .. 2026, one request per year
    assert state(db, "test-recent") is not None and state(db, "test-full") is not None


def test_failed_run_keeps_the_checkpoint_and_the_retry_resumes(db, fake_usgs):
    cli.main(["backfill"])
    before = state(db, "test-full")
    fake_usgs.calls.clear()

    fake_usgs.fail_on = 2  # the second yearly window of the full check fails
    with pytest.raises(httpx.ConnectError):
        cli.main(["usgs", "--full"])
    assert state(db, "test-full") == before  # window 1 was committed, but the checkpoint did not move

    fake_usgs.fail_on = None
    fake_usgs.calls.clear()
    cli.main(["usgs", "--full"])
    assert {c["updated_after"] for c in fake_usgs.calls} == {before - cli.OVERLAP}  # asked from the old checkpoint
    assert fake_usgs.calls[0]["start"] == cli.BASELINE_START
    assert state(db, "test-full") > before


def test_hourly_run_uses_its_own_checkpoint(db, fake_usgs):
    cli.main(["backfill"])
    full = state(db, "test-full")
    cli.main(["usgs"])
    assert state(db, "test-recent") > full  # the hourly checkpoint moved...
    assert state(db, "test-full") == full  # ...the weekly one did not, so the weekly run still sees old revisions


def test_reload_skips_a_bad_file_loads_the_rest_and_fails_visibly(db, tmp_path):
    good_1 = raw.land(tmp_path, "bmkg", "gempaterkini", json.dumps(bmkg_doc("gempaterkini")).encode())
    bad = good_1.with_name("235958_gempadirasakan_000000000000.json")
    bad.write_text("<html>blocked</html>")
    raw.land(tmp_path, "bmkg", "autogempa", json.dumps(bmkg_doc("autogempa")).encode())

    with pytest.raises(SystemExit, match="1 file"):
        cli.main(["reload"])
    db.rollback()
    assert db.execute("select count(*) from raw.bmkg_events where event_time_utc < '2000-01-01'").fetchone()[0] == 16
    assert bad.exists()  # reload reports but never renames: a code bug must not quarantine good files
