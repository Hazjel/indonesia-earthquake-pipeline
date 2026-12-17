{{ config(severity='warn') }}
-- BMKG quakes are identified by origin time. Two of them this close in time and space could be one quake
-- whose time BMKG revised (it would then be counted twice), or a genuine doublet. Not seen so far;
-- this warns so a person can look, instead of the model guessing.
-- A feed quake next to an InaTEWS quake that did not become its twin is reported too (a twin may have been
-- missed). Two InaTEWS-only quakes close together are not: they have ids, and aftershocks are normal.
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
