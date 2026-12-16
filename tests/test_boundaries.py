import json
from pathlib import Path

import pytest

from quake import boundaries, raw

FIXTURES = Path(__file__).parent / "fixtures"


def doc(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_real_province_sample():
    provinces = boundaries.parse_provinces(doc("geoboundaries_idn_adm1_sample.json"))
    assert sorted(p.iso_code for p, _ in provinces) == ["ID-BA", "ID-YO"]
    assert {p.geometry["type"] for p, _ in provinces} <= {"Polygon", "MultiPolygon"}


def test_parse_real_country_sample():
    countries = boundaries.parse_countries(doc("naturalearth_admin0_sample.json"))
    assert {c.code: c.name_id for c, _ in countries} == {"TLS": "Timor Leste", "SGP": "Singapura"}


@pytest.mark.parametrize(
    "broken",
    [
        {"features": []},  # an empty file is an error, not "zero provinces"
        {"features": [{"properties": {"shapeISO": "ID-YO"}, "geometry": None}]},  # missing name / geometry
        {"features": [{"properties": {"shapeISO": "Jogja", "shapeName": "x", "shapeID": "1"},
                       "geometry": {"type": "Polygon", "coordinates": []}}]},  # not an ISO code
        {"features": [{"properties": {"shapeISO": "ID-YO", "shapeName": "x", "shapeID": "1"},
                       "geometry": {"type": "Point", "coordinates": [110, -7]}}]},  # not an area
    ],
)
def test_parse_provinces_rejects_broken_input(broken):
    with pytest.raises(ValueError):
        boundaries.parse_provinces(broken)


def test_load_provinces_into_postgis_twice(conn, tmp_path):
    path = raw.land(tmp_path, "geoboundaries", "idn-adm1", (FIXTURES / "geoboundaries_idn_adm1_sample.json").read_bytes())
    assert raw.load_file(conn, path) == (2, 2)
    assert raw.load_file(conn, path) == (2, 0)  # idempotent: reference data is replaced, not duplicated
    # Yogyakarta city lies inside the Yogyakarta polygon, and the stored geometry is valid
    inside = conn.execute(
        "select iso_code, st_isvalid(geom) from raw.provinces"
        " where st_intersects(geom, st_setsrid(st_makepoint(110.37, -7.80), 4326))"
    ).fetchall()
    assert inside == [("ID-YO", True)]


def test_new_snapshot_replaces_the_old_one_completely(conn, tmp_path):
    full = doc("geoboundaries_idn_adm1_sample.json")  # Bali + Yogyakarta
    raw.load_file(conn, raw.land(tmp_path, "geoboundaries", "idn-adm1", json.dumps(full).encode()))
    only_yogyakarta = {**full, "features": [f for f in full["features"] if f["properties"]["shapeISO"] == "ID-YO"]}
    raw.load_file(conn, raw.land(tmp_path, "geoboundaries", "idn-adm1", json.dumps(only_yogyakarta).encode()))
    assert conn.execute("select array_agg(iso_code) from raw.provinces").fetchone()[0] == ["ID-YO"]


def test_snapshot_with_duplicate_codes_is_rejected(conn, tmp_path):
    full = doc("geoboundaries_idn_adm1_sample.json")
    twice = {**full, "features": full["features"] + full["features"][:1]}
    with pytest.raises(ValueError, match="duplicate"):
        raw.load_file(conn, raw.land(tmp_path, "geoboundaries", "idn-adm1", json.dumps(twice).encode()))
