{{
    config(
        materialized='incremental',
        unique_key='earthquake_id',
        on_schema_change='fail',
        post_hook="delete from {{ this }} as l where not exists (select 1 from {{ ref('int_earthquakes__unified') }} as u where u.earthquake_id = l.earthquake_id)"
    )
}}
-- Incremental: locating a quake is the slow part of the whole build (polygon distances), so a normal run
-- only locates quakes that are new, whose coordinates changed, or whose stored result was computed with
-- other maps or rules (rules_version, see macros/location_rules_version.sql); the rest keep their result.
-- The post-hook drops rows for quakes that no longer exist (e.g. a BMKG-only quake that got matched to
-- USGS and so changed id). If the columns of this model change, the incremental run fails on purpose
-- (on_schema_change='fail'): run `quake transform --full-refresh`.
--
-- Where each earthquake is, relative to Indonesia (84% of them are at sea). Rules, in this order:
--   land        inside an Indonesian province polygon                 -> that province
--   foreign     inside another country's land polygon
--   open_ocean  at sea, more than var('offshore_max_km') (200 nautical miles) from any land
--   foreign     at sea, closer to another country's land than to Indonesia's
--   sea         at sea, nearest land is Indonesian                    -> the nearest province
-- Province polygons win where the two boundary files overlap (Papua-PNG and Timor borders); a point on
-- the border of two polygons gets the one with the lowest code, so the result is deterministic.
--
-- Nearest polygon, in kilometres on the curved earth. The geometry index ranks polygons by lon/lat
-- degrees (<->), which is fast but can put a slightly farther polygon first. So: (1) the nearest polygon by
-- degrees gives an upper bound in metres; (2) ST_DWithin on geography (with its own index) collects every
-- polygon within that bound, using the same distance it is ranked by, so none can be missed; (3) the
-- closest in km wins. Distances are computed only for quakes at sea, and only against countries near
-- Indonesia.
--
-- Every quake also gets the nearest Indonesian city ("43 km barat daya Ruteng"), wherever it is: people know a city
-- better than coordinates, and BMKG describes a quake the same way. There are only 501, so each one is measured.
with quakes as (
    select u.earthquake_id, u.lat, u.lon, st_setsrid(st_makepoint(u.lon, u.lat), 4326) as point
    from {{ ref('int_earthquakes__unified') }} as u
    {% if is_incremental() %}
    {#- A table built before rules_version existed would fail below with a confusing "column does not exist". -#}
    {% if 'rules_version' not in adapter.get_columns_in_relation(this) | map(attribute='name') | list %}
        {{ exceptions.raise_compiler_error(this ~ " predates rules_version: run `quake transform --full-refresh` once") }}
    {% endif %}
    where not exists (
        select 1 from {{ this }} as done
        where done.earthquake_id = u.earthquake_id and done.lat = u.lat and done.lon = u.lon
          and done.rules_version = {{ location_rules_version() }}
    )
    {% endif %}
),

on_land as (
    select
        q.earthquake_id,
        q.point,
        (select p.province_iso from {{ ref('stg_geo__provinces') }} as p
          where st_intersects(p.geom, q.point) order by p.province_iso limit 1)          as land_province,
        (select c.country_code from {{ ref('stg_geo__countries') }} as c
          where st_intersects(c.geom, q.point) order by c.country_code limit 1)          as land_country
    from quakes as q
),

measured as (
    select
        l.*,
        np.province_iso                                                                  as nearest_province,
        np.km                                                                            as province_km,
        nc.country_code                                                                  as nearest_country,
        nc.km                                                                            as country_km
    from on_land as l
    left join lateral (
        select p.province_iso, st_distance(p.geom::geography, l.point::geography) / 1000 as km
        from (
            select st_distance(f.geom::geography, l.point::geography) + 1 as bound_m   -- +1 m: rounding slack
            from {{ ref('stg_geo__provinces') }} as f
            where l.land_province is null and l.land_country is null                  -- at sea only
            order by f.geom <-> l.point
            limit 1
        ) as bound
        join {{ ref('stg_geo__provinces') }} as p
            on st_dwithin(p.geom::geography, l.point::geography, bound.bound_m)
        order by km, p.province_iso
        limit 1
    ) as np on true
    left join lateral (
        select c.country_code, st_distance(c.geom::geography, l.point::geography) / 1000 as km
        from (
            select st_distance(f.geom::geography, l.point::geography) + 1 as bound_m
            from {{ ref('stg_geo__countries') }} as f
            where l.land_province is null and l.land_country is null
              and f.geom && st_makeenvelope(85, -25, 155, 20, 4326)       -- neighbours only, not the whole world
            order by f.geom <-> l.point
            limit 1
        ) as bound
        join {{ ref('stg_geo__countries') }} as c
            on  c.geom && st_makeenvelope(85, -25, 155, 20, 4326)
            and st_dwithin(c.geom::geography, l.point::geography, bound.bound_m)
        order by km, c.country_code
        limit 1
    ) as nc on true
),

classified as (
    select
        *,
        case
            when land_province is not null                                       then 'land'
            when land_country is not null                                        then 'foreign'
            when least(province_km, country_km) > {{ var('offshore_max_km') }}   then 'open_ocean'
            when coalesce(country_km, 'infinity') < coalesce(province_km, 'infinity') then 'foreign'
            else 'sea'
        end as location_type
    from measured
)

select
    q.earthquake_id,
    q.lat,                                                  -- the coordinates this result belongs to
    q.lon,
    {{ location_rules_version() }}                          as rules_version,
    c.location_type,
    case
        when c.location_type = 'land' then c.land_province
        when c.location_type = 'sea'  then c.nearest_province
    end                                                     as province_iso,
    case
        when c.location_type = 'foreign' then coalesce(c.land_country, c.nearest_country)
    end                                                     as country_code,
    coalesce(least(c.province_km, c.country_km), 0)         as distance_to_land_km,  -- 0 on land
    city.city                                               as nearest_city,
    city.km                                                 as nearest_city_km,
    (array['utara', 'timur laut', 'timur', 'tenggara', 'selatan', 'barat daya', 'barat', 'barat laut'])[
        1 + floor(degrees(coalesce(st_azimuth(city.point, q.point::geography), 0)) / 45 + 0.5)::int % 8
    ]                                                       as nearest_city_direction   -- from the city to the quake
from quakes as q
join classified as c using (earthquake_id)
cross join lateral (
    select n.city, n.point, st_distance(n.point, q.point::geography) / 1000 as km
    from (select city, geoname_id, st_makepoint(lon, lat)::geography as point from {{ ref('cities') }}) as n
    order by km, n.geoname_id
    limit 1
) as city
