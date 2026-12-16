-- One row per calendar day in WIB (UTC+7). Quakes are stored in UTC; their date in the fact table is the
-- WIB date, as Indonesian reports use it. The range covers var('start_date') to tomorrow, widened to any
-- quake outside it (e.g. a backfill that starts before 2016), so every fact row has its date.
with bounds as (
    select
        least(date '{{ var("start_date") }}', min((event_time_utc at time zone 'Asia/Jakarta')::date)) as first_day,
        greatest((now() at time zone 'Asia/Jakarta')::date + 1,
                 max((event_time_utc at time zone 'Asia/Jakarta')::date))                         as last_day
    from {{ ref('int_earthquakes__unified') }}
),

days as (
    select generate_series(first_day, last_day, interval '1 day')::date as date_day
    from bounds
)

select
    date_day,
    extract(year from date_day)::int                         as year,
    extract(quarter from date_day)::int                      as quarter,
    extract(month from date_day)::int                        as month,
    (array['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
           'Agustus', 'September', 'Oktober', 'November', 'Desember'])[extract(month from date_day)::int]
                                                             as month_name,
    to_char(date_day, 'YYYY-MM')                             as year_month,
    extract(isodow from date_day)::int                       as iso_day_of_week,   -- 1 = Monday
    extract(isodow from date_day) in (6, 7)                  as is_weekend
from days
