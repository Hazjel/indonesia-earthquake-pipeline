-- The other direction of the "appears once" tests: every fact row must come from USGS and/or BMKG,
-- with its id and source flags consistent.
select earthquake_id, usgs_event_id, bmkg_event_id, in_usgs, in_bmkg, primary_source
from {{ ref('fct_earthquakes') }}
where (usgs_event_id is null and bmkg_event_id is null)
   or earthquake_id <> coalesce(usgs_event_id, bmkg_event_id)
   or in_usgs <> (usgs_event_id is not null)
   or in_bmkg <> (bmkg_event_id is not null)
   or primary_source <> case when in_bmkg then 'BMKG' else 'USGS' end
