{{ config(severity='warn') }}
-- Two USGS quakes this close in time and place are almost certainly one quake that USGS lists twice, under ids that do
-- not mention each other. One such pair is known and handled (macros/usgs_ids.sql); this reports the next, so a person
-- can look, instead of the model guessing. The closest other pair since 2016 is 6 s and 21 km apart.
-- The slots of 4 seconds only make it fast: a pair this close is in the same slot or in the next one.
with quakes as (
    select
        usgs_event_id,
        event_time_utc,
        st_makepoint(lon, lat)::geography                          as point,
        floor(extract(epoch from event_time_utc) / 4)              as slot
    from {{ ref('stg_usgs__events') }}
    where event_type = 'earthquake'
)
select a.usgs_event_id, b.usgs_event_id as close_to, a.event_time_utc
from quakes as a
cross join generate_series(0, 1) as later
join quakes as b on b.slot = a.slot + later
where (b.event_time_utc, b.usgs_event_id) > (a.event_time_utc, a.usgs_event_id)     -- each pair once, ties included
  and b.event_time_utc <= a.event_time_utc + interval '4 seconds'
  and st_dwithin(a.point, b.point, 50000)
