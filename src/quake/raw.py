"""Raw layer, in two steps:

1. land():      write the API response byte-for-byte to data/raw/<source>/<date>/<HHMMSS>_<name>_<hash>.json
                (.xml for the InaTEWS catalogue)
2. load_file(): validate that file and upsert it into the `raw` schema in Postgres

Loading always reads from a landed file, so the database can be rebuilt by replaying data/raw.
"""

import hashlib
import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.sql import SQL
from psycopg.types.json import Jsonb

from quake import bmkg, boundaries, inatews, usgs

# Row in raw.ingest_state: since when has something BMKG sent been waiting to be published? No row: nothing waits.
# load_file() adds it together with the data, publish_marts() deletes it together with the publish. It is about live
# snapshots. After `quake reload` run `quake transform`, whether or not one of the old files happened to add this row.
UNPUBLISHED = "bmkg_unpublished"

DDL = """
create extension if not exists postgis;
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
    -- BMKG has no event id; within one feed, the origin time (to the second) identifies a quake.
    -- Two different quakes in the same second would collide; load_file() rejects such a snapshot
    -- (not seen in practice).
    primary key (feed, event_time_utc)
);

-- BMKG's InaTEWS catalogue (the ~200 newest confirmed quakes, small ones included). It has its own ids.
-- A row is replaced only by a snapshot taken at the same time or later (captured_at_utc, from the file name),
-- so replaying an old file never undoes a newer revision.
create table if not exists raw.inatews_events (
    event_id        text primary key,
    captured_at_utc timestamptz not null,
    status          text not null,
    event_time_utc  timestamptz not null,
    lat             double precision not null,
    lon             double precision not null,
    depth_km        double precision not null,
    magnitude       double precision not null,
    region          text not null,
    payload         jsonb not null,
    source_file     text not null,
    first_loaded_at timestamptz not null default now(),
    last_loaded_at  timestamptz not null default now()
);

-- Incremental checkpoints. Advanced only after a run finished completely.
create table if not exists raw.ingest_state (
    name            text primary key,
    value           timestamptz not null,
    set_at          timestamptz not null default now()
);

-- Reference maps (`quake boundaries`). Geometry in WGS84 lon/lat (SRID 4326), always MultiPolygon.
create table if not exists raw.provinces (
    iso_code        text primary key,
    name            text not null,
    shape_id        text not null,
    geom            geometry(MultiPolygon, 4326) not null,
    payload         jsonb not null,
    source_file     text not null,
    loaded_at       timestamptz not null default now()
);

create table if not exists raw.countries (
    code            text primary key,
    name            text not null,
    name_id         text,
    geom            geometry(MultiPolygon, 4326) not null,
    payload         jsonb not null,
    source_file     text not null,
    loaded_at       timestamptz not null default now()
);

-- Spatial indexes: the transform step asks "which polygon contains / is nearest to this point?"
create index if not exists provinces_geom_idx on raw.provinces using gist (geom);
create index if not exists countries_geom_idx on raw.countries using gist (geom);
-- ...and "which polygons are within N metres?" on the curved earth (ST_DWithin on geography).
create index if not exists provinces_geog_idx on raw.provinces using gist ((geom::geography));
create index if not exists countries_geog_idx on raw.countries using gist ((geom::geography));

-- The dashboard's account (see ensure_schema()) reads the checkpoints for the data-health status.
grant usage on schema raw to dashboard;
grant select on raw.ingest_state to dashboard;
"""

# Simplified boundary files can contain self-intersections; ST_MakeValid repairs them so that
# point-in-polygon and distance queries in the transform step give correct answers.
_GEOM = "ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%(geometry)s), 4326)), 3))"

UPSERT_PROVINCE = f"""
insert into raw.provinces (iso_code, name, shape_id, geom, payload, source_file)
values (%(iso_code)s, %(name)s, %(shape_id)s, {_GEOM}, %(payload)s, %(source_file)s)
on conflict (iso_code) do update set
    name = excluded.name, shape_id = excluded.shape_id, geom = excluded.geom, payload = excluded.payload,
    source_file = excluded.source_file, loaded_at = now()
returning (xmax = 0) as inserted
"""

UPSERT_COUNTRY = f"""
insert into raw.countries (code, name, name_id, geom, payload, source_file)
values (%(code)s, %(name)s, %(name_id)s, {_GEOM}, %(payload)s, %(source_file)s)
on conflict (code) do update set
    name = excluded.name, name_id = excluded.name_id, geom = excluded.geom, payload = excluded.payload,
    source_file = excluded.source_file, loaded_at = now()
returning (xmax = 0) as inserted
"""

