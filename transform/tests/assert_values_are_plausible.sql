-- Magnitudes, depths and positions outside physical or project limits mean a parsing or unit error.
select earthquake_id, magnitude, depth_km, lat, lon
from {{ ref('fct_earthquakes') }}
where magnitude not between -1 and 10
   or depth_km not between -5 and 800
   or not {{ in_area('lat', 'lon', margin=var('bmkg_area_margin')) }}   -- what int_bmkg__events keeps
