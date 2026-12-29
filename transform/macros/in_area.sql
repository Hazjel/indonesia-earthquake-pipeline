{#- True when a position is inside the project area: the box of the USGS query (AREA in src/quake/usgs.py),
    widened by `margin` degrees on every side. The model that drops quakes and the tests that check positions
    all use this one definition. If they disagreed, a single quake just outside the area would fail a blocking
    test on every build, and nothing would be published until someone fixed it by hand. -#}
{% macro in_area(lat, lon, margin=0) -%}
({{ lat }} between {{ -11 - margin }} and {{ 6.5 + margin }}
 and {{ lon }} between {{ 94 - margin }} and {{ 141.5 + margin }})
{%- endmacro %}
