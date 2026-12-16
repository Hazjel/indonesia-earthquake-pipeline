import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from quake.usgs import TooManyEvents, fetch_range, parse, windows

FIXTURES = Path(__file__).parent / "fixtures"
START = datetime(2016, 1, 1, tzinfo=UTC)
END = datetime(2026, 12, 16, tzinfo=UTC)


def assert_contiguous(spans, start, end):
    assert spans[0][0] == start and spans[-1][1] == end
    assert all(a[1] == b[0] for a, b in zip(spans, spans[1:])), "gap or overlap between windows"


def test_windows_cover_range_without_gaps():
    spans = list(windows(START, END))
    assert_contiguous(spans, START, END)
    assert all(e - s <= timedelta(days=366) for s, e in spans)
    assert spans[1] == (datetime(2017, 1, 1, tzinfo=UTC), datetime(2018, 1, 1, tzinfo=UTC))


def test_backfill_splits_windows_that_exceed_the_limit():
    # Fake USGS: 23,905 events spread evenly over the range (the real 2016-now count), max 20,000 per query.
    per_second = 23_905 / (END - START).total_seconds()
    dense_year = (datetime(2018, 1, 1, tzinfo=UTC), datetime(2019, 1, 1, tzinfo=UTC))

    def fake_fetch(s, e):
        n = (e - s).total_seconds() * per_second
        if (s, e) == dense_year:  # pretend one year had a huge aftershock sequence
            n = 30_000
        if n > 20_000:
            raise TooManyEvents
        return b"{}"

    # One query for the whole range would fail...
    try:
        fake_fetch(START, END)
        raise AssertionError("expected the full range to exceed the limit")
    except TooManyEvents:
        pass
    # ...but the windowed backfill covers it, splitting the dense year in half.
    spans = [(s, e) for s, e, _ in fetch_range(fake_fetch, START, END)]
    assert_contiguous(spans, START, END)
    assert dense_year not in spans
    assert (dense_year[0], dense_year[0] + (dense_year[1] - dense_year[0]) / 2) in spans


def test_parse_real_sample():
    doc = json.loads((FIXTURES / "usgs_sample.json").read_text(encoding="utf-8"))
    events = parse(doc)
    assert len(events) == 5
    for event, feature in events:
        assert event.time_utc.tzinfo == UTC
        assert event.event_id == feature["id"]
        assert event.updated_utc >= event.time_utc
