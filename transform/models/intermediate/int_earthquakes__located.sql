-- Where each earthquake is, relative to Indonesia (84% of them are at sea):
--   land        inside an Indonesian province polygon                 -> that province
--   foreign     on another country's land, or at sea but closer to another country's land
--   sea         at sea, nearest land is Indonesian, within var('offshore_max_km') (200 nautical miles)
--                                                                      -> the nearest province
--   open_ocean  at sea, farther than that from any land
-- Province polygons win where the two boundary files overlap (Papua-PNG and Timor borders).
--
-- Performance: point-in-polygon and "nearest polygon" (<->) use the GiST indexes on raw.provinces and
-- raw.countries, so the polygon tables are queried directly instead of through CTEs. Distances are
-- computed only for quakes at sea, and only against countries near Indonesia.
-- "Nearest" ranks polygons by lon/lat degrees; near the equator that gives the same order as kilometres,
-- and the reported distances are measured in kilometres.
with quakes as (
    select *, st_setsrid(st_makepoint(lon, lat), 4326) as point
    from {{ ref('int_earthquakes__unified') }}
),

on_land as (
    select
        q.earthquake_id,
        q.point,
        (select p.province_iso from {{ ref('stg_geo__provinces') }} as p
          where st_intersects(p.geom, q.point) limit 1)                                   as land_province,
        (select c.country_code from {{ ref('stg_geo__countries') }} as c
          where st_intersects(c.geom, q.point) limit 1)                                   as land_country
    from quakes as q
),

measured as (
    select
        l.*,
        np.province_iso                                                                   as nearest_province,
        np.km                                                                             as province_km,
        nc.country_code                                                                   as nearest_country,
        nc.km                                                                             as country_km
    from on_land as l
    left join lateral (
        select p.province_iso, st_distance(p.geom::geography, l.point::geography) / 1000 as km
        from {{ ref('stg_geo__provinces') }} as p
        where l.land_province is null and l.land_country is null      -- at sea only
        order by p.geom <-> l.point
        limit 1
    ) as np on true
    left join lateral (
        select c.country_code, st_distance(c.geom::geography, l.point::geography) / 1000 as km
        from {{ ref('stg_geo__countries') }} as c
        where l.land_province is null and l.land_country is null
          and c.geom && st_makeenvelope(85, -25, 155, 20, 4326)       -- neighbours only, not the whole world
        order by c.geom <-> l.point
        limit 1
    ) as nc on true
),

classified as (
    select
        *,
        case
            when land_province is not null                         then 'land'
            when land_country is not null                          then 'foreign'
            when country_km < province_km                          then 'foreign'
            when province_km <= {{ var('offshore_max_km') }}        then 'sea'
            else 'open_ocean'
        end as location_type
    from measured
)

select
    q.*,
    c.location_type,
    case
        when c.location_type = 'land' then c.land_province
        when c.location_type = 'sea'  then c.nearest_province
    end                                                     as province_iso,
    case
        when c.location_type = 'foreign' then coalesce(c.land_country, c.nearest_country)
    end                                                     as country_code,
    coalesce(least(c.province_km, c.country_km), 0)         as distance_to_land_km   -- 0 on land
from quakes as q
join classified as c using (earthquake_id)
