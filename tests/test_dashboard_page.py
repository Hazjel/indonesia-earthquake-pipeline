"""The page itself (dashboard/app.py), run by Streamlit's AppTest on a few made-up quakes: no database needed."""

import json
import runpy
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from test_dashboard import quakes

from quake import dashboard as d

APP = Path(__file__).parents[1] / "dashboard" / "app.py"
NO_MATCH = "Tidak ada gempa yang cocok dengan filter."


def catalogue():
    df = quakes()  # a: Lombok 2018, b: Palu 2018, c: BMKG 2026, d: Philippines 2026, e: open ocean 2016
    return df.assign(
        lat=[-8.3, -0.3, -9.1, 6.2, -4.9], lon=[116.4, 119.8, 121.4, 126.1, 94.3],
        depth_km=[34.0, 20.0, 10.0, 600.0, float("nan")], depth_class=["dangkal", "dangkal", "dangkal", "dalam", None],
        province_iso=["ID-NB", "ID-ST", "ID-NT", None, None], felt_description=None, tsunami_potential=None,
        usgs_magnitude=df["magnitude"].where(df["in_usgs"]), bmkg_magnitude=df["magnitude"].where(df["in_bmkg"]),
    )


@pytest.fixture
def page(monkeypatch):
    now = datetime.now(UTC)
    build = {"published_at": now, "dbt_version": "1.12.8", "models": 13, "tests_passed": 74, "tests_warned": 0}
    shapes = {"type": "FeatureCollection", "features": []}
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(d, "load_snapshot", lambda conn: {"facts": catalogue(), "provinces": shapes, "build": build})
    monkeypatch.setattr(d, "load_health", lambda conn: {"bmkg": now, "usgs": now, "published": now})
    st.cache_data.clear()
    yield AppTest.from_file(str(APP), default_timeout=30).run()
    st.cache_data.clear()


def html_text(page):
    return " ".join(element.proto.body for element in page.get("html"))


def messages(page):
    return [info.value for info in page.info]


def test_page_shows_the_numbers_and_who_made_it(page):
    assert not page.exception
    assert messages(page) == ["Belum ada gempa yang tercatat di kedua sumber dalam filter ini."]
    assert page.metric[0].value == "5"
    text = html_text(page)
    assert "2 gempa, terbaru: Sulawesi Tengah, 28 Sep 2018" in text
    assert "Jian Hazel Sitorus" in text and "https://github.com/Hazjel/indonesia-earthquake-pipeline" in text


def test_a_filter_without_results_says_so_in_every_tab(page):
    page.radio[0].set_value("BMKG")
    page.select_slider[0].set_value(7.0).run()
    assert not page.exception
    assert page.metric[0].value == "0"
    assert messages(page).count(NO_MATCH) == 4  # map, trend, provinces, list
    assert not page.dataframe and not page.get("plotly_chart")


def test_quakes_outside_the_provinces_have_no_empty_province_charts(page):
    page.multiselect[0].select(d.OUTSIDE_PROVINCES).run()
    assert not page.exception
    assert page.metric[0].value == "2"
    assert "Semua gempa dalam filter ini terjadi di luar provinsi Indonesia." in messages(page)
    assert len(page.dataframe) == 1  # only the list; no empty table per province


def test_every_step_of_the_animation_replaces_every_depth_class(page):
    before = len(page.get("plotly_chart"))
    page.toggle[0].set_value(True).run()
    assert not page.exception
    charts = [json.loads(chart.proto.spec) for chart in page.get("plotly_chart")]
    assert len(charts) == before + 1
    frames = next(chart["frames"] for chart in charts if chart.get("frames"))
    assert [frame["name"] for frame in frames] == ["Mar 2016", "Agu 2018", "Sep 2018", "Des 2026"]
    # A class without quakes in a month must still be in the step, or the map keeps the dots of the month before.
    assert all([trace["name"] for trace in frame["data"]] == d.DEPTH_ORDER for frame in frames)


def test_status_address_answers_503_when_something_is_wrong(monkeypatch):
    now = datetime.now(UTC)
    health = {"bmkg": now, "usgs": now, "published": now, "backup": now}
    status = runpy.run_path(str(APP.parent / "server.py"))["status"]  # a new one each time: it remembers a minute
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(d, "load_health", lambda conn: health)
    assert status(None).status_code == 200

    health["published"] = now - timedelta(hours=7)
    status = runpy.run_path(str(APP.parent / "server.py"))["status"]
    answer = status(None)
    assert answer.status_code == 503 and json.loads(answer.body)["parts"]["published"]["state"] == "stopped"

    def no_database(*args, **kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg, "connect", no_database)
    status = runpy.run_path(str(APP.parent / "server.py"))["status"]
    assert status(None).status_code == 503
