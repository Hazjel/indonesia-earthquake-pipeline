import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from quake.bmkg import BmkgEvent, parse_coord, parse_feed, parse_km

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3.00 LU", 3.0), ("8.89 LS", -8.89), ("126.81 BT", 126.81), ("10.50 BB", -10.5)],
)
def test_parse_coord(text, expected):
    assert parse_coord(text) == expected


def test_parse_coord_rejects_unknown_hemisphere():
    with pytest.raises(KeyError):
        parse_coord("3.00 XX")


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
    item = json.loads((FIXTURES / "bmkg_autogempa.json").read_text(encoding="utf-8"))["Infogempa"]["gempa"]
    event = BmkgEvent.model_validate({**item, "DateTime": "2026-12-16T07:47:27+07:00"})  # WIB
    assert event.time_utc == datetime(2026, 12, 16, 0, 47, 27, tzinfo=UTC)


def test_time_without_timezone_is_rejected():
    item = json.loads((FIXTURES / "bmkg_autogempa.json").read_text(encoding="utf-8"))["Infogempa"]["gempa"]
    with pytest.raises(ValidationError):
        BmkgEvent.model_validate({**item, "DateTime": "2026-12-16T07:47:27"})
