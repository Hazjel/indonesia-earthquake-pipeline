"""Command line entry point: `uv run quake <command>`.

    bmkg      snapshot the three BMKG feeds
    usgs      incremental: USGS events updated since the newest one we already have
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
# Limitation: incremental only re-checks the last 30 days; revisions to older events need a re-run of backfill
USGS_LOOKBACK = timedelta(days=30)

log = logging.getLogger("quake")


def utc(text: str) -> datetime:
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def store(conn, source: str, name: str, body: bytes) -> None:
    path = raw.land(DATA_DIR, source, name, body)
    n, new = raw.load_file(conn, path)
    conn.commit()  # one transaction per file: a crash mid-backfill keeps the windows already done
    log.info("%s: %d rows, %d new", path.as_posix(), n, new)


def run_usgs(conn, client, start: datetime, end: datetime, updated_after: datetime | None = None) -> None:
    def fetch(s, e):
        return usgs.fetch(client, s, e, updated_after)

    for s, e, body in usgs.fetch_range(fetch, start, end):
        store(conn, "usgs", f"{s:%Y%m%d}-{e:%Y%m%d}", body)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="quake", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bmkg")
    sub.add_parser("usgs")
    backfill = sub.add_parser("backfill")
    backfill.add_argument("--start", type=utc, default=datetime(2016, 1, 1, tzinfo=UTC))
    backfill.add_argument("--end", type=utc, default=None, help="default: now")
    sub.add_parser("reload")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = httpx.Client(
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": "quake-pipeline/0.1 (portfolio project)"},
        transport=httpx.HTTPTransport(retries=3),  # retries connection errors only
    )
    with client, psycopg.connect(DATABASE_URL) as conn:
        raw.ensure_schema(conn)
        conn.commit()
        now = datetime.now(UTC)
        if args.command == "bmkg":
            for feed in bmkg.FEEDS:
                store(conn, "bmkg", feed, bmkg.fetch(client, feed))
        elif args.command == "usgs":
            watermark = conn.execute("select max(updated_utc) from raw.usgs_events").fetchone()[0]
            if watermark is None:
                raise SystemExit("raw.usgs_events is empty: run `quake backfill` first")
            run_usgs(conn, client, now - USGS_LOOKBACK, now, updated_after=watermark)
        elif args.command == "backfill":
            run_usgs(conn, client, args.start, args.end or now)
        elif args.command == "reload":
            for path in sorted(DATA_DIR.glob("*/*/*.json")):
                n, new = raw.load_file(conn, path)
                conn.commit()
                log.info("%s: %d rows, %d new", path.as_posix(), n, new)


if __name__ == "__main__":
    main()
