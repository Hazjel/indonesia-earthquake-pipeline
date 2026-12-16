-- For quakes in both catalogues: how far apart are the two magnitudes, by USGS magnitude type?
select
    usgs_magnitude_type,
    count(*)                                                   as pasangan,
    round(avg(magnitude_diff_bmkg_minus_usgs)::numeric, 2)     as rata2_selisih_bmkg_minus_usgs,
    round(max(abs(magnitude_diff_bmkg_minus_usgs))::numeric, 1) as selisih_terbesar,
    round(avg(source_time_diff_s)::numeric, 1)                 as rata2_selisih_waktu_detik,
    round(avg(source_distance_km)::numeric)                    as rata2_jarak_pusat_km
from {{ ref('fct_earthquakes') }}
where in_usgs and in_bmkg
group by 1
order by pasangan desc
