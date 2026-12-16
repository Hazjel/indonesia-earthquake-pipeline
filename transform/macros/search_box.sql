{#- A lon/lat box around `point` that contains every location within `metres` of it.
    Deliberately a little too large: 110 km per degree of latitude (the real value is 110.6 km or more),
    and 111.32 km x cos(latitude) per degree of longitude at the box's highest latitude (the real value is larger). -#}
{% macro search_box(point, metres) -%}
st_expand(
    {{ point }},
    {{ metres }} / (111320.0 * cos(radians(least(89.0, abs(st_y({{ point }})) + {{ metres }} / 110000.0)))),
    {{ metres }} / 110000.0
)
{%- endmacro %}
