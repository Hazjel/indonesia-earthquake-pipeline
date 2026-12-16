-- USGS sometimes changes an event's preferred id; its 'ids' property lists all of them.
-- If an old and a new id of the same quake were both stored, the quake would be counted twice.
select u.usgs_event_id, other.event_id as also_stored_as
from {{ ref('stg_usgs__events') }} as u
join {{ source('raw', 'usgs_events') }} as raw_u on raw_u.event_id = u.usgs_event_id
join {{ source('raw', 'usgs_events') }} as other
    on other.event_id <> u.usgs_event_id
   and position(',' || other.event_id || ',' in raw_u.payload -> 'properties' ->> 'ids') > 0
