-- ST_MakeValid can turn a broken polygon into an EMPTY one that is still "valid" and not null.
-- Such an area would silently match no earthquake, so every boundary must be non-empty with a real area.
select 'province' as kind, province_iso as code
from {{ ref('stg_geo__provinces') }}
where st_isempty(geom) or not st_isvalid(geom) or st_area(geom) <= 0

union all

select 'country', country_code
from {{ ref('stg_geo__countries') }}
where st_isempty(geom) or not st_isvalid(geom) or st_area(geom) <= 0
