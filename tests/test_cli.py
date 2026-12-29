"""End-to-end scenarios through `quake` itself, with USGS faked, a temp data dir and the test database.

These runs commit, like the real CLI, but only into the separate test database, which the `conn`
fixture empties before and after every test (see conftest.py).
"""

import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.pq import TransactionStatus
from test_raw import FIXTURES, T0, bmkg_doc, usgs_doc

import quake.__main__ as cli
from quake import raw, usgs


@pytest.fixture
def db(conn, test_db_url, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "DATABASE_URL", test_db_url)
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path)
    return conn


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
    conn.rollback()  # see what the CLI's own connection committed
    return raw.get_state(conn, name)


def test_narrow_backfill_does_not_start_incremental(db, fake_usgs):
    cli.main(["backfill", "--start", "2026-01-01"])
    assert state(db, cli.CHECKPOINT) is None and state(db, cli.CHECKPOINT_FULL) is None
    with pytest.raises(SystemExit) as stopped:  # not an error: "not set up yet", which Airflow shows as skipped
        cli.main(["usgs"])
    assert stopped.value.code == cli.NOT_READY == 99


def test_full_backfill_starts_both_incremental_modes(db, fake_usgs):
    cli.main(["backfill"])
    expected = len(list(usgs.windows(cli.BASELINE_START, datetime.now(UTC))))  # one request per calendar year
    assert len(fake_usgs.calls) == expected
    assert state(db, cli.CHECKPOINT) is not None and state(db, cli.CHECKPOINT_FULL) is not None


def test_failed_run_keeps_the_checkpoint_and_the_retry_resumes(db, fake_usgs):
    cli.main(["backfill"])
    before = state(db, cli.CHECKPOINT_FULL)
    fake_usgs.calls.clear()

    fake_usgs.fail_on = 2  # the second yearly window of the full check fails
    with pytest.raises(httpx.ConnectError):
        cli.main(["usgs", "--full"])
    assert state(db, cli.CHECKPOINT_FULL) == before  # window 1 was committed, but the checkpoint did not move

    fake_usgs.fail_on = None
    fake_usgs.calls.clear()
    cli.main(["usgs", "--full"])
    assert {c["updated_after"] for c in fake_usgs.calls} == {before - cli.OVERLAP}  # asked from the old checkpoint
    assert fake_usgs.calls[0]["start"] == cli.BASELINE_START
    assert state(db, cli.CHECKPOINT_FULL) > before


def test_hourly_run_uses_its_own_checkpoint(db, fake_usgs):
    cli.main(["backfill"])
    full = state(db, cli.CHECKPOINT_FULL)
    cli.main(["usgs"])
    assert state(db, cli.CHECKPOINT) > full  # the hourly checkpoint moved...
    # ...the weekly one did not, so the weekly run still sees old revisions
    assert state(db, cli.CHECKPOINT_FULL) == full


def test_reload_skips_a_bad_file_loads_the_rest_and_fails_visibly(db, tmp_path):
    # valid -> bad -> valid, in that order on disk, so a reload that stops at the bad file is caught
    raw.land(tmp_path, "bmkg", "gempaterkini", json.dumps(bmkg_doc("gempaterkini")).encode(), now=T0)
    bad = raw.land(tmp_path, "bmkg", "gempadirasakan", b"<html>blocked</html>", now=T0.replace(minute=1))
    last = raw.land(tmp_path, "bmkg", "autogempa", json.dumps(bmkg_doc("autogempa")).encode(), now=T0.replace(minute=2))
    assert sorted(tmp_path.glob("*/*/*.json"))[1:] == [bad, last]

    with pytest.raises(SystemExit, match="1 file"):
        cli.main(["reload"])
    db.rollback()
    assert db.execute("select count(*) from raw.bmkg_events where feed = 'gempaterkini'").fetchone()[0] == 15
    # after the bad one
    assert db.execute("select count(*) from raw.bmkg_events where feed = 'autogempa'").fetchone()[0] == 1
    assert bad.exists()  # reload reports but never renames: a code bug must not quarantine good files


