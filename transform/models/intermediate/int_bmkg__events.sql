-- One row per BMKG quake. The same quake can appear in several feeds (gempaterkini, gempadirasakan,
-- autogempa) with the same origin time: the most recently captured snapshot gives the numbers, and each
-- feed adds what only it has (felt description from the felt feeds, tsunami potential from gempaterkini).
-- Known limit: the origin time is the identity. If BMKG revised a quake's time by a few seconds while an
-- old copy is still in another feed, it would appear twice; tests/warn_bmkg_quakes_close_together.sql
-- reports such pairs instead of guessing which ones are the same quake.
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
        max(felt_description)                                   as felt_description,
        max(potential_note) filter (where feed = 'gempaterkini') as tsunami_potential,
        string_agg(feed, ',' order by feed)                     as feeds
    from snapshots
    group by event_time_utc
)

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
