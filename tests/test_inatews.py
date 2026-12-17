"""Parsing BMKG's InaTEWS catalogue (live30event.xml)."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from quake import inatews

BODY = (Path(__file__).parent / "fixtures" / "inatews_live30event.xml").read_bytes()


def test_parses_every_quake_with_utc_time_and_numbers():
    events = inatews.parse(BODY)
    assert len(events) == 6
    first, original = events[0]
    assert first.event_id == "bmg2026yqfb" and first.status == "confirmed"
    assert first.time_utc == datetime(2026, 12, 17, 9, 34, 59, 345000, tzinfo=UTC)
    assert (first.lat, first.lon, first.depth_km, first.magnitude) == (-8.57, 118.38, 118, 4.4)
    assert first.region == "Sumbawa Region, Indonesia"
    assert original["fokal"] == "undetermined"  # raw keeps fields we do not model


@pytest.mark.parametrize("body", [
    b"<html>blocked</html>",  # e.g. an error page served with HTTP 200
    b"<Infogempa></Infogempa>",  # empty: never true for a 7-day window, so treated as broken
    b"<Infogempa><gempa>",  # cut off
    BODY.replace(b"<mag>4.4</mag>", b"<mag></mag>"),
    BODY.replace(b"2026/12/17  09:34:59.345", b"17-12-2026 09:34"),
    BODY.replace(b"<lintang>-8.57</lintang>", b"<lintang>-98.57</lintang>"),
    b'<?xml version="1.0" encoding="x-unknown"?><Infogempa></Infogempa>',  # LookupError inside the parser
])
def test_malformed_response_is_a_value_error(body):
    with pytest.raises(ValueError):
        inatews.parse(body)


def test_fetch_stops_reading_above_the_size_limit(monkeypatch):
    monkeypatch.setattr(inatews, "MAX_BYTES", 1000)
    big = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"x" * 5000)))
    with big, pytest.raises(ValueError, match="larger than"):
        inatews.fetch(big)
    small = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=BODY[:900])))
    with small:
        assert inatews.fetch(small) == BODY[:900]  # exactly the bytes received


def test_fetch_asks_for_an_uncompressed_response():
    seen = {}

    def answer(request):
        seen.update(request.headers)
        return httpx.Response(200, content=BODY)

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        assert inatews.fetch(client) == BODY
    assert seen["accept-encoding"] == "identity"


def test_fetch_refuses_a_compressed_response():
    gzip = httpx.MockTransport(
        lambda request: httpx.Response(200, content=bytes([0x1F, 0x8B]), headers={"Content-Encoding": "gzip"}))
    with httpx.Client(transport=gzip) as client, pytest.raises(ValueError, match="compressed"):
        inatews.fetch(client)
