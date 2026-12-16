-- The location model is incremental, and the fact table joins it on id AND coordinates.
-- Every quake must have a location for its current coordinates, computed with the current maps and rules,
-- or it would silently drop out of the facts or carry a stale location...
select 'missing or stale' as problem, u.earthquake_id
from {{ ref('int_earthquakes__unified') }} as u
where not exists (
    select 1 from {{ ref('int_earthquakes__located') }} as l
    where l.earthquake_id = u.earthquake_id and l.lat = u.lat and l.lon = u.lon
      and l.rules_version = {{ location_rules_version() }}
)

union all

-- ...and no location may be left for a quake that no longer exists (the post-hook removes those).
select 'orphan', l.earthquake_id
from {{ ref('int_earthquakes__located') }} as l
where not exists (select 1 from {{ ref('int_earthquakes__unified') }} as u where u.earthquake_id = l.earthquake_id)
