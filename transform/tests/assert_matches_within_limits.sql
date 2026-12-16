select *
from {{ ref('int_usgs_bmkg__matches') }}
where time_diff_s > {{ var('match_max_seconds') }}
   or distance_km > {{ var('match_max_km') }}
