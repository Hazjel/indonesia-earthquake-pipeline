{{ config(severity='warn') }}
-- An outdated USGS row (not kept in stg_usgs__events) that lists ids of two kept rows. Either USGS split one event
-- into two quakes, and both are right, or it changed the id of one quake twice, and that quake is counted twice.
-- Not seen so far; this warns so a person can look, instead of the model guessing.
with ids as (
    {{ usgs_ids() }}
),

marked as (
    select ids.event_id, ids.id, k.usgs_event_id is not null as is_kept
    from ids
    left join {{ ref('stg_usgs__events') }} as k on k.usgs_event_id = ids.event_id
)

select o.event_id as outdated_row, array_agg(distinct k.event_id) as kept_rows
from marked as o
join marked as k using (id)
where not o.is_kept and k.is_kept
group by o.event_id
having count(distinct k.event_id) > 1
