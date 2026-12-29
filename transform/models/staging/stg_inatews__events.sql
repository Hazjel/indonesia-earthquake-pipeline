-- One row per quake in BMKG's InaTEWS catalogue (the map on inatews.bmkg.go.id), as last seen in a snapshot.
-- The catalogue lists the ~200 newest quakes, so a quake that is gone while an older one is still listed was withdrawn
-- by BMKG (int_bmkg__events leaves it out). The older one must still be there an hour later: a single list with a hole,
-- or a time revised at the very end of the list, proves nothing. The first 407 lists had no such hole and one
-- withdrawn quake: an "M5.3" in the South China Sea on 2026-12-23, listed for about 10 minutes, unknown to USGS.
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
    coalesce(older_listed_until >= captured_at_utc + interval '1 hour', false) as withdrawn,
    source_file,
    first_loaded_at,
    last_loaded_at
from (
    select
        *,
        max(captured_at_utc) over (
            order by event_time_utc groups between unbounded preceding and 1 preceding   -- older, not the same time
        ) as older_listed_until
    from {{ source('raw', 'inatews_events') }}
) as events
