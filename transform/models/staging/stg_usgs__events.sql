-- One row per USGS event: friendlier names plus a few fields taken from the original payload.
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
from {{ source('raw', 'usgs_events') }}