def lock_is_free(url):
    with psycopg.connect(url) as other:
        return other.execute("select pg_try_advisory_lock(%s)", [cli.WAREHOUSE_LOCK]).fetchone()[0]


def test_warehouse_lock_keeps_a_second_session_out(db, test_db_url):
    cli.lock_warehouse(db)
    assert lock_is_free(test_db_url) is False  # e.g. a manual run while Airflow is busy has to wait


def test_transform_runs_dbt_in_the_project_while_holding_the_lock(db, test_db_url, monkeypatch):
    seen = {}
    published = []
    monkeypatch.setattr(cli, "publish_marts", lambda conn, target: published.append(target))

    def fake_dbt(command, cwd, env):
        seen.update(command=command, cwd=cwd, env=env, lock_free=lock_is_free(test_db_url))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(cli.subprocess, "run", fake_dbt)
    cli.main(["transform", "--full-refresh"])
    assert seen["command"][1:4] == ["build", "--profiles-dir", "."] and seen["command"][-1] == "--full-refresh"
    target = seen["command"][seen["command"].index("--target-path") + 1]  # a fresh directory for this build only
    assert published == [cli.Path(target)] and not cli.Path(target).exists()  # cleaned up afterwards
    assert seen["cwd"] == cli.TRANSFORM_DIR and (cli.TRANSFORM_DIR / "dbt_project.yml").exists()
    assert seen["lock_free"] is False  # no ingestion can change raw data while dbt reads it
    with psycopg.connect(test_db_url) as locked:  # dbt builds in the database that was locked
        assert (seen["env"]["POSTGRES_DB"], seen["env"]["POSTGRES_PORT"]) == (locked.info.dbname, str(locked.info.port))

    monkeypatch.setattr(cli.subprocess, "run", lambda command, cwd, env: subprocess.CompletedProcess(command, 2))
    with pytest.raises(SystemExit, match="dbt build failed"):
        cli.main(["transform"])
    assert len(published) == 1  # a failed build is never published


def test_transform_follows_the_lock_connection_even_when_the_url_names_no_port(db, test_db_url, monkeypatch):
    # libpq fills a missing port from PGPORT; dbt must get that effective port, not a guessed default.
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    with psycopg.connect(test_db_url) as probe:
        port = probe.info.port  # the effective port, also when TEST_DATABASE_URL itself names none
    parts = conninfo_to_dict(test_db_url)
    parts.pop("port", None)
    monkeypatch.setenv("PGPORT", str(port))
    monkeypatch.setattr(cli, "DATABASE_URL", make_conninfo(**parts))
    seen = {}
    monkeypatch.setattr(cli, "publish_marts", lambda conn, target: None)
    monkeypatch.setattr(cli.subprocess, "run",
                        lambda command, cwd, env: seen.update(env=env) or subprocess.CompletedProcess(command, 0))
    cli.main(["transform"])
    assert seen["env"]["POSTGRES_PORT"] == os.environ["PGPORT"]


def test_bmkg_skips_when_the_warehouse_stays_busy(db, test_db_url, monkeypatch):
    monkeypatch.setattr(cli, "BMKG_LOCK_WAIT", timedelta(seconds=1))  # non-zero: the wait loop really runs
    monkeypatch.setattr(cli.bmkg, "fetch", lambda *a: pytest.fail("must not call BMKG while waiting for the lock"))
    monkeypatch.setattr(cli.inatews, "fetch", lambda *a: pytest.fail("must not call BMKG while waiting for the lock"))
    with psycopg.connect(test_db_url) as busy:  # e.g. a long full rebuild holds the lock
        cli.lock_warehouse(busy)
        with pytest.raises(SystemExit) as stopped:
            cli.main(["bmkg"])
    assert stopped.value.code == cli.NOT_READY  # skipped; the next snapshot comes 10 minutes later


