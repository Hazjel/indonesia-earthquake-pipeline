"""USGS FDSN event API: years of history, max 20,000 events per query, events get revised."""

import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel, ConfigDict, Field

URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
# Bounding box around Indonesia. Exact province assignment happens later with polygons (M2).
AREA = {"minlatitude": -11, "maxlatitude": 6.5, "minlongitude": 94, "maxlongitude": 141.5}
# No magnitude filter on purpose: raw keeps every event in the area (checked 2026-12-16: this box has the same
# count with and without minmagnitude=2.5), so a revision that lowers a magnitude still reaches us.
# Filtering belongs in the transform step.
PAUSE_SECONDS = 1.0  # be polite to a free public API


class TooManyEvents(Exception):
    """USGS answers HTTP 400 when a query matches more than 20,000 events."""


class UsgsEvent(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    event_id: str
    time_utc: datetime
    updated_utc: datetime
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)
    depth_km: float | None
    magnitude: float | None
    mag_type: str | None
    place: str | None
    event_type: str
    status: str

    @classmethod
    def from_feature(cls, f: dict) -> "UsgsEvent":
        p = f["properties"]
        lon, lat, depth = f["geometry"]["coordinates"]
        return cls(
            event_id=f["id"],
            time_utc=datetime.fromtimestamp(p["time"] / 1000, UTC),  # USGS times are epoch milliseconds
            updated_utc=datetime.fromtimestamp(p["updated"] / 1000, UTC),
            lon=lon,
            lat=lat,
            depth_km=depth,
            magnitude=p["mag"],
            mag_type=p["magType"],
            place=p["place"],
            event_type=p["type"],
            status=p["status"],
        )


def parse(doc: dict) -> list[tuple[UsgsEvent, dict]]:
    features = doc.get("features") if isinstance(doc, dict) else None
    if not isinstance(features, list):  # [] is a valid empty result; anything else is a broken response
        raise ValueError("USGS response has no 'features' list")
    try:
        return [(UsgsEvent.from_feature(f), f) for f in features]
    # missing keys, bad types, absurd epochs
    except (KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError(f"malformed USGS feature: {exc!r}") from exc


def fetch(client: httpx.Client, start: datetime, end: datetime, updated_after: datetime | None = None) -> bytes:
    params = {
        "format": "geojson",
        "starttime": start.isoformat(),
        "endtime": end.isoformat(),
        "orderby": "time-asc",
        **AREA,
    }
    if updated_after:
        params["updatedafter"] = updated_after.isoformat()
    time.sleep(PAUSE_SECONDS)
    r = client.get(URL, params=params)
    if r.status_code == 400 and "exceeds search limit" in r.text:
        raise TooManyEvents(f"{start} .. {end}")
    r.raise_for_status()
    return r.content  # raw bytes: we land the response exactly as received


Fetcher = Callable[[datetime, datetime], bytes]


def windows(start: datetime, end: datetime) -> Iterator[tuple[datetime, datetime]]:
    """Calendar-year windows: ~2-3k events per year here, and USGS asks for <= 1830 days per area query."""
    while start < end:
        next_year = min(datetime(start.year + 1, 1, 1, tzinfo=UTC), end)
        yield start, next_year
        start = next_year


def fetch_range(fetch_window: Fetcher, start: datetime, end: datetime) -> Iterator[tuple[datetime, datetime, bytes]]:
    """Fetch [start, end] in yearly windows; split a window in half while it is over the 20k limit.

    Windows share their boundary instant, so an event exactly on it can come twice. That is fine:
    loading is an upsert on event_id.
    """
    for s, e in windows(start, end):
        yield from _fetch_split(fetch_window, s, e)


def _fetch_split(fetch_window: Fetcher, s: datetime, e: datetime) -> Iterator[tuple[datetime, datetime, bytes]]:
    try:
        yield s, e, fetch_window(s, e)
    except TooManyEvents:
        if e - s <= timedelta(seconds=1):
            raise  # cannot split further; should never happen for this area
        mid = s + (e - s) / 2
        yield from _fetch_split(fetch_window, s, mid)
        yield from _fetch_split(fetch_window, mid, e)
