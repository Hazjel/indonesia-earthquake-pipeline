"""Fail unless the warehouse holds exactly the sample data (used by CI after each load and after dbt).

    uv run python tests/fixtures/ci/check_counts.py raw        # rows per source / BMKG feed
    uv run python tests/fixtures/ci/check_counts.py published  # earthquakes the dashboard would show

Exact numbers, not "the same as before": a load that silently loaded nothing would also be "the same".
"""

import os
import sys

import psycopg

EXPECTED = {
    "raw": {"usgs": 5, "autogempa": 1, "gempadirasakan": 15, "gempaterkini": 15},
    # 5 USGS quakes (one of them also in BMKG) + 27 quakes only BMKG has
    "published": {"earthquakes": 32, "in_both_sources": 1, "bmkg_only": 27},
}
QUERIES = {
    "raw": """
        select 'usgs', count(*) from raw.usgs_events
        union all
        select feed, count(*) from raw.bmkg_events group by feed
    """,
    "published": """
        select 'earthquakes', count(*) from published.fct_earthquakes
        union all
        select 'in_both_sources', count(*) from published.fct_earthquakes where in_usgs and in_bmkg
        union all
        select 'bmkg_only', count(*) from published.fct_earthquakes where in_bmkg and not in_usgs
    """,
}

if __name__ == "__main__":
    layer = sys.argv[1]
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        found = dict(conn.execute(QUERIES[layer]).fetchall())
    print(f"{layer}: {found}")
    if found != EXPECTED[layer]:
        sys.exit(f"expected {EXPECTED[layer]}")
