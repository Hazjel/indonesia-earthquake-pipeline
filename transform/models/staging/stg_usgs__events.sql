-- One row per USGS quake: friendlier names plus a few fields taken from the original payload.
-- USGS sometimes gives a quake a new preferred id. It then only returns the new id, so the row under the old id
-- stays in raw for good, and the quake would be counted twice. The payload's 'ids' lists every id of a quake, and
-- an id belongs to one quake at a time: of two rows that list the same id, only the one USGS updated last is
-- current. (Updated at the same moment: the one fetched last, because USGS returns a quake only under its current
-- id. Not the one loaded last: after an interrupted load, `quake reload` can load an older file later.)
-- Known limit: when an outdated row lists ids of two current rows, both stay. USGS split the event in two, or it
-- changed the id twice; the ids cannot tell. tests/warn_usgs_event_split_in_two.sql reports it instead of guessing.
with ids as (
    {{ usgs_ids() }}
),

outdated as (
    select old.event_id
    from ids as old
    join ids as new using (id)
    where (old.updated_utc, old.fetched, old.event_id) < (new.updated_utc, new.fetched, new.event_id)
)

select
    event_id                                             as usgs_event_id,
    event_time_utc,
    updated_utc,
    lat,
    lon,
    depth_km,
    magnitude,
    mag_type                                             as magnitude_type,
    place,
    event_type,
    status,
    -- USGS sets this for large quakes in oceanic regions. It does NOT mean a tsunami happened.
    coalesce((payload -> 'properties' ->> 'tsunami')::int = 1, false) as is_large_ocean_event,
    (payload -> 'properties' ->> 'felt')::int            as felt_reports,      -- "Did You Feel It?" responses
    payload -> 'properties' ->> 'alert'                  as pager_alert,       -- green / yellow / orange / red
    (payload -> 'properties' ->> 'nst')::int             as station_count,
    loaded_at
from {{ source('raw', 'usgs_events') }} as r
where not exists (select 1 from outdated where outdated.event_id = r.event_id)
