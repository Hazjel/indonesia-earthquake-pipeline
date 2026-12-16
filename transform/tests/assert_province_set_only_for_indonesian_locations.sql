-- land/sea quakes must have a province; foreign ones a country; open_ocean neither.
select earthquake_id, location_type, province_iso, country_code
from {{ ref('fct_earthquakes') }}
where (location_type in ('land', 'sea')) <> (province_iso is not null)
   or (location_type = 'foreign') <> (country_code is not null)
