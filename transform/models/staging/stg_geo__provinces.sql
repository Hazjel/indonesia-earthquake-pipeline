select
    iso_code    as province_iso,
    name        as province_name_en,
    geom
from {{ source('raw', 'provinces') }}