def write_build(target, statuses, nodes=None):
    """A fake dbt build in `target`: run_results.json with these statuses, manifest.json with `nodes`."""
    target.mkdir(exist_ok=True)
    (target / "run_results.json").write_text(json.dumps({
        "metadata": {"dbt_version": "1.12.8"},
        "results": [{"unique_id": uid, "status": status} for uid, status in statuses.items()],
    }))
    manifest = {uid: {} for uid in (statuses if nodes is None else nodes)}
    (target / "manifest.json").write_text(json.dumps({"nodes": {**manifest, "analysis.quake.a": {}}}))
    return target


def test_publish_copies_the_marts_in_one_step(db, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "MARTS_SCHEMA", "test_marts")
    monkeypatch.setattr(cli, "PUBLISHED_TABLES", ("fct_earthquakes", "dim_date"))
    target = write_build(tmp_path / "build", {"model.quake.x": "success", "test.quake.a": "pass",
                                              "test.quake.b": "warn"})
    db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
    db.execute("create schema test_marts; create table test_marts.fct_earthquakes as select 1 as earthquake_id")
    db.execute("create table test_marts.dim_date as select 1 as d")
    db.commit()
    try:
        cli.publish_marts(db, target)
        assert db.execute("select count(*) from published.fct_earthquakes").fetchone()[0] == 1
        db.execute("insert into test_marts.fct_earthquakes values (2)")
        cli.publish_marts(db, target)  # a second publish replaces, not appends
        assert db.execute("select count(*) from published.fct_earthquakes").fetchone()[0] == 2
        assert db.execute("select models, tests_passed, tests_warned from published.build_info").fetchone() == (1, 1, 1)

        # Failing half-way (here: the second table is gone) publishes nothing: the old set stays whole.
        db.execute("insert into test_marts.fct_earthquakes values (3); drop table test_marts.dim_date")
        db.commit()
        with pytest.raises(psycopg.errors.UndefinedTable):
            cli.publish_marts(db, target)
        db.rollback()  # what closing the CLI's connection does
        assert db.execute("select count(*) from published.fct_earthquakes").fetchone()[0] == 2
        assert db.execute("select count(*) from published.dim_date").fetchone()[0] == 1
    finally:
        db.rollback()
        db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
        db.commit()


@pytest.fixture
def live(db, monkeypatch):
    """`quake bmkg --publish` with BMKG and dbt faked. answers: what BMKG says per feed (an exception = it is down);
    builds: one entry per dbt build; exit_code: how the next build ends."""
    answers = {feed: json.dumps(bmkg_doc(feed)).encode() for feed in cli.bmkg.FEEDS}
    answers["inatews"] = (FIXTURES / "inatews_live30event.xml").read_bytes()
    builds = []

    def answer(name):
        if isinstance(answers[name], Exception):
            raise answers[name]
        return answers[name]

    def run_dbt(conn, full_refresh, target):
        assert conn.info.transaction_status == TransactionStatus.IDLE  # else published_at is from before the build
        builds.append(full_refresh)
        write_build(target, {"model.quake.x": "success", "test.quake.a": "pass"})
        return run_dbt.exit_code

    run_dbt.exit_code = 0
    monkeypatch.setattr(cli.bmkg, "fetch", lambda client, feed: answer(feed))
    monkeypatch.setattr(cli.inatews, "fetch", lambda client: answer("inatews"))
    monkeypatch.setattr(cli, "run_dbt", run_dbt)
    monkeypatch.setattr(cli, "MARTS_SCHEMA", "test_marts")
    monkeypatch.setattr(cli, "PUBLISHED_TABLES", ("dim_date",))
    db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
    db.execute("create schema test_marts; create table test_marts.dim_date as select 1 as d")
    db.commit()
    yield SimpleNamespace(answers=answers, builds=builds, run_dbt=run_dbt)
    db.rollback()
    db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
    db.commit()


def revised(magnitude):
    doc = bmkg_doc("autogempa")
    doc["Infogempa"]["gempa"]["Magnitude"] = magnitude
    return json.dumps(doc).encode()


