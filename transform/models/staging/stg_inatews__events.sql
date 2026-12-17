-- One row per quake in BMKG's InaTEWS catalogue (the map on inatews.bmkg.go.id), as last seen in a snapshot.
select
    event_id                        as inatews_event_id,   -- BMKG's id, e.g. "bmg2026yqfb"
    status,                                                -- "confirmed": reviewed by BMKG's analysts
    event_time_utc,
    lat,
    lon,
    depth_km,
    magnitude,
    region                          as region_description, -- English region name, e.g. "Sumbawa Region, Indonesia"
    source_file,
    first_loaded_at,
    last_loaded_at
from {{ source('raw', 'inatews_events') }}
