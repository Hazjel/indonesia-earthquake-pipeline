-- One row per BMKG quake, from two kinds of BMKG data:
--
-- 1. The open-data feeds (gempaterkini, gempadirasakan, autogempa). The same quake can appear in several feeds
--    with the same origin time: the most recently captured snapshot counts, and each feed adds what only it has
--    (felt description from the felt feeds, tsunami potential from gempaterkini).
--    Known limit: the origin time is the identity. If BMKG revised a quake's time by a few seconds while an
--    old copy is still in another feed, it would appear twice; tests/warn_bmkg_quakes_close_together.sql
--    reports such pairs instead of guessing which ones are the same quake.
--    The feeds also list large quakes far from Indonesia. Those more than var('bmkg_area_margin') degrees outside
--    the project area (macros/in_area.sql) are left out, judged by the position shown (see 2); raw keeps them.
-- 2. The InaTEWS catalogue: confirmed quakes from about M2 up, with BMKG's own id. BMKG computes its values
--    separately, so a quake that is also in the feeds differs a little (seconds, kilometres, ~0.2 magnitude).
--    Such twins are matched with the same rule as USGS <-> BMKG (mutual nearest within var('match_max_seconds')
--    and var('match_max_km'); on 2026-12-29 the 33 twins were within 5 s and 37 km). A twin's time, position,
--    depth and magnitude come from the catalogue, because those are BMKG's newer numbers: in 12 days of snapshots
--    it revised them until about 10 hours after a quake, while no feed ever changed a number it had published. So they
--    can differ from the first number, the one in the news (quake of 18 Dec 2026: 6.8 in the feeds, later 6.3).
--    Known limit: if BMKG moved a quake beyond the matching limits, it would no longer be a twin and have two rows;
--    tests/warn_bmkg_quakes_close_together.sql reports a feed quake without a twin.
--    A quake that BMKG withdrew from the catalogue is left out, even if a feed lists it: feeds are not corrected. So
--    withdrawn entries are matched like all others, or a neighbour in the catalogue could take their place. If USGS has
--    the quake, its row stays. Known limit: had BMKG only replaced the id, the new entry would count as a quake that only
--    the catalogue has, so without the feed's text and only inside the project area. Not seen in the first 407 lists.
--    InaTEWS also lists quakes far from Indonesia. Twins are matched first, on the whole catalogue (a twin just
--    across the border still belongs to its feed quake); of the rest, only the project area is kept.
--    Their id gets the prefix "inatews-", so it can never equal an id of the
--    open feeds ("bmkg-..."), whatever format BMKG uses, nor a USGS id (those look like "us7000abcd").
with snapshots as (
    select * from {{ ref('stg_bmkg__events') }}
),

latest as (
    select distinct on (event_time_utc) *
    from snapshots
    order by event_time_utc, captured_at_utc desc, feed
),

per_quake as (
    select
        event_time_utc,
        (array_agg(felt_description order by captured_at_utc desc)
            filter (where felt_description is not null))[1]     as felt_description,    -- the newest text
        max(potential_note) filter (where feed = 'gempaterkini') as tsunami_potential,
        string_agg(feed, ',' order by feed)                     as feeds
    from snapshots
    group by event_time_utc
),

open_feeds as (
    select
        'bmkg-' || to_char(l.event_time_utc at time zone 'UTC', 'YYYYMMDD"T"HH24MISS') as bmkg_event_id,
        l.event_time_utc,
        l.lat,
        l.lon,
        l.depth_km,
        l.magnitude,
        l.region_description,
        p.felt_description,
        p.tsunami_potential,
        p.feeds
    from latest as l
    join per_quake as p using (event_time_utc)
),

inatews as (
    select * from {{ ref('stg_inatews__events') }}
),

twin_candidates as (
    select
        o.bmkg_event_id,
        i.inatews_event_id,
        abs(extract(epoch from i.event_time_utc - o.event_time_utc))                     as time_diff_s,
        st_distance(st_makepoint(o.lon, o.lat)::geography, st_makepoint(i.lon, i.lat)::geography) as distance_m
    from open_feeds as o
    join inatews as i
        on i.event_time_utc between o.event_time_utc - make_interval(secs => {{ var('match_max_seconds') }})
                                and o.event_time_utc + make_interval(secs => {{ var('match_max_seconds') }})
    where st_dwithin(st_makepoint(o.lon, o.lat)::geography, st_makepoint(i.lon, i.lat)::geography,
                     {{ var('match_max_km') }} * 1000)
),

twins as (
    select bmkg_event_id, inatews_event_id
    from (
        select
            *,
            row_number() over (partition by bmkg_event_id order by time_diff_s, distance_m, inatews_event_id) as rank_for_feed,
            row_number() over (partition by inatews_event_id order by time_diff_s, distance_m, bmkg_event_id) as rank_for_inatews
        from twin_candidates
    ) as ranked
    where rank_for_feed = 1 and rank_for_inatews = 1
),

feed_quakes as (
    select
        o.bmkg_event_id,                                        -- stays the feed's origin time, whatever the twin says
        i.inatews_event_id,
        coalesce(i.event_time_utc, o.event_time_utc)            as event_time_utc,
        coalesce(i.lat, o.lat)                                  as lat,
        coalesce(i.lon, o.lon)                                  as lon,
        coalesce(i.depth_km, o.depth_km)                        as depth_km,
        coalesce(i.magnitude, o.magnitude)                      as magnitude,
        o.region_description,
        o.felt_description,
        o.tsunami_potential,
        o.feeds || case when i.inatews_event_id is not null then ',inatews' else '' end as feeds
    from open_feeds as o
    left join twins as t using (bmkg_event_id)
    left join inatews as i using (inatews_event_id)
    where i.withdrawn is not true
)

select *
from feed_quakes
where {{ in_area('lat', 'lon', margin=var('bmkg_area_margin')) }}

union all

select
    'inatews-' || i.inatews_event_id    as bmkg_event_id,
    i.inatews_event_id,
    i.event_time_utc,
    i.lat,
    i.lon,
    i.depth_km,
    i.magnitude,
    i.region_description,
    null                                as felt_description,
    null                                as tsunami_potential,
    'inatews'                           as feeds
from inatews as i
where not i.withdrawn
  and not exists (select 1 from twins as t where t.inatews_event_id = i.inatews_event_id)
  and {{ in_area('i.lat', 'i.lon') }}
