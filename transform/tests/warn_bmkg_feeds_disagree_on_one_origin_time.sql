{{ config(severity='warn') }}
-- Feeds are merged per origin time (int_bmkg__events). If two feeds hold clearly different quakes at the
-- same second (far apart, or very different magnitudes), merging them would lose one silently.
-- Checked here on staging, before the merge, so the case stays visible. Not seen so far.
select a.event_time_utc, a.feed, b.feed as other_feed, a.magnitude, b.magnitude as other_magnitude
from {{ ref('stg_bmkg__events') }} as a
join {{ ref('stg_bmkg__events') }} as b
    on  b.event_time_utc = a.event_time_utc
    and b.feed > a.feed
where abs(a.magnitude - b.magnitude) > 1
   or not st_dwithin(
        st_makepoint(a.lon, a.lat)::geography,
        st_makepoint(b.lon, b.lat)::geography,
        {{ var('match_max_km') }} * 1000
      )
