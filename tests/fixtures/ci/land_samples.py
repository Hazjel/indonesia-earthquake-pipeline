"""Put the small sample files into a landing zone, as if they had just been fetched (used by CI).

    uv run python tests/fixtures/ci/land_samples.py <data dir>
    QUAKE_DATA_DIR=<data dir> uv run quake reload && uv run quake transform

The two maps are the real ones, simplified (provinces ~3 km, countries ~5 km), and only the neighbouring
countries the location rules need. Sources: geoBoundaries (© OpenStreetMap contributors, ODbL) and Natural Earth.
"""

import sys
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
]

if __name__ == "__main__":
    data_dir = Path(sys.argv[1])
    for source, name, path in SAMPLES:
        print(raw.land(data_dir, source, name, path.read_bytes(), suffix=path.suffix))