def test_new_bmkg_data_is_published_right_away_and_once(db, live):
    cli.main(["bmkg", "--publish"])
    assert live.builds == []  # nothing was ever published: the first time is the setup's job (full history first)
    cli.main(["transform"])
    assert len(live.builds) == 1 and state(db, raw.UNPUBLISHED) is None

    cli.main(["bmkg", "--publish"])
    assert len(live.builds) == 1  # BMKG says the same as ten minutes ago

    live.answers["autogempa"] = revised("4.1")
    cli.main(["bmkg"])
    assert len(live.builds) == 1 and state(db, raw.UNPUBLISHED) is not None  # without --publish: a snapshot only
    cli.main(["bmkg", "--publish"])  # nothing new in this run, but the one before was never published
    assert len(live.builds) == 2 and state(db, raw.UNPUBLISHED) is None


def test_a_failed_publish_is_tried_again_by_the_next_snapshot(db, live):
    cli.main(["transform"])
    live.answers["autogempa"] = revised("4.1")
    live.run_dbt.exit_code = 1
    with pytest.raises(SystemExit, match="dbt build failed"):
        cli.main(["bmkg", "--publish"])
    since = state(db, raw.UNPUBLISHED)
    with pytest.raises(SystemExit, match="dbt build failed"):
        cli.main(["bmkg", "--publish"])
    assert state(db, raw.UNPUBLISHED) == since is not None  # waiting since the first time

    live.run_dbt.exit_code = 0
    cli.main(["bmkg", "--publish"])
    assert len(live.builds) == 4 and state(db, raw.UNPUBLISHED) is None


def test_a_broken_feed_does_not_hold_back_the_others(db, live):
    cli.main(["transform"])
    live.answers["gempaterkini"] = httpx.ConnectError("network down")
    with pytest.raises(SystemExit, match="1 file"):  # still a failed run, so Airflow tries again and shows it
        cli.main(["bmkg", "--publish"])
    assert len(live.builds) == 2 and state(db, raw.UNPUBLISHED) is None


def dashboard_account(url):
    return make_conninfo(url, user="dashboard", password=os.environ.get("DASHBOARD_PASSWORD", "dashboard"))


def test_dashboard_account_reads_what_is_published_and_nothing_else(db, test_db_url, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "MARTS_SCHEMA", "test_marts")
    monkeypatch.setattr(cli, "PUBLISHED_TABLES", ("dim_date",))
    db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
    db.execute("create schema test_marts; create table test_marts.dim_date as select 1 as d")
    db.commit()
    try:
        cli.publish_marts(db, write_build(tmp_path / "build", {"model.quake.x": "success", "test.quake.a": "pass"}))
        with psycopg.connect(dashboard_account(test_db_url)) as reader:
            for allowed in ("published.dim_date", "published.build_info", "raw.ingest_state"):
                reader.execute(f"select * from {allowed}")
            for forbidden in ("select * from raw.bmkg_events", "select * from test_marts.dim_date",
                              "delete from published.dim_date", "drop table published.dim_date",
                              "update raw.ingest_state set value = now()", "create table published.x (a int)",
                              "create table public.x (a int)", "copy raw.ingest_state to program 'true'"):
                reader.commit()
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    reader.execute(forbidden)
                reader.rollback()
    finally:
        db.rollback()
        db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
        db.commit()


@pytest.mark.parametrize("statuses, nodes", [
    ({"model.quake.x": "success", "test.quake.a": "fail"}, None),  # a failed test
    ({"model.quake.x": "success", "test.quake.a": "skipped"}, None),
    ({"model.quake.x": "success"}, ["model.quake.x", "test.quake.a"]),  # tests excluded from the build
])
def test_a_build_that_did_not_run_and_pass_everything_is_not_published(tmp_path, statuses, nodes):
    with pytest.raises(SystemExit, match="not publishing"):
        cli.checked_results(write_build(tmp_path, statuses, nodes))


