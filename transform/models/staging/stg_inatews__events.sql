-- One row per quake in BMKG's InaTEWS catalogue (the map on inatews.bmkg.go.id), as last seen in a snapshot.
-- The catalogue lists the ~200 newest quakes, so a quake that is gone while an older one is still listed was
-- withdrawn by BMKG. It is left out here; raw keeps it. In the first 12 days that was one of 630: an "M5.3" in the
-- South China Sea on 2026-12-23, listed for about 10 minutes and unknown to USGS.
select
    event_id                        as inatews_event_id,   -- BMKG's id, e.g. "bmg2026yqfb"
    status,                                                -- "confirmed": reviewed by BMKG's analysts
    event_time_utc,
    lat,
    lon,
    depth_km,
    magnitude,
    region                          as region_description, -- English region name, e.g. "Sumbawa Region, Indonesia"
    captured_at_utc,                                       -- the last snapshot that listed the quake
    source_file,
    first_loaded_at,
    last_loaded_at
from (
    select *, max(captured_at_utc) over (order by event_time_utc) as this_or_older_listed_until
    from {{ source('raw', 'inatews_events') }}
) as events
where captured_at_utc = this_or_older_listed_until
