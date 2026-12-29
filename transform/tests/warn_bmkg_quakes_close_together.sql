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

-- 2. A feed quake without a twin, a day after the quake and in the time the catalogue covers. The catalogue had every
--    feed quake so far (33 of 33), so BMKG has withdrawn this one, or revised it so much that it is no longer
--    recognised and has a second row with the new numbers.
select b.bmkg_event_id, null as close_to
from {{ ref('int_bmkg__events') }} as b
cross join (
    select min(event_time_utc) as first_quake, max(captured_at_utc) as last_snapshot
    from {{ ref('stg_inatews__events') }}
) as catalogue
where b.inatews_event_id is null
  and b.event_time_utc between catalogue.first_quake and catalogue.last_snapshot - interval '1 day'
