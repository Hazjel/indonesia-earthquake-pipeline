select u.usgs_event_id, count(f.earthquake_id) as rows_in_fact
from {{ ref('stg_usgs__events') }} as u
left join {{ ref('fct_earthquakes') }} as f using (usgs_event_id)
where u.event_type = 'earthquake'
group by u.usgs_event_id
having count(f.earthquake_id) <> 1
