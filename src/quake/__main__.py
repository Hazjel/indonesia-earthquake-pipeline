"""Command line entry point: `uv run quake <command>`.

    bmkg      snapshot the three BMKG feeds
    usgs      incremental: USGS events added or revised since the last successful run
    backfill  USGS history in yearly windows (default 2016-01-01 .. now)
    reload    replay every file in data/raw into the raw tables
"""

import argparse
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg

from quake import bmkg, raw, usgs

DATA_DIR = Path(os.environ.get("QUAKE_DATA_DIR", "data/raw"))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")

CHECKPOINT = "usgs_updated_after"  # row in raw.ingest_state
OVERLAP = timedelta(hours=1)  # re-ask a little: covers clock skew and late-indexed updates; upserts make it harmless
DATA_ERRORS = (ValueError, KeyError, TypeError)  # bad JSON or schema (pydantic's ValidationError is a ValueError)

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
        "--lookback-days", type=int, default=30,
        help="also catch revisions of events up to this many days older than the checkpoint "
             "(use a large value, e.g. 4000, for an occasional full reconciliation)",
    )
    backfill = sub.add_parser("backfill")
    backfill.add_argument("--start", type=utc, default=datetime(2016, 1, 1, tzinfo=UTC))
    backfill.add_argument("--end", type=utc, default=None, help="default: now")
    sub.add_parser("reload")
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
        raw.ensure_schema(conn)
        conn.commit()
        if args.command == "bmkg":
            for feed in bmkg.FEEDS:  # one broken feed must not stop the other two
                try:
                    ok = store(conn, "bmkg", feed, bmkg.fetch(client, feed))
                except httpx.HTTPError as exc:
                    log.error("bmkg %s: request failed: %s", feed, exc)
                    ok = False
                failed += not ok
        elif args.command == "usgs":
            checkpoint = raw.get_state(conn, CHECKPOINT)
            if checkpoint is None:
                raise SystemExit("no USGS checkpoint yet: run `quake backfill` first")
            run_usgs(conn, client, checkpoint - timedelta(days=args.lookback_days), now,
                     updated_after=checkpoint - OVERLAP)
            raw.set_state(conn, CHECKPOINT, now)  # only reached when every window loaded
            conn.commit()
        elif args.command == "backfill":
            run_usgs(conn, client, args.start, args.end or now)
            if args.end is None and raw.get_state(conn, CHECKPOINT) is None:
                raw.set_state(conn, CHECKPOINT, now)  # history is complete up to now: incremental starts here
                conn.commit()
        elif args.command == "reload":
            for path in sorted(DATA_DIR.glob("*/*/*.json")):  # <HHMMSS>_ prefix -> chronological within a day
                failed += not load(conn, path, quarantine=False)
    if failed:
        raise SystemExit(f"{failed} file(s) or feed(s) failed, see the log above")


if __name__ == "__main__":
    main()