# A revised USGS event replaces the stored row only if it is newer (`updated` went up).
# Re-loading the same or an older file therefore changes nothing.
# `returning (xmax = 0)` is true for a fresh insert and false for an update (a Postgres detail), used to count new rows.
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
returning (xmax = 0) as inserted
"""

# A row is replaced only by a snapshot taken at the same time or later, as for InaTEWS. The time is in the file's path:
# <UTC date>/<HHMMSS>_<feed>_...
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
where substring(t.source_file from '([^/]+/[0-9]{6})_[^/]+$')
      <= substring(excluded.source_file from '([^/]+/[0-9]{6})_[^/]+$')
returning (xmax = 0) as inserted
"""


UPSERT_INATEWS = """
insert into raw.inatews_events as t
    (event_id, captured_at_utc, status, event_time_utc, lat, lon, depth_km, magnitude, region, payload, source_file)
values
    (%(event_id)s, %(captured_at_utc)s, %(status)s, %(time_utc)s, %(lat)s, %(lon)s, %(depth_km)s, %(magnitude)s,
     %(region)s, %(payload)s, %(source_file)s)
on conflict (event_id) do update set
    captured_at_utc = excluded.captured_at_utc, status = excluded.status, event_time_utc = excluded.event_time_utc,
    lat = excluded.lat, lon = excluded.lon,
    depth_km = excluded.depth_km, magnitude = excluded.magnitude, region = excluded.region,
    payload = excluded.payload, source_file = excluded.source_file, last_loaded_at = now()
where t.captured_at_utc <= excluded.captured_at_utc
returning (xmax = 0) as inserted
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    # The public dashboard has its own account. Of our data it may read what is published (publish_marts()) and the
    # checkpoints, nothing else, so a mistake or a break-in there cannot read, change or delete the rest.
    # Like POSTGRES_PASSWORD, DASHBOARD_PASSWORD only counts when the account is created. It is sent as a hash.
    if not conn.execute("select 1 from pg_roles where rolname = 'dashboard'").fetchone():
        password = os.environ.get("DASHBOARD_PASSWORD", "dashboard").encode()
        hashed = conn.pgconn.encrypt_password(password, b"dashboard", b"scram-sha-256").decode()
        conn.execute(SQL("create role dashboard login password {}").format(hashed))
    conn.execute(DDL)


def get_state(conn: psycopg.Connection, name: str) -> datetime | None:
    row = conn.execute("select value from raw.ingest_state where name = %s", [name]).fetchone()
    return row[0] if row else None


def set_state(conn: psycopg.Connection, name: str, value: datetime) -> None:
    """Store a checkpoint. It never moves backwards, even if an older run finishes last."""
    conn.execute(
        "insert into raw.ingest_state (name, value) values (%s, %s) "
        "on conflict (name) do update set value = greatest(raw.ingest_state.value, excluded.value), set_at = now()",
        [name, value],
    )


def land(data_dir: Path, source: str, name: str, body: bytes, now: datetime | None = None,
         suffix: str = ".json") -> Path:
    """Save a response as data/raw/<source>/<UTC date>/<HHMMSS>_<name>_<hash><suffix> (.json, or .xml).

    - The time prefix keeps files in fetch order, so `reload` replays snapshots in the order they were taken.
    - If the content equals the latest file for this source, name and UTC day, that file is reused
      (an unchanged BMKG feed is not stored again). A feed that goes A -> B -> A gets a new A file,
      so replay ends on A, like the live run did.
    - Written to a uniquely named temp file first, then renamed: no half-written .json, even with two writers.
    Limitation: two different responses for the same name within one second sort by hash, not by time.
    """
    now = now or datetime.now(UTC)
    digest = hashlib.sha256(body).hexdigest()[:12]
    day_dir = data_dir / source / now.date().isoformat()
    latest = max(day_dir.glob(f"*_{name}_*{suffix}"), default=None)
    if latest is not None and latest.stem.endswith(digest):
        return latest
    day_dir.mkdir(parents=True, exist_ok=True)
    path = day_dir / f"{now:%H%M%S}_{name}_{digest}{suffix}"
    tmp = day_dir / f".{path.name}.{uuid.uuid4().hex}.tmp"
    tmp.write_bytes(body)
    tmp.replace(path)
    return path


def snapshot_time(path: Path) -> datetime:
    """UTC time of a snapshot, from .../<UTC date>/<HHMMSS>_... in its path.

    It orders versions of the same quake, so it must be a real date and time, not just digits in the right
    places (e.g. 2026-02-30 or 256199), written the way land() writes it (dbt parses the same layout).
    Limitation (see land()): two different files from the same second cannot be ordered.
    """
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", path.parent.name) or not re.match(r"[0-9]{6}_", path.name):
        raise ValueError(f"not a real snapshot date/time: {path.parent.name}/{path.name}")
    try:
        return datetime.strptime(f"{path.parent.name} {path.name[:6]}", "%Y-%m-%d %H%M%S").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"not a real snapshot date/time: {path.parent.name}/{path.name}") from exc


def load_file(conn: psycopg.Connection, path: Path) -> tuple[int, int]:
    """Upsert one landed file. Returns (rows in file, rows inserted as new). Does not commit."""
    source = path.parent.parent.name
    if source == "inatews" and path.stat().st_size > inatews.MAX_BYTES:  # checked before reading it into memory
        raise ValueError(f"{path.name} is larger than {inatews.MAX_BYTES} bytes")
    body = path.read_bytes()
    doc = None if source == "inatews" else json.loads(body)
    if source == "usgs":
        sql = UPSERT_USGS
        rows = [{**e.model_dump(), "payload": Jsonb(item)} for e, item in usgs.parse(doc)]
    elif source == "bmkg":
        sql = UPSERT_BMKG
        name = re.fullmatch(r"\d{6}_([a-z]+)_[0-9a-f]{12}\.json", path.name)  # <HHMMSS>_<feed>_<hash>.json
        if not name or name[1] not in bmkg.FEEDS:
            raise ValueError(f"not a <HHMMSS>_<known feed>_<12-hex hash>.json file name: {path.name}")
        snapshot_time(path)  # the folder date and HHMMSS become the snapshot time in dbt (stg_bmkg__events)
        feed = name[1]
        events = bmkg.parse_feed(doc)
        times = [e.time_utc for e, _ in events]
        if len(times) != len(set(times)):
            # Two quakes with the same origin second would share one key and overwrite each other.
            # Not seen in practice; if it ever happens, fail loudly instead of losing one silently.
            raise ValueError(f"two events with the same origin time in {path.name}")
        rows = [{**e.model_dump(), "feed": feed, "payload": Jsonb(item)} for e, item in events]
    elif source == "inatews":
        sql = UPSERT_INATEWS
        if not re.fullmatch(rf"\d{{6}}_{inatews.NAME}_[0-9a-f]{{12}}\.xml", path.name):
            raise ValueError(f"not a <HHMMSS>_{inatews.NAME}_<12-hex hash>.xml file name: {path.name}")
        captured = snapshot_time(path)
        events = inatews.parse(body)
        ids = [e.event_id for e, _ in events]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate event id in {path.name}")
        rows = [{**e.model_dump(), "captured_at_utc": captured, "payload": Jsonb(item)} for e, item in events]
    elif source in ("geoboundaries", "naturalearth"):
        sql, parse, table, key = (
            (UPSERT_PROVINCE, boundaries.parse_provinces, "raw.provinces", "iso_code") if source == "geoboundaries"
            else (UPSERT_COUNTRY, boundaries.parse_countries, "raw.countries", "code")
        )
        # payload keeps the feature's properties; the geometry goes into the PostGIS column
        rows = [{**m.model_dump(), "geometry": json.dumps(m.geometry), "payload": Jsonb(p)} for m, p in parse(doc)]
        codes = [row[key] for row in rows]
        if len(codes) != len(set(codes)):
            raise ValueError(f"duplicate {key} in {path.name}")
        boundaries.check_complete(source, codes)
        # A new map may add areas but never silently drop one we already have: a truncated or re-coded
        # file would otherwise delete e.g. Bali. If the source really dropped an area, remove it on purpose
        # (`delete from raw.provinces where iso_code = '...'`) before loading.
        # (`table` and `key` are fixed names from the line above, never user input.)
        dropped = conn.execute(
            f"select array_agg({key} order by {key}) from {table} where {key} <> all(%s)", [codes]
        ).fetchone()[0]
        if dropped:
            raise ValueError(f"{path.name} would remove {dropped}; remove them on purpose if the source dropped them")
    else:
        raise ValueError(f"unknown source directory: {path}")
    for row in rows:
        row["source_file"] = path.as_posix()

    if not rows:
        return 0, 0
    if source in ("bmkg", "inatews") and not conn.execute(  # new content: land() keeps the old file for the same answer
        f"select 1 from raw.{source}_events where source_file = %s limit 1", [path.as_posix()]
    ).fetchone():
        conn.execute("insert into raw.ingest_state (name, value) values (%s, now()) on conflict do nothing",
                     [UNPUBLISHED])
    cur = conn.cursor()
    try:
        cur.executemany(sql, rows, returning=True)
        # each statement returns one row (inserted = true/false), or none when the upsert's WHERE skipped it
        inserted = sum(row[0] for _ in cur.results() for row in cur)
    except psycopg.DataError as exc:
        # SQLSTATE class 22: Postgres refused a value (e.g. a \u0000 inside jsonb). That is bad input, not an outage.
        # Connection and other database errors are not caught: they must stop the run.
        raise ValueError(f"database rejected a value in {path.name}: {exc}") from exc
    if source in ("geoboundaries", "naturalearth"):
        # ST_MakeValid can turn a broken polygon into an EMPTY one that is still valid and not null.
        # Check the stored result inside this transaction, so a bad map never replaces a good one.
        broken = conn.execute(
            f"select array_agg({key}) from {table} where st_isempty(geom) or st_area(geom) <= 0"
        ).fetchone()[0]
        if broken:
            raise ValueError(f"unusable geometry after repair in {path.name}: {broken}")
    return len(rows), inserted
