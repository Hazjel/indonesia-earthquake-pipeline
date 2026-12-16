-- The 34 provinces of the 2017 boundary file, with Indonesian names and main island group.
select
    p.province_iso,
    n.province_name,
    n.region,
    p.province_name_en,
    round((st_area(p.geom::geography) / 1e6)::numeric)    as area_km2,
    p.geom
from {{ ref('stg_geo__provinces') }} as p
join {{ ref('province_names') }}       as n on n.iso_code = p.province_iso
