-- The boundary file and the name seed must agree on all 34 provinces (an inner join would drop a mismatch silently).
select count(*) as provinces
from {{ ref('dim_province') }}
having count(*) <> 34
