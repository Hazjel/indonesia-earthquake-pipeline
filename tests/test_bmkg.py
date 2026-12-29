import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from quake.bmkg import BmkgEvent, parse_feed, parse_km, parse_lat, parse_lon

FIXTURES = Path(__file__).parent / "fixtures"


def autogempa():
    return json.loads((FIXTURES / "bmkg_autogempa.json").read_text(encoding="utf-8"))["Infogempa"]["gempa"]


@pytest.mark.parametrize(("text", "expected"), [("3.00 LU", 3.0), ("8.89 LS", -8.89)])
def test_parse_lat(text, expected):
    assert parse_lat(text) == expected


@pytest.mark.parametrize(("text", "expected"), [("126.81 BT", 126.81), ("10.50 BB", -10.5)])
def test_parse_lon(text, expected):
    assert parse_lon(text) == expected


@pytest.mark.parametrize("text", ["3.00 XX", "8.33 BT", "-8.33 LS", "+3.00 LU"])
def test_parse_lat_rejects_bad_input(text):
    # unknown suffix, a longitude suffix on a latitude, or a sign on top of the hemisphere
    with pytest.raises(ValueError):
        parse_lat(text)


def test_parse_km():
    assert parse_km("10 km") == 10.0
    with pytest.raises(ValueError):
        parse_km("10 mil")


@pytest.mark.parametrize(("feed", "count"), [("gempaterkini", 15), ("gempadirasakan", 15), ("autogempa", 1)])
def test_parse_real_feeds(feed, count):
    doc = json.loads((FIXTURES / f"bmkg_{feed}.json").read_text(encoding="utf-8"))
    events = parse_feed(doc)
    assert len(events) == count
    for event, item in events:
        assert event.time_utc.utcoffset() == timedelta(0)
        # BMKG also publishes signed "lat,lon"; our parse of "3.00 LU" / "126.81 BT" must agree with it
        assert [event.lat, event.lon] == [float(x) for x in item["Coordinates"].split(",")]


def test_time_is_converted_to_utc():
    event = BmkgEvent.model_validate({**autogempa(), "DateTime": "2026-12-16T07:47:27+07:00"})  # WIB
    assert event.time_utc == datetime(2026, 12, 16, 0, 47, 27, tzinfo=UTC)
    assert event.time_utc.utcoffset() == timedelta(0)  # same instant is not enough: it must be stored as UTC


def test_time_without_timezone_is_rejected():
    with pytest.raises(ValidationError):
        BmkgEvent.model_validate({**autogempa(), "DateTime": "2026-12-16T07:47:27"})


@pytest.mark.parametrize(
    ("field", "value"),
    [("Magnitude", "nan"), ("Kedalaman", "inf km"), ("Lintang", "8.33 BT"), ("Lintang", None), ("Bujur", 120.39),
     ("Kedalaman", "10 km deep")],
)
def test_invalid_values_fail_validation(field, value):
    with pytest.raises(ValidationError):
        BmkgEvent.model_validate({**autogempa(), field: value})


@pytest.mark.parametrize("doc", [{}, {"Infogempa": None}, [], "html", {"Infogempa": {"gempa": []}}])
def test_parse_feed_rejects_a_broken_or_empty_envelope(doc):
    with pytest.raises(ValueError):
        parse_feed(doc)
