import json
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import httpx
import pytest

from quake import usgs
from quake.usgs import TooManyEvents, fetch_range, parse, windows

FIXTURES = Path(__file__).parent / "fixtures"
START = datetime(2016, 1, 1, tzinfo=UTC)
END = datetime(2026, 12, 16, tzinfo=UTC)


def assert_contiguous(spans, start, end):
    assert spans[0][0] == start and spans[-1][1] == end
    assert all(a[1] == b[0] for a, b in pairwise(spans)), "gap or overlap between windows"


def test_windows_cover_range_without_gaps():
    spans = list(windows(START, END))
    assert_contiguous(spans, START, END)
    assert all(e - s <= timedelta(days=366) for s, e in spans)
    assert spans[1] == (datetime(2017, 1, 1, tzinfo=UTC), datetime(2018, 1, 1, tzinfo=UTC))


def test_backfill_splits_windows_that_exceed_the_limit():
    # Fake USGS: 23,905 events spread evenly over the range (the real 2016-now count), max 20,000 per query,
    # except 2018, which gets 70,000 events (a huge aftershock sequence) and must be split several times.
    normal_rate = 23_905 / (END - START).total_seconds()
    dense = (datetime(2018, 1, 1, tzinfo=UTC), datetime(2019, 1, 1, tzinfo=UTC))
    dense_rate = 70_000 / (dense[1] - dense[0]).total_seconds()

    def events(s, e):
        inside = max(timedelta(0), min(e, dense[1]) - max(s, dense[0])).total_seconds()
        return inside * dense_rate + ((e - s).total_seconds() - inside) * normal_rate

    def fake_fetch(s, e):
        if events(s, e) > 20_000:
            raise TooManyEvents
        return b"{}"

    with pytest.raises(TooManyEvents):  # one query for the whole range fails...
        fake_fetch(START, END)
    spans = [(s, e) for s, e, _ in fetch_range(fake_fetch, START, END)]  # ...the windowed backfill does not
    assert_contiguous(spans, START, END)
    assert all(events(s, e) <= 20_000 for s, e in spans)
    assert len([s for s, _ in spans if dense[0] <= s < dense[1]]) == 4  # 70k -> 35k -> 17.5k: 4 quarters


def test_bisection_stops_when_a_window_cannot_shrink():
    def always_too_many(s, e):
        raise TooManyEvents

    with pytest.raises(TooManyEvents):  # not RecursionError
        list(fetch_range(always_too_many, START, START + timedelta(days=1)))


def test_fetch_detects_the_limit_and_sends_updatedafter(monkeypatch):
    monkeypatch.setattr(usgs, "PAUSE_SECONDS", 0)
    seen = []

    def handler(request):
        seen.append(request.url.params)
        if "updatedafter" in request.url.params:
            return httpx.Response(200, content=b'{"features": []}')
        message = "Error 400: Bad Request\n\n23905 matching events exceeds search limit of 20000."
        return httpx.Response(400, text=message)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(TooManyEvents):
        usgs.fetch(client, START, END)
    body = usgs.fetch(client, START, END, updated_after=datetime(2026, 12, 1, tzinfo=UTC))
    assert body == b'{"features": []}'
    assert seen[1]["updatedafter"] == "2026-12-01T00:00:00+00:00"
    assert "minmagnitude" not in seen[0]  # raw keeps every magnitude; filtering is a transform step


def test_other_http_errors_are_not_mistaken_for_the_limit(monkeypatch):
    monkeypatch.setattr(usgs, "PAUSE_SECONDS", 0)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, text="bad parameter")))
    with pytest.raises(httpx.HTTPStatusError):
        usgs.fetch(client, START, END)


def test_parse_real_sample():
    doc = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))
    events = parse(doc)
    assert len(events) == 5
    for event, feature in events:
        assert event.time_utc.tzinfo == UTC
        assert event.event_id == feature["id"]
        assert event.updated_utc >= event.time_utc


@pytest.mark.parametrize("doc", [{"features": {}}, {"features": ""}, {}, []])
def test_parse_rejects_broken_envelope(doc):
    with pytest.raises(ValueError):
        parse(doc)


def test_parse_accepts_empty_result():
    assert parse({"features": []}) == []


def test_parse_turns_malformed_features_into_value_errors():
    good = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))["features"][0]
    no_props = {k: v for k, v in good.items() if k != "properties"}
    absurd_time = {**good, "properties": {**good["properties"], "time": 10**30}}
    for feature in (no_props, absurd_time, "x"):
        with pytest.raises(ValueError):
            parse({"features": [feature]})


@pytest.mark.parametrize(("magnitude", "place", "accepted"), [
    (4.5, [120.1, -8.2, 10.0], True), (None, [120.1, -8.2, None], True),  # USGS leaves them empty at times
    (float("nan"), [120.1, -8.2, 10.0], False), ("NaN", [120.1, -8.2, 10.0], False),
    (4.5, [120.1, -8.2, float("inf")], False), (4.5, [120.1, 100.0, 10.0], False), (4.5, [999.0, -8.2, 10.0], False),
])
def test_parse_rejects_impossible_numbers(magnitude, place, accepted):
    feature = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))["features"][0]
    feature["properties"]["mag"], feature["geometry"]["coordinates"] = magnitude, place
    if accepted:
        assert parse({"features": [feature]})[0][0].magnitude == magnitude
    else:
        with pytest.raises(ValueError):
            parse({"features": [feature]})
