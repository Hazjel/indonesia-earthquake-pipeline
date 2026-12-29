-- One row per earthquake, whichever catalogue(s) recorded it.
-- Primary values come from BMKG when BMKG has the quake (the official Indonesian source, see int_bmkg__events),
-- otherwise from USGS. Both sources' magnitudes are kept side by side; nothing is converted.
with usgs as (
    select * from {{ ref('stg_usgs__events') }}
    where event_type = 'earthquake'            -- drops e.g. the one 'volcanic eruption'
),

bmkg as (
    select * from {{ ref('int_bmkg__events') }}
),

matches as (
    select * from {{ ref('int_usgs_bmkg__matches') }}
),

pairs as (
    select usgs.usgs_event_id, matches.bmkg_event_id
    from usgs
    left join matches using (usgs_event_id)

    union all

    select null, bmkg.bmkg_event_id            -- BMKG quakes USGS does not have (mostly small, felt ones)
    from bmkg
    where not exists (select 1 from matches where matches.bmkg_event_id = bmkg.bmkg_event_id)
)

select
    coalesce(p.usgs_event_id, p.bmkg_event_id)                  as earthquake_id,
    p.usgs_event_id,
    p.bmkg_event_id,
    case when b.bmkg_event_id is not null then 'BMKG' else 'USGS' end as primary_source,

    coalesce(b.event_time_utc, u.event_time_utc)                as event_time_utc,
    coalesce(b.lat, u.lat)                                      as lat,
    coalesce(b.lon, u.lon)                                      as lon,
    coalesce(b.depth_km, u.depth_km)                            as depth_km,
    coalesce(b.magnitude, u.magnitude)                          as magnitude,
    case when b.bmkg_event_id is null then u.magnitude_type end as magnitude_type,  -- BMKG does not publish the type

    u.magnitude                                                 as usgs_magnitude,
    u.magnitude_type                                            as usgs_magnitude_type,
    b.magnitude                                                 as bmkg_magnitude,
    m.time_diff_s                                               as source_time_diff_s,
    m.distance_km                                               as source_distance_km,

    b.region_description                                        as bmkg_region_description,
    u.place                                                     as usgs_place,
    b.felt_description,
    u.felt_reports,
    b.tsunami_potential,
    coalesce(u.is_large_ocean_event, false)                     as is_large_ocean_event,
    u.pager_alert,
    u.status                                                    as usgs_status
from pairs as p
left join usgs    as u using (usgs_event_id)
left join bmkg    as b on b.bmkg_event_id = p.bmkg_event_id
left join matches as m on m.bmkg_event_id = p.bmkg_event_id
