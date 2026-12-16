-- Months with unusually many quakes (more than twice the median month): usually an aftershock sequence.
with monthly as (
    select d.year_month, count(*) as gempa
    from {{ ref('fct_earthquakes') }} as f
    join {{ ref('dim_date') }} as d on d.date_day = f.event_date_wib
    group by 1
),
typical as (
    select percentile_cont(0.5) within group (order by gempa) as median_bulan from monthly
)
select m.year_month as bulan, m.gempa, round(t.median_bulan) as median_bulan
from monthly as m cross join typical as t
where m.gempa > 2 * t.median_bulan
order by m.gempa desc
