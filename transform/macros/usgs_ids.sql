{#- One row per raw USGS row and id it goes by: its own plus those in the payload's 'ids' (",us7000abcd,at00xyz,").
    fetched: the landed file it came from, whose name starts with the time of the request (2026-12-29/052301_...). -#}
{% macro usgs_ids() -%}
select distinct event_id, updated_utc, substring(source_file from '[^/]+/[^/]+$') as fetched, unnest(array_append(
        string_to_array(trim(both ',' from payload -> 'properties' ->> 'ids'), ','), event_id)) as id
    from {{ source('raw', 'usgs_events') }}
{%- endmacro %}
