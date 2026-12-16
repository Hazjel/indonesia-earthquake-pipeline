"""BMKG open data: the latest ~15 earthquakes per feed, no history.

BMKG keeps no history, so we build it ourselves by snapshotting the feeds
on a schedule and upserting each snapshot (see raw.py).
"""

from datetime import UTC
from typing import Annotated, Any

import httpx
from pydantic import AwareDatetime, BaseModel, BeforeValidator, Field, field_validator

BASE_URL = "https://data.bmkg.go.id/DataMKG/TEWS/"
FEEDS = {
    "gempaterkini": "gempaterkini.json",  # latest M5.0+
    "gempadirasakan": "gempadirasakan.json",  # latest felt quakes
    "autogempa": "autogempa.json",  # single latest quake
}


def parse_coord(text: str) -> float:
    """'3.00 LU' -> 3.0, '8.89 LS' -> -8.89, '126.81 BT' -> 126.81."""
    value, hemisphere = text.split()
    sign = {"LU": 1, "LS": -1, "BT": 1, "BB": -1}[hemisphere]  # unknown suffix -> KeyError -> fails validation
    return sign * float(value)


def parse_km(text: str) -> float:
    """'10 km' -> 10.0"""
    value, unit = text.split()
    if unit != "km":
        raise ValueError(f"unexpected unit in {text!r}")
    return float(value)


Coord = Annotated[float, BeforeValidator(parse_coord)]
Km = Annotated[float, BeforeValidator(parse_km)]


class BmkgEvent(BaseModel):
    """One quake as published by BMKG. Field aliases are BMKG's own (Indonesian) keys."""

    time_utc: AwareDatetime = Field(alias="DateTime")
    lat: Coord = Field(alias="Lintang", ge=-90, le=90)
    lon: Coord = Field(alias="Bujur", ge=-180, le=180)
    depth_km: Km = Field(alias="Kedalaman", ge=0)
    magnitude: float = Field(alias="Magnitude")  # BMKG sends it as a string, e.g. "5.4"
    region: str = Field(alias="Wilayah")
    felt: str | None = Field(None, alias="Dirasakan")  # MMI scale + places; only in gempadirasakan/autogempa

    @field_validator("time_utc")
    @classmethod
    def to_utc(cls, v):
        return v.astimezone(UTC)


def parse_feed(doc: dict[str, Any]) -> list[tuple[BmkgEvent, dict]]:
    """Validate a feed response. Returns (parsed, original) pairs so raw keeps the payload untouched."""
    gempa = doc["Infogempa"]["gempa"]
    items = gempa if isinstance(gempa, list) else [gempa]  # autogempa returns one object, not a list
    return [(BmkgEvent.model_validate(item), item) for item in items]


def fetch(client: httpx.Client, feed: str) -> bytes:
    # data.bmkg.go.id now redirects to www.bmkg.go.id, so the client must follow redirects
    r = client.get(BASE_URL + FEEDS[feed])
    r.raise_for_status()
    return r.content  # raw bytes: we land the response exactly as received
