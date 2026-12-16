-- Merging must neither lose nor duplicate a BMKG quake.
select b.bmkg_event_id, count(f.earthquake_id) as rows_in_fact
from {{ ref('int_bmkg__events') }} as b
left join {{ ref('fct_earthquakes') }} as f using (bmkg_event_id)
group by b.bmkg_event_id
having count(f.earthquake_id) <> 1
