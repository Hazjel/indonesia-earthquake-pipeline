{#- A fingerprint of everything a location depends on besides the quake's own coordinates: the two map
    snapshots (content hash taken from their landed file names) and the offshore distance rule.
    int_earthquakes__located stores it per row; when it changes, every quake is located again. -#}
{% macro location_rules_version() -%}
md5(concat_ws('|',
    '{{ var("offshore_max_km") }}',
    (select string_agg(distinct substring(source_file from '_([0-9a-f]{12})\.json$'), ',')
       from {{ source('raw', 'provinces') }}),
    (select string_agg(distinct substring(source_file from '_([0-9a-f]{12})\.json$'), ',')
       from {{ source('raw', 'countries') }})
))
{%- endmacro %}
