"""Command line entry point: `uv run quake <command>`.

    bmkg      snapshot the three BMKG feeds
    usgs      incremental: USGS events added or revised since the last successful run (last 30 days)
    usgs --full   same, over the whole history since 2016 (weekly), with its own checkpoint
    backfill  USGS history in yearly windows (default 2016-01-01 .. now)
    boundaries    province polygons and neighbouring countries (reference maps, run once)
    reload    replay every file in data/raw into the raw tables
    transform     dbt build (add --full-refresh to recompute everything); the only way to run dbt

Every command first takes the warehouse lock, so ingestion and dbt never overlap: dbt always reads one
consistent version of the raw tables, whether a step was started by Airflow or by hand.
"""

import argparse
import logging
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg

from quake import bmkg, boundaries, raw, usgs

DATA_DIR = Path(os.environ.get("QUAKE_DATA_DIR", "data/raw"))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")

BASELINE_START = datetime(2016, 1, 1, tzinfo=UTC)  # history the project promises to hold
# Checkpoints (rows in raw.ingest_state). Each mode has its own, so the hourly run cannot hide changes
# from the weekly full check.
CHECKPOINT = "usgs_updated_after"  # hourly: events from the last LOOKBACK
CHECKPOINT_FULL = "usgs_full_updated_after"  # weekly --full: the whole history since BASELINE_START
LOOKBACK = timedelta(days=30)
OVERLAP = timedelta(hours=1)  # re-ask a little: absorbs up to 1 h of clock skew or late indexing; upserts make it harmless
# Parsers turn every malformed response into ValueError (pydantic's ValidationError and JSON errors are ValueErrors).
# Anything else is a bug in our code and must crash, not quarantine good data.
DATA_ERRORS = (ValueError,)
# Exit code for "nothing to do yet" (the warehouse is not set up). Airflow's BashOperator marks a task that
# exits with 99 as skipped, not failed, so the regular DAGs simply wait for the setup DAG.
NOT_READY = 99
WAREHOUSE_LOCK = 20261216  # any fixed number; every `quake` command holds this advisory lock while it runs
TRANSFORM_DIR = Path(__file__).resolve().parents[2] / "transform"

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


def store(conn, source: str, name: str, body: bytes) -> bool:
    return load(conn, raw.land(DATA_DIR, source, name, body), quarantine=True)


def lock_warehouse(conn) -> None:
    """Hold the warehouse lock for the rest of this session (released when the connection closes)."""
    if not conn.execute("select pg_try_advisory_lock(%s)", [WAREHOUSE_LOCK]).fetchone()[0]:
        log.info("another pipeline step is using the warehouse; waiting until it finishes")
        conn.execute("select pg_advisory_lock(%s)", [WAREHOUSE_LOCK])


def run_dbt(full_refresh: bool) -> int:
    dbt = shutil.which("dbt", path=str(Path(sys.executable).parent))  # dbt from this same virtualenv
    if dbt is None:
        raise SystemExit(f"dbt not found next to {sys.executable}; install the project with `uv sync`")
    command = [dbt, "build", "--profiles-dir", "."] + (["--full-refresh"] if full_refresh else [])
    return subprocess.run(command, cwd=TRANSFORM_DIR).returncode


def run_usgs(conn, client, start: datetime, end: datetime, updated_after: datetime | None = None) -> None:
    def fetch(s, e):
        return usgs.fetch(client, s, e, updated_after)

    for s, e, body in usgs.fetch_range(fetch, start, end):
        if not store(conn, "usgs", f"{s:%Y%m%d}-{e:%Y%m%d}", body):
            raise SystemExit("USGS run stopped: a response could not be loaded")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="quake", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bmkg")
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
    transform = sub.add_parser("transform")
    transform.add_argument("--full-refresh", action="store_true",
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
        lock_warehouse(conn)
        raw.ensure_schema(conn)
        conn.commit()
        if args.command == "transform":
            code = run_dbt(args.full_refresh)
            if code:
                raise SystemExit(f"dbt build failed (exit code {code}), see the log above")
        elif args.command == "bmkg":
            for feed in bmkg.FEEDS:  # one broken feed must not stop the other two
                try:
                    ok = store(conn, "bmkg", feed, bmkg.fetch(client, feed))
                except httpx.HTTPError as exc:
                    log.error("bmkg %s: request failed: %s", feed, exc)
                    ok = False
                failed += not ok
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
            for path in sorted(DATA_DIR.glob("*/*/*.json")):  # <HHMMSS>_ prefix -> chronological within a day
                failed += not load(conn, path, quarantine=False)
    if failed:
        raise SystemExit(f"{failed} file(s) or feed(s) failed, see the log above")


if __name__ == "__main__":
    main()
