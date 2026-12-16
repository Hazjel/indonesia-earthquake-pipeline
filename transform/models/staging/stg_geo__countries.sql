-- Other countries only: Indonesia itself is covered by the province polygons.
select
    code        as country_code,
    name        as country_name_en,
    name_id     as country_name_id,
    geom
from {{ source('raw', 'countries') }}
where code <> 'IDN'
