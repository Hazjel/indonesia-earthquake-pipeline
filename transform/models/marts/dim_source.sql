select source_key, organization, dataset, url, attribution
from {{ ref('data_sources') }}
