{#- A fingerprint of everything a location depends on besides the quake's own coordinates: every province
    and country (code + exact geometry) and the offshore distance rule. int_earthquakes__located stores it
    per row; when anything in it changes (a new map, an area removed by hand, a changed rule), every quake
    is located again. Each part is labelled and never NULL, so two different inputs cannot collide. -#}
{% macro location_rules_version() -%}
md5(
    'offshore_max_km=' || '{{ var("offshore_max_km") }}'
    || '|provinces=' || coalesce((
        select string_agg(iso_code || ':' || md5(st_asbinary(geom)), ',' order by iso_code)
        from {{ source('raw', 'provinces') }}), 'none')
    || '|countries=' || coalesce((
        select string_agg(code || ':' || md5(st_asbinary(geom)), ',' order by code)
        from {{ source('raw', 'countries') }}), 'none')
)
{%- endmacro %}
