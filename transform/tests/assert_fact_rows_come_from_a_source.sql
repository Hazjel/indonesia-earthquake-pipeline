-- The other direction of the "appears once" tests: every fact row must come from a real USGS and/or
-- BMKG record, with its id and source flags consistent.
select f.earthquake_id, f.usgs_event_id, f.bmkg_event_id, f.in_usgs, f.in_bmkg, f.primary_source
from {{ ref('fct_earthquakes') }} as f
where (f.usgs_event_id is null and f.bmkg_event_id is null)
   or f.earthquake_id is distinct from coalesce(f.usgs_event_id, f.bmkg_event_id)
   or f.in_usgs is distinct from (f.usgs_event_id is not null)
   or f.in_bmkg is distinct from (f.bmkg_event_id is not null)
   or f.primary_source is distinct from case when f.in_bmkg then 'BMKG' else 'USGS' end
   or (f.usgs_event_id is not null
       and not exists (select 1 from {{ ref('stg_usgs__events') }} as u
                       where u.usgs_event_id = f.usgs_event_id and u.event_type = 'earthquake'))
   or (f.bmkg_event_id is not null
       and not exists (select 1 from {{ ref('int_bmkg__events') }} as b where b.bmkg_event_id = f.bmkg_event_id))
