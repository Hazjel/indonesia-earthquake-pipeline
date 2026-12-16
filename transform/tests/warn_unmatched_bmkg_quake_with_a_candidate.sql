{{ config(severity='warn') }}
-- Matching keeps a pair only when both sides are each other's closest candidate. When two BMKG quakes
-- compete for the same USGS event (e.g. a doublet), the loser stays unmatched although a valid partner
-- may exist, and the quake is counted twice. Not seen so far; this warns so a person can look.
select b.bmkg_event_id, u.usgs_event_id as possible_partner
from {{ ref('int_bmkg__events') }} as b
join {{ ref('stg_usgs__events') }} as u
    on  u.event_type = 'earthquake'
    and u.event_time_utc between b.event_time_utc - make_interval(secs => {{ var('match_max_seconds') }})
                             and b.event_time_utc + make_interval(secs => {{ var('match_max_seconds') }})
where st_dwithin(
        st_makepoint(b.lon, b.lat)::geography,
        st_makepoint(u.lon, u.lat)::geography,
        {{ var('match_max_km') }} * 1000
      )
  and not exists (select 1 from {{ ref('int_usgs_bmkg__matches') }} as m where m.bmkg_event_id = b.bmkg_event_id)
