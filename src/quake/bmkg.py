"""BMKG open data: the latest ~15 earthquakes per feed, no history.

BMKG keeps no history, so we build it ourselves by snapshotting the feeds
on a schedule and upserting each snapshot (see raw.py).
"""

from datetime import UTC
from typing import Annotated, Any

import httpx
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

BASE_URL = "https://data.bmkg.go.id/DataMKG/TEWS/"
FEEDS = {
    "gempaterkini": "gempaterkini.json",  # latest M5.0+
    "gempadirasakan": "gempadirasakan.json",  # latest felt quakes
    "autogempa": "autogempa.json",  # single latest quake
}


LATITUDE = {"LU": 1, "LS": -1}  # Lintang Utara / Lintang Selatan
LONGITUDE = {"BT": 1, "BB": -1}  # Bujur Timur / Bujur Barat


def _two_words(text: Any) -> list[str]:
    """'3.00 LU' -> ['3.00', 'LU']. Anything else (null, a number, three words) is a ValueError."""
    if not isinstance(text, str) or len(text.split()) != 2:
        raise ValueError(f"expected '<number> <unit>', got {text!r}")
    return text.split()


def _coord(text: str, hemispheres: dict[str, int]) -> float:
    value, suffix = _two_words(text)
    if suffix not in hemispheres or value[0] in "+-":  # wrong axis ("8.33 BT" as latitude) or a sign twice
        raise ValueError(f"unexpected coordinate {text!r}")
    return hemispheres[suffix] * float(value)


def parse_lat(text: str) -> float:
    """'3.00 LU' -> 3.0, '8.89 LS' -> -8.89"""
    return _coord(text, LATITUDE)


def parse_lon(text: str) -> float:
    """'126.81 BT' -> 126.81"""
    return _coord(text, LONGITUDE)


def parse_km(text: str) -> float:
    """'10 km' -> 10.0"""
    value, unit = _two_words(text)
    if unit != "km":
        raise ValueError(f"unexpected unit in {text!r}")
    return float(value)


class BmkgEvent(BaseModel):
    """One quake as published by BMKG. Field aliases are BMKG's own (Indonesian) keys."""

    model_config = ConfigDict(allow_inf_nan=False)

    time_utc: AwareDatetime = Field(alias="DateTime")
    lat: Annotated[float, BeforeValidator(parse_lat)] = Field(alias="Lintang", ge=-90, le=90)
    lon: Annotated[float, BeforeValidator(parse_lon)] = Field(alias="Bujur", ge=-180, le=180)
    depth_km: Annotated[float, BeforeValidator(parse_km)] = Field(alias="Kedalaman", ge=0)
    magnitude: float = Field(alias="Magnitude")  # BMKG sends it as a string, e.g. "5.4"
    region: str = Field(alias="Wilayah")
    felt: str | None = Field(None, alias="Dirasakan")  # MMI scale + places; only in gempadirasakan/autogempa

    @field_validator("time_utc")
    @classmethod
    def to_utc(cls, v):
        return v.astimezone(UTC)


def parse_feed(doc: dict[str, Any]) -> list[tuple[BmkgEvent, dict]]:
    """Validate a feed response. Returns (parsed, original) pairs so raw keeps the payload untouched."""
    try:
        gempa = doc["Infogempa"]["gempa"]
    except (KeyError, TypeError) as exc:  # any malformed response surfaces as ValueError
        raise ValueError("BMKG response has no Infogempa.gempa") from exc
    items = gempa if isinstance(gempa, list) else [gempa]  # autogempa returns one object, not a list
    if not items:  # there is always a latest quake: an empty list is a fault at BMKG, not "nothing new"
        raise ValueError("BMKG response lists no quakes")
    return [(BmkgEvent.model_validate(item), item) for item in items]


def fetch(client: httpx.Client, feed: str) -> bytes:
    # data.bmkg.go.id now redirects to www.bmkg.go.id, so the client must follow redirects
    r = client.get(BASE_URL + FEEDS[feed])
    r.raise_for_status()
    return r.content  # raw bytes: we land the response exactly as received
