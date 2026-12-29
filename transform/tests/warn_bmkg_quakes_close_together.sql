{{ config(severity='warn') }}
-- BMKG quakes that may be counted twice. This warns so a person can look, instead of the model guessing.
-- 1. BMKG quakes are identified by origin time. Two of them this close in time and space could be one quake
--    whose time BMKG revised, or a genuine doublet. Not seen so far.
--    A feed quake next to an InaTEWS quake that did not become its twin is reported too (a twin may have been
--    missed). Two InaTEWS-only quakes close together are not: they have ids, and aftershocks are normal.
select a.bmkg_event_id, b.bmkg_event_id as close_to
from {{ ref('int_bmkg__events') }} as a
join {{ ref('int_bmkg__events') }} as b
    on  (b.event_time_utc, b.bmkg_event_id) > (a.event_time_utc, a.bmkg_event_id)   -- each pair once, ties included
    and b.event_time_utc <= a.event_time_utc + make_interval(secs => {{ var('match_max_seconds') }})
where not (a.feeds = 'inatews' and b.feeds = 'inatews')
  and st_dwithin(
    st_makepoint(a.lon, a.lat)::geography,
    st_makepoint(b.lon, b.lat)::geography,
    {{ var('match_max_km') }} * 1000
)

union all

-- 2. A feed quake that the catalogue does not list, although a day after the quake it still listed an older one. The
--    catalogue had every feed quake so far (33 of 33), so BMKG has withdrawn this one (then it is left out), or
--    revised it so much that it is no longer recognised and has a second row with the new numbers.
select distinct 'bmkg-' || to_char(f.event_time_utc at time zone 'UTC', 'YYYYMMDD"T"HH24MISS'), null
from {{ ref('stg_bmkg__events') }} as f
where exists (
    select 1 from {{ ref('stg_inatews__events') }} as i
    where i.event_time_utc < f.event_time_utc and i.captured_at_utc > f.event_time_utc + interval '1 day'
)
and not exists (
    select 1 from {{ ref('stg_inatews__events') }} as i
    where not i.withdrawn
      and i.event_time_utc between f.event_time_utc - make_interval(secs => {{ var('match_max_seconds') }})
                               and f.event_time_utc + make_interval(secs => {{ var('match_max_seconds') }})
      and st_dwithin(st_makepoint(i.lon, i.lat)::geography, st_makepoint(f.lon, f.lat)::geography,
                     {{ var('match_max_km') }} * 1000)
)
