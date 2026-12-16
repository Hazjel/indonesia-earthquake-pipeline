-- One row per (feed, origin time), as collected from BMKG snapshots.
select
    feed,
    event_time_utc,
    lat,
    lon,
    depth_km,
    magnitude,
    region                          as region_description,  -- BMKG's own text, e.g. "111 km Tenggara MELONGUANE-SULUT"
    felt                            as felt_description,    -- e.g. "III Kab. Manggarai" (MMI + places); felt feeds only
    payload ->> 'Potensi'           as potential_note,      -- tsunami potential (gempaterkini) or a dissemination note (autogempa)
    first_loaded_at,
    last_loaded_at
from {{ source('raw', 'bmkg_events') }}
