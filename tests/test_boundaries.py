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


@pytest.fixture
def two_province_contract(monkeypatch):
    """The sample file holds 2 provinces (Bali, Yogyakarta); the real contract expects 34."""
    monkeypatch.setattr(boundaries, "PROVINCE_COUNT", 2)


def load(conn, tmp_path, document):
    return raw.load_file(conn, raw.land(tmp_path, "geoboundaries", "idn-adm1", json.dumps(document).encode()))


def stored_codes(conn):
    return conn.execute("select array_agg(iso_code order by iso_code) from raw.provinces").fetchone()[0]


def test_load_provinces_into_postgis_twice(conn, tmp_path, two_province_contract):
    path = raw.land(tmp_path, "geoboundaries", "idn-adm1", (FIXTURES / "geoboundaries_idn_adm1_sample.json").read_bytes())
    assert raw.load_file(conn, path) == (2, 2)
    assert raw.load_file(conn, path) == (2, 0)  # idempotent: reference data is replaced, not duplicated
    # Yogyakarta city lies inside the Yogyakarta polygon, and the stored geometry is valid
    inside = conn.execute(
        "select iso_code, st_isvalid(geom) from raw.provinces"
        " where st_intersects(geom, st_setsrid(st_makepoint(110.37, -7.80), 4326))"
    ).fetchall()
    assert inside == [("ID-YO", True)]


def test_new_snapshot_replaces_the_old_one_completely(conn, tmp_path, two_province_contract):
    full = doc("geoboundaries_idn_adm1_sample.json")  # Bali + Yogyakarta
    load(conn, tmp_path, full)
    renamed = json.loads(json.dumps(full))
    for f in renamed["features"]:
        if f["properties"]["shapeISO"] == "ID-BA":
            f["properties"]["shapeISO"] = "ID-XX"  # the source re-coded a province
    load(conn, tmp_path, renamed)
    assert stored_codes(conn) == ["ID-XX", "ID-YO"]  # the old code is gone, not left behind


def test_truncated_snapshot_is_rejected_and_the_old_map_kept(conn, tmp_path, two_province_contract):
    full = doc("geoboundaries_idn_adm1_sample.json")
    load(conn, tmp_path, full)
    conn.commit()
    one = {**full, "features": full["features"][:1]}  # e.g. a download cut short
    with pytest.raises(ValueError, match="expected 2"):
        load(conn, tmp_path, one)
    conn.rollback()
    assert stored_codes(conn) == ["ID-BA", "ID-YO"]


def test_polygon_that_repairs_to_nothing_is_rejected_and_the_old_map_kept(conn, tmp_path, two_province_contract):
    full = doc("geoboundaries_idn_adm1_sample.json")
    load(conn, tmp_path, full)
    conn.commit()
    flat = json.loads(json.dumps(full))
    flat["features"][0]["geometry"] = {"type": "Polygon", "coordinates": [[[110, -7], [111, -7], [112, -7], [110, -7]]]}
    with pytest.raises(ValueError, match="unusable geometry"):  # collinear: ST_MakeValid gives an empty area
        load(conn, tmp_path, flat)
    conn.rollback()
    assert stored_codes(conn) == ["ID-BA", "ID-YO"]


def test_snapshot_with_duplicate_codes_is_rejected(conn, tmp_path, two_province_contract):
    full = doc("geoboundaries_idn_adm1_sample.json")
    twice = {**full, "features": full["features"] + full["features"][:1]}
    with pytest.raises(ValueError, match="duplicate"):
        load(conn, tmp_path, twice)


def test_country_map_must_contain_the_neighbours():
    boundaries.check_complete("naturalearth", sorted(boundaries.REQUIRED_COUNTRIES))  # complete: no error
    with pytest.raises(ValueError, match="TLS"):
        boundaries.check_complete("naturalearth", sorted(boundaries.REQUIRED_COUNTRIES - {"TLS"}))