def test_bmkg_health_counts_only_feeds_fetched_live(db, monkeypatch):
    from quake import dashboard

    def fetch(client, feed):
        if feed == "autogempa":
            raise httpx.ConnectError("network down")
        return json.dumps(bmkg_doc(feed)).encode()

    monkeypatch.setattr(cli.bmkg, "fetch", fetch)
    monkeypatch.setattr(cli.inatews, "fetch", lambda client: (FIXTURES / "inatews_live30event.xml").read_bytes())
    with pytest.raises(SystemExit):  # one feed failed
        cli.main(["bmkg"])
    db.rollback()
    assert state(db, "bmkg_gempaterkini_snapshot") is not None and state(db, "bmkg_autogempa_snapshot") is None
    assert state(db, "bmkg_inatews_snapshot") is not None  # the catalogue is fetched after the broken feed
    assert db.execute("select count(*) from raw.inatews_events").fetchone()[0] == 6
    health = dashboard.load_health(db)
    assert health["bmkg"] is None  # one feed never delivered: not green
    assert health["unpublished"] == state(db, raw.UNPUBLISHED) is not None  # what the others brought is not shown yet
    cli.main(["reload"])  # replaying files is not a live snapshot
    assert state(db, "bmkg_autogempa_snapshot") is None


def test_dashboard_reads_in_the_publishers_lock_order(db, test_db_url, monkeypatch, tmp_path):
    """A reader waiting for a publish must hold no table the publisher still needs (else: deadlock)."""
    import threading

    from quake import dashboard

    monkeypatch.setattr(cli, "MARTS_SCHEMA", "test_marts")
    monkeypatch.setattr(cli, "PUBLISHED_TABLES", ("fct_earthquakes", "dim_province"))
    db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
    db.execute("""
        create schema test_marts;
        create table test_marts.fct_earthquakes as select 'x'::text as earthquake_id, now() as event_time_utc,
            current_date as event_date_wib, 0.5 as lat, 0.5 as lon, 10.0 as depth_km, 'dangkal'::text as depth_class,
            5.0 as magnitude, 'mb'::text as magnitude_type, 'sedang'::text as magnitude_class,
            'USGS'::text as primary_source, true as in_usgs, false as in_bmkg, 'land'::text as location_type,
            'ID-XX'::text as province_iso, null::text as country_name_id, false as has_felt_report,
            null::text as felt_description, null::text as tsunami_potential, 5.0 as usgs_magnitude,
            'Y'::text as nearest_city, 1.5 as nearest_city_km, 'utara'::text as nearest_city_direction,
            'mb'::text as usgs_magnitude_type, null::numeric as bmkg_magnitude,
            null::numeric as source_time_diff_s, null::numeric as source_distance_km;
        create table test_marts.dim_province as select 'ID-XX'::text as province_iso, 'X'::text as province_name,
            'Jawa'::text as region, st_geomfromtext('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))', 4326) as geom;
    """)
    db.commit()
    target = write_build(tmp_path / "build", {"model.quake.x": "success", "test.quake.a": "pass"})
    try:
        cli.publish_marts(db, target)
        result = {}
        with psycopg.connect(test_db_url) as publisher, psycopg.connect(dashboard_account(test_db_url)) as reader:
            publisher.execute("set lock_timeout = '5s'")
            # The publisher has started: it holds the fact table (its first drop).
            publisher.execute("lock table published.fct_earthquakes in access exclusive mode")
            reader_pid, publisher_pid = reader.info.backend_pid, publisher.info.backend_pid
            thread = threading.Thread(target=lambda: result.update(snap=dashboard.load_snapshot(reader)))
            thread.start()
            deadline = time.monotonic() + 10  # wait until the reader really waits for the publisher
            while publisher_pid not in publisher.execute("select pg_blocking_pids(%s)", [reader_pid]).fetchone()[0]:
                assert time.monotonic() < deadline, "the reader never waited for the fact table"
                time.sleep(0.05)
            # ... and the publisher can still reach build_info, its last table: the reader holds nothing yet.
            publisher.execute("lock table published.build_info in access exclusive mode")
            publisher.rollback()
            thread.join(timeout=10)
        assert len(result["snap"]["facts"]) == 1 and result["snap"]["build"]["tests_passed"] == 1
    finally:
        db.rollback()
        db.execute("drop schema if exists test_marts cascade; drop schema if exists published cascade")
        db.commit()
