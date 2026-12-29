"""Put the small sample files into a landing zone, as if they had been fetched one an hour (used by CI).

    uv run python tests/fixtures/ci/land_samples.py <data dir>
    QUAKE_DATA_DIR=<data dir> uv run quake reload && uv run quake transform

The two maps are the real ones, simplified (provinces ~3 km, countries ~5 km), and only the neighbouring
countries the location rules need. Sources: geoBoundaries (© OpenStreetMap contributors, ODbL) and Natural Earth.
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from quake import raw

FIXTURES = Path(__file__).resolve().parents[1]
SAMPLES = [
    ("geoboundaries", "idn-adm1", FIXTURES / "ci" / "geoboundaries_idn_adm1_simplified.json"),
    ("naturalearth", "admin0-50m", FIXTURES / "ci" / "naturalearth_neighbours_simplified.json"),
    ("usgs", "sample", FIXTURES / "usgs_sample.json"),
    ("bmkg", "gempaterkini", FIXTURES / "bmkg_gempaterkini.json"),
    ("bmkg", "gempadirasakan", FIXTURES / "bmkg_gempadirasakan.json"),
    ("bmkg", "autogempa", FIXTURES / "bmkg_autogempa.json"),
    # 6 real InaTEWS quakes: 2 also in the feed samples, 2 only in InaTEWS, 2 far outside Indonesia (dropped)
    ("inatews", "live30event", FIXTURES / "inatews_live30event.xml"),
    # Normal events at the sources that must not stop the build (made-up copies of sample quakes). USGS gives one
    # quake a new preferred id twice, and merges another into an event without a later update time; BMKG's M5+ feed
    # lists a quake outside the project area (Mindanao), and one just inside it that the catalogue's newer position
    # puts outside. That later snapshot of the catalogue also misses two of the six quakes: BMKG has withdrawn them.
    # One of them is in two feeds, and has a neighbour (43 s, 134 km) that must not take its place.
    ("usgs", "update", FIXTURES / "ci" / "usgs_changed_id.json"),
    ("bmkg", "gempaterkini", FIXTURES / "ci" / "bmkg_gempaterkini_outside_area.json"),
    ("inatews", "live30event", FIXTURES / "ci" / "inatews_later_snapshot.xml"),
]

if __name__ == "__main__":
    data_dir, start = Path(sys.argv[1]), datetime.now(UTC) - timedelta(hours=len(SAMPLES))
    for i, (source, name, path) in enumerate(SAMPLES):
        print(raw.land(data_dir, source, name, path.read_bytes(), start + timedelta(hours=i), path.suffix))
