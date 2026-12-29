-- Every InaTEWS quake ends up in int_bmkg__events at most once: as the twin of a quake from the open-data feeds
-- (anywhere), or as its own row. Inside the project area it must appear exactly once, so a lost or doubled quake
-- would stop the build. Outside the area it appears only as a twin. A quake that BMKG withdrew must not appear.
select i.inatews_event_id, count(b.bmkg_event_id) as rows_in_bmkg
from {{ ref('stg_inatews__events') }} as i
left join {{ ref('int_bmkg__events') }} as b using (inatews_event_id)
group by i.inatews_event_id, i.lat, i.lon, i.withdrawn
having count(b.bmkg_event_id) > case when i.withdrawn then 0 else 1 end
    or (count(b.bmkg_event_id) = 0 and not i.withdrawn
        and {{ in_area('i.lat', 'i.lon') }})   -- the area kept in int_bmkg__events
