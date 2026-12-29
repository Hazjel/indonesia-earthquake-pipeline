-- Pairs of USGS and BMKG records that describe the same quake. There is no shared id, so:
--   origin times at most var('match_max_seconds') apart, epicentres at most var('match_max_km') apart.
-- On 2026-12-29, 81 of the 82 pairs were within 11 s and 75 km, and one quake under the Banda Sea was 18 s and
-- 173 km apart. No other USGS quake within 60 s was closer than 800 km, so the limits sit in a wide gap.
-- One-to-one: a pair is kept when each side is the other's closest candidate (time first, then distance).
-- If two quakes compete for one partner, the loser stays unmatched; tests/warn_unmatched_bmkg_quake_with_a_candidate.sql
-- reports that case (not seen so far) instead of a more complex assignment algorithm.
with candidates as (
    select
        b.bmkg_event_id,
        u.usgs_event_id,
        abs(extract(epoch from u.event_time_utc - b.event_time_utc))                     as time_diff_s,
        st_distance(
            st_makepoint(b.lon, b.lat)::geography,
            st_makepoint(u.lon, u.lat)::geography
        ) / 1000                                                                          as distance_km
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
),

ranked as (
    select
        *,
        row_number() over (partition by bmkg_event_id order by time_diff_s, distance_km, usgs_event_id) as rank_for_bmkg,
        row_number() over (partition by usgs_event_id order by time_diff_s, distance_km, bmkg_event_id) as rank_for_usgs
    from candidates
)

select bmkg_event_id, usgs_event_id, time_diff_s, distance_km
from ranked
where rank_for_bmkg = 1 and rank_for_usgs = 1
