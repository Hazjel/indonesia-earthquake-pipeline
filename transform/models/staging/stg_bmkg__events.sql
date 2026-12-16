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
    -- When the snapshot was taken, read from the landed file name .../<UTC date>/<HHMMSS>_<feed>_<hash>.json.
    -- Unlike last_loaded_at, this does not change when an old file is replayed, so it orders versions correctly.
    -- Built as a plain timestamp, then declared UTC, so the session time zone (and its DST) never shifts it.
    -- A path that does not follow the landing layout gives NULL (caught by a not_null test), not a cast error.
    case when source_file ~ '/\d{4}-\d{2}-\d{2}/\d{6}_[a-z]+_[0-9a-f]{12}\.json$' then
        regexp_replace(
            source_file,
            '^.*/(\d{4}-\d{2}-\d{2})/(\d{2})(\d{2})(\d{2})_[a-z]+_[0-9a-f]{12}\.json$',
            '\1 \2:\3:\4'
        )::timestamp at time zone 'UTC'
    end                             as captured_at_utc,
    source_file,
    first_loaded_at,
    last_loaded_at
from {{ source('raw', 'bmkg_events') }}
