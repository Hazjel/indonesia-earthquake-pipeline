{#- A fingerprint of the data a location depends on besides the quake's own coordinates: every province and
    country (code + exact geometry), the offshore distance rule and the list of cities. int_earthquakes__located
    stores it per row; when anything in it changes (a new map, an area removed by hand, another distance), every
    quake is located again. Each part is labelled and never NULL, so two different inputs cannot collide.
    It does not cover the SQL of the model itself: after changing that, run `quake transform --full-refresh`
    (the weekly DAG does so anyway). -#}
{% macro location_rules_version() -%}
md5(
    'offshore_max_km=' || '{{ var("offshore_max_km") }}'
    || '|provinces=' || coalesce((
        select string_agg(iso_code || ':' || md5(st_asbinary(geom)), ',' order by iso_code)
        from {{ source('raw', 'provinces') }}), 'none')
    || '|countries=' || coalesce((
        select string_agg(code || ':' || md5(st_asbinary(geom)), ',' order by code)
        from {{ source('raw', 'countries') }}), 'none')
    || '|cities=' || coalesce((
        select string_agg(c::text, ',' order by c.geoname_id)
        from {{ ref('cities') }} as c), 'none')
)
{%- endmacro %}
