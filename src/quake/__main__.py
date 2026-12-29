"""Command line entry point: `uv run quake <command>`.

    bmkg      snapshot the three BMKG open-data feeds and BMKG's InaTEWS catalogue
    bmkg --publish    same, then `transform` if BMKG sent anything new since the last publish
    usgs      incremental: USGS events added or revised since the last successful run (last 30 days)
    usgs --full   same, over the whole history since 2016 (weekly), with its own checkpoint
    backfill  USGS history in yearly windows (default 2016-01-01 .. now)
    boundaries    province polygons and neighbouring countries (reference maps, run once)
    reload    replay every file in data/raw into the raw tables; run transform after it
    transform     dbt build (add --full-refresh to recompute everything); the only way to run dbt.
                  When every test passes, the marts are published for the dashboard.

Every command first takes the warehouse lock, so ingestion and dbt never overlap: dbt always reads one
consistent version of the raw tables, whether a step was started by Airflow or by hand.
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg

from quake import bmkg, boundaries, inatews, raw, usgs

DATA_DIR = Path(os.environ.get("QUAKE_DATA_DIR", "data/raw"))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")

BASELINE_START = datetime(2016, 1, 1, tzinfo=UTC)  # history the project promises to hold
# Checkpoints (rows in raw.ingest_state). Each mode has its own, so the hourly run cannot hide changes
# from the weekly full check.
CHECKPOINT = "usgs_updated_after"  # hourly: events from the last LOOKBACK
CHECKPOINT_FULL = "usgs_full_updated_after"  # weekly --full: the whole history since BASELINE_START
LOOKBACK = timedelta(days=30)
# Re-ask a little: absorbs up to 1 h of clock skew or late indexing; upserts make the repeat harmless.
OVERLAP = timedelta(hours=1)
# Parsers turn every malformed response into ValueError (pydantic's ValidationError and JSON errors are ValueErrors).
# Anything else is a bug in our code and must crash, not quarantine good data.
DATA_ERRORS = (ValueError,)
# Exit code for "nothing to do yet" (the warehouse is not set up). Airflow's BashOperator marks a task that
# exits with 99 as skipped, not failed, so the regular DAGs simply wait for the setup DAG.
NOT_READY = 99
WAREHOUSE_LOCK = 20261216  # any fixed number; every `quake` command holds this advisory lock while it runs
# How long a BMKG snapshot waits for the lock before giving up (exit 99 = skipped). The next snapshot is
# 10 minutes away, so waiting out a 6-minute full rebuild is fine, but it must never use up its timeout.
BMKG_LOCK_WAIT = timedelta(minutes=5)
TRANSFORM_DIR = Path(__file__).resolve().parents[2] / "transform"
MARTS_SCHEMA = "analytics_marts"  # where dbt builds the marts (profile schema "analytics" + folder "marts")
PUBLISHED_TABLES = ("fct_earthquakes", "dim_province", "dim_date", "dim_source")

log = logging.getLogger("quake")


def utc(text: str) -> datetime:
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def load(conn, path: Path, quarantine: bool) -> bool:
    """Load one landed file in its own transaction. Returns False if its content is invalid.

    With quarantine, an invalid file is renamed to *.json.bad: the bytes stay for inspection,
    and `reload` (which reads *.json) no longer trips over it.
    """
    try:
        n, new = raw.load_file(conn, path)
        conn.commit()  # one transaction per file: a crash mid-backfill keeps the windows already done
    except DATA_ERRORS as exc:
        conn.rollback()
        note = ""
        if quarantine:
            path.replace(path.with_name(path.name + ".bad"))
            note = " (kept as .bad)"
        log.error("%s: invalid content, not loaded%s: %s", path.as_posix(), note, exc)
        return False
    log.info("%s: %d rows, %d new", path.as_posix(), n, new)
    return True


def store(conn, source: str, name: str, body: bytes, suffix: str = ".json") -> bool:
    return load(conn, raw.land(DATA_DIR, source, name, body, suffix=suffix), quarantine=True)


def lock_warehouse(conn, max_wait: timedelta | None = None) -> bool:
    """Hold the warehouse lock for the rest of this session (released when the connection closes).

    Waits until the lock is free, or at most max_wait; returns False if it gave up.
    """
    def try_lock():
        return conn.execute("select pg_try_advisory_lock(%s)", [WAREHOUSE_LOCK]).fetchone()[0]

    if try_lock():
        return True
    log.info("another pipeline step is using the warehouse; waiting until it finishes")
    if max_wait is None:
        conn.execute("select pg_advisory_lock(%s)", [WAREHOUSE_LOCK])
        return True
    deadline = time.monotonic() + max_wait.total_seconds()
    while (left := deadline - time.monotonic()) > 0:
        time.sleep(min(5, left))
        if try_lock():
            return True
    return False


def run_dbt(conn, full_refresh: bool, target: Path) -> int:
    """dbt build against the same database the lock was taken in.

    dbt's connection settings (transform/profiles.yml reads POSTGRES_*) are copied from the connection that
    holds the lock, as it was actually made (conn.info): host, port, user and database after libpq applied
    every default (e.g. PGPORT when DATABASE_URL names no port). So the lock and the build cannot point at
    two different databases.
    Limitation: dbt runs as a child process. Stopping the task normally (Airflow, Ctrl+C) stops both; killing
    only this wrapper with `kill -9` would release the lock while dbt keeps running.
    target: a fresh directory for this build's artifacts, so run_results.json read afterwards can only come
    from this build (not from a `dbt compile` someone ran by hand in transform/target).
    """
    dbt = shutil.which("dbt", path=str(Path(sys.executable).parent))  # dbt from this same virtualenv
    if dbt is None:
        raise SystemExit(f"dbt not found next to {sys.executable}; install the project with `uv sync`")
    info = conn.info
    env = {
        **os.environ,
        "POSTGRES_HOST": info.host,
        "POSTGRES_PORT": str(info.port),
        "POSTGRES_USER": info.user,
        "POSTGRES_PASSWORD": info.password or "",
        "POSTGRES_DB": info.dbname,
    }
    env.pop("DBT_TARGET_PATH", None)  # --target-path below decides
    command = [dbt, "build", "--profiles-dir", ".", "--target-path", str(target)]
    command += ["--full-refresh"] if full_refresh else []
    return subprocess.run(command, cwd=TRANSFORM_DIR, env=env).returncode


def checked_results(target: Path) -> dict:
    """run_results.json of the build in `target`, after checking that the build really covered the project.

    The exit code alone is not enough: a build run with some resources excluded (e.g. DBT_EXCLUDE_RESOURCE_TYPES
    =test) also exits 0. So every model, seed and test in the manifest must have a result, and none may have
    failed or been skipped. Tests with severity `warn` are allowed by design: they flag cases for a human to
    look at (see transform/tests/warn_*.sql) and the dashboard shows how many there were.
    """
    results = json.loads((target / "run_results.json").read_text(encoding="utf-8"))
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    status = {r["unique_id"]: r["status"] for r in results["results"]}
    expected = {uid for uid in manifest["nodes"] if uid.split(".")[0] in ("model", "seed", "test")}
    missing = sorted(expected - status.keys())
    bad = sorted(f"{uid} ({s})" for uid, s in status.items() if s not in ("success", "pass", "warn"))
    if missing or bad:
        raise SystemExit(f"not publishing: the build did not run or pass everything "
                         f"(missing: {missing[:5]}, not passed: {bad[:5]}); the dashboard keeps the last data")
    return results


def publish_marts(conn, target: Path) -> None:
    """Copy the marts that just passed every dbt test into schema `published`, in one transaction.

    The dashboard reads only `published`. A build whose tests fail never reaches it, and readers see the
    old set or the new set, never a mix: PostgreSQL DDL is transactional, and a reader waits for the commit.
    """
    results = checked_results(target)
    conn.execute("create schema if not exists published")
    for table in PUBLISHED_TABLES:  # fixed names, never user input
        conn.execute(f"drop table if exists published.{table}")
        conn.execute(f"create table published.{table} as select * from {MARTS_SCHEMA}.{table}")
    # What this build verified, for the dashboard's data-health tab (from dbt's own run_results.json).
    kinds = [(r["unique_id"].split(".")[0], r["status"]) for r in results["results"]]
    conn.execute("drop table if exists published.build_info")
    conn.execute("""
        create table published.build_info as
        select now() as published_at, %s::text as dbt_version, %s::int as models, %s::int as tests_passed,
               %s::int as tests_warned
    """, [results["metadata"]["dbt_version"], kinds.count(("model", "success")),
          kinds.count(("test", "pass")), kinds.count(("test", "warn"))])
    # The dashboard's read-only account (raw.py). New tables start without rights, so this belongs to every publish.
    conn.execute("grant usage on schema published to dashboard")
    conn.execute("grant select on all tables in schema published to dashboard")
    conn.execute("delete from raw.ingest_state where name = %s", [raw.UNPUBLISHED])  # nothing waits any more
    conn.commit()
    log.info("published %s for the dashboard", ", ".join(PUBLISHED_TABLES))


def transform(conn, full_refresh: bool = False) -> None:
    """dbt build, then publish if every blocking test passed."""
    conn.commit()  # publish_marts() stamps the time its transaction started: that must not be before the build
    with tempfile.TemporaryDirectory(prefix="quake-dbt-") as target:
        code = run_dbt(conn, full_refresh, Path(target))
        if code:
            raise SystemExit(f"dbt build failed (exit code {code}), see the log above; "
                             "the dashboard keeps showing the last data that passed every test")
        publish_marts(conn, Path(target))


def bmkg_data_waits(conn) -> bool:
    """Has BMKG sent anything since the last publish? The first publish ever is the setup's job: before it, the USGS
    history may be incomplete."""
    published = conn.execute("select to_regclass('published.build_info')").fetchone()[0]
    return bool(published) and raw.get_state(conn, raw.UNPUBLISHED) is not None


def run_usgs(conn, client, start: datetime, end: datetime, updated_after: datetime | None = None) -> None:
    def fetch(s, e):
        return usgs.fetch(client, s, e, updated_after)

    for s, e, body in usgs.fetch_range(fetch, start, end):
        if not store(conn, "usgs", f"{s:%Y%m%d}-{e:%Y%m%d}", body):
            raise SystemExit("USGS run stopped: a response could not be loaded")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="quake", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    snapshot = sub.add_parser("bmkg")
    snapshot.add_argument("--publish", action="store_true",
                          help="then build and publish, if BMKG sent anything new since the last publish")
    incremental = sub.add_parser("usgs")
    incremental.add_argument(
        "--full", action="store_true",
        help="check the whole history since 2016 for revisions (run weekly), not just the last 30 days",
    )
    backfill = sub.add_parser("backfill")
    backfill.add_argument("--start", type=utc, default=BASELINE_START)
    backfill.add_argument("--end", type=utc, default=None, help="default: now")
    sub.add_parser("boundaries")
    sub.add_parser("reload")
    build = sub.add_parser("transform")
    build.add_argument("--full-refresh", action="store_true",
                       help="recompute every model from scratch, incremental ones included")
    args = parser.parse_args(argv)

    now = datetime.now(UTC)
    if args.command == "backfill" and args.start >= (args.end or now):
        parser.error("--start must be before --end")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = httpx.Client(
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": "quake-pipeline/0.1 (portfolio project)"},
        transport=httpx.HTTPTransport(retries=3),  # retries connection errors only
    )
    failed = 0
    with client, psycopg.connect(DATABASE_URL) as conn:
        if not lock_warehouse(conn, max_wait=BMKG_LOCK_WAIT if args.command == "bmkg" else None):
            log.warning("warehouse still busy after %s: skipping this BMKG snapshot", BMKG_LOCK_WAIT)
            raise SystemExit(NOT_READY)
        now = datetime.now(UTC)  # after the lock: time spent waiting must not shift the USGS cut-off
        raw.ensure_schema(conn)
        conn.commit()
        if args.command == "transform":
            transform(conn, args.full_refresh)
        elif args.command == "bmkg":
            snapshots = [(feed, "bmkg", feed, ".json", lambda f=feed: bmkg.fetch(client, f)) for feed in bmkg.FEEDS]
            snapshots.append(("inatews", "inatews", inatews.NAME, ".xml", lambda: inatews.fetch(client)))
            for feed, source, name, suffix, fetch in snapshots:  # one broken feed must not stop the others
                try:
                    ok = store(conn, source, name, fetch(), suffix)
                except (httpx.HTTPError, ValueError) as exc:  # ValueError: an oversized InaTEWS response
                    log.error("bmkg %s: request failed: %s", feed, exc)
                    ok = False
                if ok:  # data-health heartbeat per feed: live fetch + load only, never `reload`
                    raw.set_state(conn, f"bmkg_{feed}_snapshot", datetime.now(UTC))
                    conn.commit()
                failed += not ok
            # Asks what is waiting, not what this run brought: after a failed publish, the next run tries again.
            if args.publish and bmkg_data_waits(conn):
                transform(conn)
        elif args.command == "usgs":
            name = CHECKPOINT_FULL if args.full else CHECKPOINT
            checkpoint = raw.get_state(conn, name)
            if checkpoint is None:
                log.warning("no USGS checkpoint yet: run a full `quake backfill` (from 2016, up to now) first")
                raise SystemExit(NOT_READY)
            # Start from the checkpoint, not from today, so an outage longer than LOOKBACK is still covered.
            start = BASELINE_START if args.full else min(checkpoint, now) - LOOKBACK
            run_usgs(conn, client, start, now, updated_after=checkpoint - OVERLAP)
            raw.set_state(conn, name, now)  # only reached when every window loaded
            conn.commit()
        elif args.command == "backfill":
            run_usgs(conn, client, args.start, args.end or now)
            if args.start <= BASELINE_START and args.end is None:
                # The full history is now in place: both incremental modes may start from here.
                # A narrower backfill (repair of some months) never sets a checkpoint.
                for name in (CHECKPOINT, CHECKPOINT_FULL):
                    if raw.get_state(conn, name) is None:
                        raw.set_state(conn, name, now)
                conn.commit()
        elif args.command == "boundaries":
            for source, name, url in (
                ("geoboundaries", "idn-adm1", boundaries.PROVINCES_URL),
                ("naturalearth", "admin0-50m", boundaries.COUNTRIES_URL),
            ):
                failed += not store(conn, source, name, boundaries.fetch(client, url))
        elif args.command == "reload":
            files = [*DATA_DIR.glob("*/*/*.json"), *DATA_DIR.glob("*/*/*.xml")]
            for path in sorted(files):  # <date>/<HHMMSS>_ -> chronological within each source
                failed += not load(conn, path, quarantine=False)
    if failed:
        raise SystemExit(f"{failed} file(s) or feed(s) failed, see the log above")


if __name__ == "__main__":
    main()
