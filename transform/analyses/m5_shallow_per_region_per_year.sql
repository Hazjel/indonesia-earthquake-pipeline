-- Which island groups get the most potentially damaging quakes, year by year?
-- "Potentially damaging" here: magnitude 5 or more AND shallow (< 70 km).
select
    coalesce(p.region, 'Di luar provinsi Indonesia') as wilayah,
    d.year                                            as tahun,
    count(*)                                          as gempa_m5_dangkal
from {{ ref('fct_earthquakes') }} as f
join {{ ref('dim_date') }} as d on d.date_day = f.event_date_wib
left join {{ ref('dim_province') }} as p using (province_iso)
where f.magnitude >= 5 and f.depth_class = 'dangkal'
group by 1, 2
order by 1, 2
