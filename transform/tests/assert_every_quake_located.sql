-- The location model is incremental, and the fact table joins it on id AND coordinates.
-- Every quake must have a location for its current coordinates, or it would silently drop out of the facts.
select u.earthquake_id, u.lat, u.lon
from {{ ref('int_earthquakes__unified') }} as u
where not exists (
    select 1 from {{ ref('int_earthquakes__located') }} as l
    where l.earthquake_id = u.earthquake_id and l.lat = u.lat and l.lon = u.lon
)
