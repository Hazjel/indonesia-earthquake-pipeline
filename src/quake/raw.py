"""Raw layer, in two steps:

1. land():      write the API response byte-for-byte to data/raw/<source>/<date>/<name>_<hash>.json
2. load_file(): validate that file and upsert it into the `raw` schema in Postgres

Loading always reads from a landed file, so the database can be rebuilt by replaying data/raw.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from quake import bmkg, usgs

DDL = """
create schema if not exists raw;

create table if not exists raw.usgs_events (
    event_id        text primary key,
    event_time_utc  timestamptz not null,
    updated_utc     timestamptz not null,
    lat             double precision not null,
    lon             double precision not null,
    depth_km        double precision,
    magnitude       double precision,
    mag_type        text,
    place           text,
    event_type      text not null,
    status          text not null,
    payload         jsonb not null,
    source_file     text not null,
    loaded_at       timestamptz not null default now()
);

create table if not exists raw.bmkg_events (
    feed            text not null,
    event_time_utc  timestamptz not null,
    lat             double precision not null,
    lon             double precision not null,
    depth_km        double precision not null,
    magnitude       double precision not null,
    region          text not null,
    felt            text,
    payload         jsonb not null,
    source_file     text not null,
    first_loaded_at timestamptz not null default now(),
    last_loaded_at  timestamptz not null default now(),
    -- BMKG has no event id; within one feed, the origin time identifies a quake
    primary key (feed, event_time_utc)
);
"""

# A revised USGS event replaces the stored row only if it is newer (`updated` went up).
# Re-loading the same or an older file therefore changes nothing.
UPSERT_USGS = """
insert into raw.usgs_events as t
    (event_id, event_time_utc, updated_utc, lat, lon, depth_km, magnitude, mag_type, place,
     event_type, status, payload, source_file)
values
    (%(event_id)s, %(time_utc)s, %(updated_utc)s, %(lat)s, %(lon)s, %(depth_km)s, %(magnitude)s,
     %(mag_type)s, %(place)s, %(event_type)s, %(status)s, %(payload)s, %(source_file)s)
on conflict (event_id) do update set
    event_time_utc = excluded.event_time_utc, updated_utc = excluded.updated_utc,
    lat = excluded.lat, lon = excluded.lon, depth_km = excluded.depth_km,
    magnitude = excluded.magnitude, mag_type = excluded.mag_type, place = excluded.place,
    event_type = excluded.event_type, status = excluded.status, payload = excluded.payload,
    source_file = excluded.source_file, loaded_at = now()
where t.updated_utc < excluded.updated_utc
"""

UPSERT_BMKG = """
insert into raw.bmkg_events as t
    (feed, event_time_utc, lat, lon, depth_km, magnitude, region, felt, payload, source_file)
values
    (%(feed)s, %(time_utc)s, %(lat)s, %(lon)s, %(depth_km)s, %(magnitude)s, %(region)s, %(felt)s,
     %(payload)s, %(source_file)s)
on conflict (feed, event_time_utc) do update set
    lat = excluded.lat, lon = excluded.lon, depth_km = excluded.depth_km,
    magnitude = excluded.magnitude, region = excluded.region, felt = excluded.felt,
    payload = excluded.payload, source_file = excluded.source_file, last_loaded_at = now()
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(DDL)


def land(data_dir: Path, source: str, name: str, body: bytes, now: datetime | None = None) -> Path:
    """Save a response under its content hash. Identical content on the same day is written once."""
    digest = hashlib.sha256(body).hexdigest()[:12]
    day = (now or datetime.now(UTC)).date().isoformat()
    path = data_dir / source / day / f"{name}_{digest}.json"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return path


def load_file(conn: psycopg.Connection, path: Path) -> tuple[int, int]:
    """Upsert one landed file. Returns (rows in file, rows new to the table). Does not commit."""
    source = path.parent.parent.name
    doc = json.loads(path.read_bytes())
    if source == "usgs":
        table, sql = "raw.usgs_events", UPSERT_USGS
        rows = [{**e.model_dump(), "payload": Jsonb(item)} for e, item in usgs.parse(doc)]
    elif source == "bmkg":
        table, sql = "raw.bmkg_events", UPSERT_BMKG
        feed = path.name.rsplit("_", 1)[0]
        rows = [{**e.model_dump(), "feed": feed, "payload": Jsonb(item)} for e, item in bmkg.parse_feed(doc)]
    else:
        raise ValueError(f"unknown source directory: {path}")
    for row in rows:
        row["source_file"] = path.as_posix()

    count = f"select count(*) from {table}"
    before = conn.execute(count).fetchone()[0]
    if rows:
        conn.cursor().executemany(sql, rows)
    after = conn.execute(count).fetchone()[0]
    return len(rows), after - before
