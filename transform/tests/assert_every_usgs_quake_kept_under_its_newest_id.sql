-- raw can hold a USGS quake under an old and a new id. stg_usgs__events must keep every quake (none lost), and only
-- its current row (none counted twice). Current = no other row that lists one of the same ids is newer; written
-- here from raw and in another way than in the model, so a mistake there shows.
with ids as (
    {{ usgs_ids() }}
),

ranked as (
    select event_id, rank() over (partition by id order by updated_utc desc, fetched desc, event_id desc) as place
    from ids
),

current_rows as (
    select event_id from ranked group by event_id having max(place) = 1
)

select coalesce(c.event_id, k.usgs_event_id) as event_id,
       case when k.usgs_event_id is null then 'lost' else 'outdated' end as problem
from current_rows as c
full join {{ ref('stg_usgs__events') }} as k on k.usgs_event_id = c.event_id
where c.event_id is null or k.usgs_event_id is null
