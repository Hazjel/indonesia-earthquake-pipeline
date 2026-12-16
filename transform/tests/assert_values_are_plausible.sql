-- Magnitudes, depths and positions outside physical or project limits mean a parsing or unit error.
select earthquake_id, magnitude, depth_km, lat, lon
from {{ ref('fct_earthquakes') }}
where magnitude not between -1 and 10
   or depth_km not between -5 and 800
   or lat not between -12 and 7.5        -- the USGS query box (-11 .. 6.5) plus 1 degree for BMKG positions
   or lon not between 93 and 142.5
