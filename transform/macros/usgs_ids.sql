{#- One row per raw USGS row and id it goes by: its own plus those in the payload's 'ids' (",us7000abcd,at00xyz,").
    fetched: the landed file it came from, whose name starts with the time of the request (2026-12-29/052301_...).
    USGS lists the M4.8 of 2023-05-06 19:38:56 UTC twice, under ids that do not mention each other (2 s and 7 km apart,
    still so on 2026-12-30). It revised only the first, so the second is added to that one's ids by hand here.
    tests/warn_usgs_quakes_close_together.sql reports the next such pair. -#}
{% macro usgs_ids() -%}
select distinct event_id, updated_utc, substring(source_file from '[^/]+/[^/]+$') as fetched, unnest(array_append(
        string_to_array(trim(both ',' from payload -> 'properties' ->> 'ids'), ','), event_id)
        || case when event_id = 'us6000ka2x' then array['usd000jl9n'] end) as id
    from {{ source('raw', 'usgs_events') }}
{%- endmacro %}
