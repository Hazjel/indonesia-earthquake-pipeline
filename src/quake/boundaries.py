"""Reference maps: Indonesian province polygons and neighbouring countries.

Used in the transform step to give every earthquake a province, or to mark it as being
in another country. Loaded rarely (`quake boundaries`), like any other source: landed as a
file first, then upserted into raw.provinces / raw.countries.
"""

from typing import Annotated

import httpx
from pydantic import AfterValidator, BaseModel, Field

# geoBoundaries gbOpen IDN ADM1 (OpenStreetMap, ODbL 1.0): 34 provinces as of 2017, simplified geometry.
# Limitation: Indonesia has had 38 provinces since 2022 (Papua was split); no open source for that was found.
PROVINCES_URL = (
    "https://www.geoboundaries.org/data/snapshots/1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc"
    "/gbOpen/IDN/ADM1/geoBoundaries-IDN-ADM1_simplified.geojson"
)
# Natural Earth 1:50m admin-0 countries (public domain).
COUNTRIES_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson"


# Completeness contract: a map file is a full snapshot and replaces the previous one, so a truncated
# download must not pass. Change these on purpose when the source really changes (e.g. 38 provinces).
PROVINCE_COUNT = 34
# Countries the location rules actually use (quakes on or near their land); NE 1:50m codes.
REQUIRED_COUNTRIES = {"AUS", "BRN", "IND", "IOA", "MYS", "PHL", "PLW", "PNG", "SGP", "TLS"}


def check_complete(source: str, codes: list[str]) -> None:
    if source == "geoboundaries" and len(codes) != PROVINCE_COUNT:
        raise ValueError(f"province map has {len(codes)} provinces, expected {PROVINCE_COUNT}")
    if source == "naturalearth" and (missing := REQUIRED_COUNTRIES - set(codes)):
        raise ValueError(f"country map is missing {sorted(missing)}")


def _polygonal(geometry: dict) -> dict:
    if geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("geometry must be a Polygon or MultiPolygon")
    return geometry


Polygonal = Annotated[dict, AfterValidator(_polygonal)]


class Province(BaseModel):
    iso_code: str = Field(pattern=r"^ID-[A-Z]{2}$")  # e.g. ID-JT
    name: str  # English name from geoBoundaries; Indonesian names come from a dbt seed
    shape_id: str
    geometry: Polygonal


class Country(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")  # ADM0_A3, e.g. TLS
    name: str
    name_id: str | None  # Indonesian name, e.g. "Timor Leste"
    geometry: Polygonal


def _features(doc) -> list:
    features = doc.get("features") if isinstance(doc, dict) else None
    if not isinstance(features, list) or not features:
        raise ValueError("GeoJSON has no features")
    return features


def parse_provinces(doc) -> list[tuple[Province, dict]]:
    try:
        return [
            (Province(iso_code=p["shapeISO"], name=p["shapeName"], shape_id=p["shapeID"], geometry=f["geometry"]), p)
            for f in _features(doc)
            for p in [f["properties"]]
        ]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"malformed geoBoundaries feature: {exc!r}") from exc


def parse_countries(doc) -> list[tuple[Country, dict]]:
    try:
        return [
            (Country(code=p["ADM0_A3"], name=p["ADMIN"], name_id=p.get("NAME_ID"), geometry=f["geometry"]), p)
            for f in _features(doc)
            for p in [f["properties"]]
        ]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"malformed Natural Earth feature: {exc!r}") from exc


def fetch(client: httpx.Client, url: str) -> bytes:
    r = client.get(url)
    r.raise_for_status()
    return r.content
