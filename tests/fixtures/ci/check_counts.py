"""Fail unless the warehouse holds exactly the sample data (used by CI after each load and after dbt).

    uv run python tests/fixtures/ci/check_counts.py raw        # rows per source / BMKG feed
    uv run python tests/fixtures/ci/check_counts.py published  # earthquakes the dashboard would show

Exact numbers, not "the same as before": a load that silently loaded nothing would also be "the same".
"""

import os
import sys

import psycopg

from quake import dashboard

EXPECTED = {
    "raw": {"usgs": 8, "autogempa": 1, "gempadirasakan": 15, "gempaterkini": 17, "inatews": 8},
    # 5 USGS quakes (one of them also in BMKG) + 26 quakes only the BMKG feeds have + 2 only InaTEWS has.
    # (Another InaTEWS quake is the twin of a feed quake: one row, the feed's id and text, the catalogue's numbers.)
    # raw has rows that must not be counted: three old ids of quakes USGS renamed or merged, two quakes BMKG withdrew
    # (one of them also in two feeds), and quakes outside the area. The quake in both sources is a renamed one: it
    # must be matched under its newest id.
    "published": {"earthquakes": 33, "in_both_sources": 1, "bmkg_only": 28, "newest_ids": 2, "inatews_twins": 1,
                  "exact_twins": 1, "nearest_city": 1},
}
QUERIES = {
    "raw": """
        select 'usgs', count(*) from raw.usgs_events
        union all
        select feed, count(*) from raw.bmkg_events group by feed
        union all
        select 'inatews', count(*) from raw.inatews_events
    """,
    "published": """
        select 'earthquakes', count(*) from published.fct_earthquakes
        union all
        select 'in_both_sources', count(*) from published.fct_earthquakes where in_usgs and in_bmkg
        union all
        select 'bmkg_only', count(*) from published.fct_earthquakes where in_bmkg and not in_usgs
        union all
        select 'newest_ids', count(*) from published.fct_earthquakes
        where earthquake_id = 'us7000newer' and in_bmkg or earthquake_id = 'us2000merge' and magnitude = 5.1
        union all
        select 'inatews_twins', count(*) from analytics_intermediate.int_bmkg__events where feeds like '%,inatews'
        union all
        select 'exact_twins', count(*) from analytics_intermediate.int_bmkg__events
        where (bmkg_event_id, inatews_event_id, event_time_utc, lat, lon, depth_km, magnitude, region_description) = (
            'bmkg-20261212T112037', 'bmg2026yhfa', '2026-12-12 11:20:40.464Z', 2.98, 126.84, 65, 5.6,
            '111 km Tenggara MELONGUANE-SULUT')
        union all  -- the same quake: BMKG's own words above, from an older position, and ours
        select 'nearest_city', count(*) from published.fct_earthquakes
        where (lat, lon, nearest_city_km, nearest_city_direction, nearest_city)
            = (2.98, 126.84, 114.1, 'selatan', 'Melonguane')
    """,
}

if __name__ == "__main__":
    layer = sys.argv[1]
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        found = dict(conn.execute(QUERIES[layer]).fetchall())
        if layer == "published":  # the dashboard's own queries: they must fit the tables dbt made
            assert len(dashboard.load_snapshot(conn)["facts"]) == EXPECTED[layer]["earthquakes"]
    print(f"{layer}: {found}")
    if found != EXPECTED[layer]:
        sys.exit(f"expected {EXPECTED[layer]}")
