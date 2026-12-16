-- Where each earthquake is, relative to Indonesia (84% of them are at sea). Rules, in this order:
--   land        inside an Indonesian province polygon                 -> that province
--   foreign     inside another country's land polygon
--   open_ocean  at sea, more than var('offshore_max_km') (200 nautical miles) from any land
--   foreign     at sea, closer to another country's land than to Indonesia's
--   sea         at sea, nearest land is Indonesian                    -> the nearest province
-- Province polygons win where the two boundary files overlap (Papua-PNG and Timor borders); a point on
-- the border of two polygons gets the one with the lowest code, so the result is deterministic.
--
-- Nearest polygon: the GiST index ranks polygons by lon/lat degrees (<->), which is fast but can put a
-- slightly farther polygon first. So the 3 nearest by degrees are measured in kilometres and the
-- closest in kilometres wins. Distances are computed only for quakes at sea, and only against
-- countries near Indonesia.
with quakes as (
    select *, st_setsrid(st_makepoint(lon, lat), 4326) as point
    from {{ ref('int_earthquakes__unified') }}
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
        select candidate.province_iso, st_distance(candidate.geom::geography, l.point::geography) / 1000 as km
        from (
            select p.province_iso, p.geom
            from {{ ref('stg_geo__provinces') }} as p
            where l.land_province is null and l.land_country is null      -- at sea only
            order by p.geom <-> l.point
            limit 3
        ) as candidate
        order by km, candidate.province_iso
        limit 1
    ) as np on true
    left join lateral (
        select candidate.country_code, st_distance(candidate.geom::geography, l.point::geography) / 1000 as km
        from (
            select c.country_code, c.geom
            from {{ ref('stg_geo__countries') }} as c
            where l.land_province is null and l.land_country is null
              and c.geom && st_makeenvelope(85, -25, 155, 20, 4326)       -- neighbours only, not the whole world
            order by c.geom <-> l.point
            limit 3
        ) as candidate
        order by km, candidate.country_code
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
            when country_km < province_km                                        then 'foreign'
            else 'sea'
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
