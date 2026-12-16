-- USGS sometimes changes an event's preferred id; its 'ids' property lists all of them.
-- If an old and a new id of the same quake were both stored, the quake would be counted twice.
with aliases as (
    select r.event_id, alias
    from {{ source('raw', 'usgs_events') }} as r
    cross join lateral unnest(string_to_array(trim(both ',' from r.payload -> 'properties' ->> 'ids'), ',')) as alias
)

select a.event_id, a.alias as also_stored_as
from aliases as a
join {{ source('raw', 'usgs_events') }} as other on other.event_id = a.alias   -- primary-key lookup
where a.alias <> a.event_id
