"""BMKG InaTEWS catalogue: the quakes BMKG's analysts confirmed in about the last 7 days, small ones included.

This is the XML file behind the map on inatews.bmkg.go.id. Unlike the open-data feeds (bmkg.py) it lists
quakes from about M2 up and gives each one an id. It is not on BMKG's list of open data: it is undocumented and
may change without notice. Like the feeds it keeps no history, so it is snapshotted with them (see raw.py).

Times are UTC: checked on 2026-12-17 against 13 quakes also in the open-data feeds (same second, give or take 3 s).
BMKG computes these values separately from the open-data feeds, so the same quake can differ a little there
(magnitude by about 0.2, depth by tens of km); the transform step matches the two instead of assuming equality.
"""

from datetime import UTC, datetime
from typing import Annotated, Any
from xml.etree import ElementTree

import httpx
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field

URL = "https://bmkg-content-inatews.storage.googleapis.com/live30event.xml"
NAME = "live30event"
# The real file is ~55 KB. A response or landed file far above that is not this catalogue, and is refused before
# it is parsed into memory. (ElementTree refuses external entities, and Expat 2.4.1 or newer limits entity
# expansion, see https://docs.python.org/3.12/library/xml.html; the Airflow image has Expat 2.9.0.)
MAX_BYTES = 5_000_000


def parse_time(text: Any) -> datetime:
    """'2026/12/17  09:34:59.345' (UTC, two spaces) -> aware datetime"""
    if not isinstance(text, str):
        raise ValueError(f"expected a time, got {text!r}")
    clean = " ".join(text.split())
    for fmt in ("%Y/%m/%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(clean, fmt).replace(tzinfo=UTC)
        except ValueError:
            pass
    raise ValueError(f"unexpected time {text!r}")


class InatewsEvent(BaseModel):
    """One quake in the InaTEWS catalogue. Field aliases are BMKG's own XML tags."""

    model_config = ConfigDict(allow_inf_nan=False)

    event_id: str = Field(alias="eventid", min_length=1)
    status: str = Field(alias="status", min_length=1)
    time_utc: Annotated[AwareDatetime, BeforeValidator(parse_time)] = Field(alias="waktu")
    lat: float = Field(alias="lintang", ge=-90, le=90)
    lon: float = Field(alias="bujur", ge=-180, le=180)
    depth_km: float = Field(alias="dalam", ge=0)
    magnitude: float = Field(alias="mag")
    region: str = Field(alias="area", min_length=1)  # English region name, e.g. "Sumbawa Region, Indonesia"


def parse(body: bytes) -> list[tuple[InatewsEvent, dict]]:
    """Validate a response. Returns (parsed, original fields) pairs so raw keeps every field as received.

    Every malformed response surfaces as ValueError: ElementTree's ParseError is a SyntaxError, and an unknown
    encoding in the XML declaration raises LookupError, so both are converted.
    """
    try:
        root = ElementTree.fromstring(body)
    except (ElementTree.ParseError, LookupError) as exc:
        raise ValueError(f"InaTEWS response is not valid XML: {exc}") from exc
    items = [{child.tag: (child.text or "").strip() for child in quake} for quake in root.findall("gempa")]
    if root.tag != "Infogempa" or not items:  # a 7-day window around Indonesia is never empty: treat as broken
        raise ValueError("InaTEWS response has no Infogempa/gempa entries")
    return [(InatewsEvent.model_validate(item), item) for item in items]


def fetch(client: httpx.Client) -> bytes:
    """The response exactly as received (it is landed byte-for-byte). Stops reading above MAX_BYTES."""
    body = bytearray()
    # identity: no compression, so each chunk is what the network delivered (no decompression bomb)
    with client.stream("GET", URL, headers={"Accept-Encoding": "identity"}) as r:
        r.raise_for_status()
        if r.headers.get("content-encoding", "identity").lower() != "identity":  # sent compressed anyway
            raise ValueError(f"InaTEWS response is compressed ({r.headers['content-encoding']}), not read")
        for chunk in r.iter_bytes():
            if len(body) + len(chunk) > MAX_BYTES:
                raise ValueError(f"InaTEWS response is larger than {MAX_BYTES} bytes")
            body += chunk
    return bytes(body)
