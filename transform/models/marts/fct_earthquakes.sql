-- One row per earthquake (USGS and BMKG records of the same quake are merged into one row).
-- Grain: earthquake. Keys: province_iso -> dim_province, event_date_wib -> dim_date,
-- primary_source -> dim_source.
-- The quake's attributes come from int_earthquakes__unified; its location from the incremental
-- int_earthquakes__located, joined on id AND coordinates, so a location computed for old coordinates
-- can never be shown with new ones (tests/assert_every_quake_located.sql checks none is missing).
select
    u.earthquake_id,
    usgs_event_id,
    bmkg_event_id,
    usgs_event_id is not null                                   as in_usgs,
    bmkg_event_id is not null                                   as in_bmkg,
    primary_source,

    event_time_utc,
    (event_time_utc at time zone 'Asia/Jakarta')::date          as event_date_wib,

    u.lat,
    u.lon,
    st_setsrid(st_makepoint(u.lon, u.lat), 4326)                as geom,
    depth_km,
    case
        when depth_km < 70  then 'dangkal'      -- shallow: usually the most damaging
        when depth_km < 300 then 'menengah'
        when depth_km >= 300 then 'dalam'
    end                                                         as depth_class,

    magnitude,                                                  -- BMKG's when available, else USGS's
    magnitude_type,                                             -- null for BMKG (not published)
    case
        when magnitude >= 8 then 'sangat besar'
        when magnitude >= 7 then 'besar'
        when magnitude >= 6 then 'kuat'
        when magnitude >= 5 then 'sedang'
        when magnitude >= 4 then 'ringan'
        when magnitude >= 3 then 'minor'
        when magnitude is not null then 'mikro'
    end                                                         as magnitude_class,  -- USGS classes, Indonesian labels
    usgs_magnitude,
    usgs_magnitude_type,
    bmkg_magnitude,
    bmkg_magnitude - usgs_magnitude                             as magnitude_diff_bmkg_minus_usgs,
    source_time_diff_s,
    source_distance_km,

    location_type,
    province_iso,
    l.country_code,
    c.country_name_id,                                          -- e.g. "Filipina", for quakes outside Indonesia
    round(distance_to_land_km::numeric, 1)                      as distance_to_land_km,
    nearest_city,                                               -- the nearest Indonesian one, also for quakes abroad
    round(nearest_city_km::numeric, 1)                          as nearest_city_km,
    nearest_city_direction,                                     -- of the quake, seen from the city: "barat daya"

    -- true = someone reported feeling it (BMKG felt description or USGS "Did You Feel It?" responses).
    -- false only means no report reached these sources, NOT that the quake was not felt.
    nullif(trim(felt_description), '') is not null
        or coalesce(felt_reports, 0) > 0                        as has_felt_report,
    felt_description,
    felt_reports,
    tsunami_potential,
    is_large_ocean_event,
    pager_alert,
    bmkg_region_description,
    usgs_place
from {{ ref('int_earthquakes__unified') }} as u
join {{ ref('int_earthquakes__located') }} as l
    on l.earthquake_id = u.earthquake_id and l.lat = u.lat and l.lon = u.lon
left join {{ ref('stg_geo__countries') }} as c
    on c.country_code = l.country_code
