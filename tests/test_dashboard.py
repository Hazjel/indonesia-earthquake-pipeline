from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from quake import dashboard as d
from quake.usgs import AREA

NOW = datetime(2026, 12, 17, 3, 0, tzinfo=UTC)


def quakes():
    rows = [
        # id, UTC time, magnitude, location, province, region, country, in_usgs, in_bmkg, felt
        ("a", "2018-08-05 11:46:38", 6.9, "land", "Nusa Tenggara Barat", "Bali dan Nusa Tenggara", None,
         True, False, True),
        ("b", "2018-09-28 10:02:43", 7.5, "land", "Sulawesi Tengah", "Sulawesi", None, True, False, True),
        ("c", "2026-12-16 00:47:27", 3.8, "sea", "Nusa Tenggara Timur", "Bali dan Nusa Tenggara", None,
         False, True, True),
        ("d", "2026-12-15 13:11:00", 4.9, "foreign", None, None, "Filipina", True, False, False),
        ("e", "2016-03-02 12:49:48", 7.5, "open_ocean", None, None, None, True, False, False),
    ]
    df = pd.DataFrame(rows, columns=["earthquake_id", "event_time_utc", "magnitude", "location_type", "province_name",
                                     "region", "country_name_id", "in_usgs", "in_bmkg", "has_felt_report"])
    df["event_time_utc"] = pd.to_datetime(df["event_time_utc"], utc=True)
    df["event_date_wib"] = df["event_time_utc"].dt.tz_convert(d.WIB).dt.date
    df["primary_source"] = df["in_bmkg"].map({True: "BMKG", False: "USGS"})
    df["magnitude_type"] = df["in_bmkg"].map({True: None, False: "mww"})
    df["usgs_magnitude"] = df["magnitude"].where(df["in_usgs"])
    df["bmkg_magnitude"] = df["magnitude"].where(df["in_bmkg"])
    df["nearest_city"] = ["Tanjung", "Donggala", "Ruteng", "Tahuna", "Mentok"]
    df["nearest_city_km"] = [12.4, 0.3, 42.6, 280.0, 1200.0]
    df["nearest_city_direction"] = ["timur laut", "utara", "barat daya", "timur laut", "barat"]
    return df


def test_indonesian_number_formats():
    assert d.fmt_int(23916) == "23.916"
    assert d.fmt_int(7) == "7"
    assert d.fmt_mag(5.4) == "5,4"
    assert d.fmt_mag(7.0) == "7,0"


def test_times_are_shown_in_wib():
    assert d.wib_time(pd.Timestamp("2026-12-16 00:47:27", tz="UTC")) == "16 Des 2026, 07.47 WIB"
    assert d.wib_time(pd.Timestamp("2026-12-31 18:30:00", tz="UTC")) == "1 Jan 2027, 01.30 WIB"  # next day in WIB


def test_ago():
    assert d.ago(NOW - timedelta(minutes=8), NOW) == "8 menit lalu"
    assert d.ago(NOW - timedelta(hours=5), NOW) == "5 jam lalu"
    assert d.ago(NOW - timedelta(days=3), NOW) == "3 hari lalu"
    assert d.ago(None, NOW) == "belum pernah"


def test_labels_never_say_sr_and_name_the_place_in_indonesian():
    df = quakes().set_index("earthquake_id")
    assert d.magnitude_label(df.loc["c"]) == "Magnitudo 3,8 (BMKG)"
    assert d.magnitude_label(df.loc["d"]) == "Magnitudo 4,9 (USGS, mww)"
    both = {**df.loc["c"], "in_usgs": True, "usgs_magnitude": 4.1}
    assert d.magnitude_label(both) == "Magnitudo 3,8 (BMKG; USGS\u00a04,1)"
    assert d.magnitude_label({**df.loc["d"], "magnitude_type": None}) == "Magnitudo 4,9 (USGS)"
    assert [d.city_label(df.loc[i]) for i in "bc"] == ["di sekitar Donggala", "43 km barat daya Ruteng"]  # never "0 km"
    assert [d.location_label(df.loc[i]) for i in "acde"] == [
        "Nusa Tenggara Barat", "Laut, dekat Nusa Tenggara Timur", "Filipina", "Laut lepas"]


def test_filters():
    df = quakes()
    all_time = (date(2016, 1, 1), date(2026, 12, 31))
    assert len(d.filter_quakes(df, *all_time, None)) == 5
    assert set(d.filter_quakes(df, *all_time, 7)["earthquake_id"]) == {"b", "e"}
    assert set(d.filter_quakes(df, date(2018, 1, 1), date(2018, 12, 31), 0)["earthquake_id"]) == {"a", "b"}
    assert set(d.filter_quakes(df, *all_time, 0, ["Sulawesi"])["earthquake_id"]) == {"b"}
    assert set(d.filter_quakes(df, *all_time, 0, [d.OUTSIDE_PROVINCES])["earthquake_id"]) == {"d", "e"}
    assert set(d.filter_quakes(df, *all_time, 0, source="BMKG")["earthquake_id"]) == {"c"}


def test_active_filters_in_words():
    whole = (date(2016, 1, 1), date(2026, 12, 30))
    assert d.filter_note(whole, whole, None, [], "Semua") == ""
    assert d.filter_note((date(2018, 8, 1), date(2018, 9, 30)), whole, 5.0, ["Sulawesi", "Papua"], "USGS") == (
        "1 Agu 2018 sampai 30 Sep 2018 · magnitudo 5,0 ke atas · Sulawesi · Papua · tercatat oleh USGS")


def test_hexagons_count_the_quakes_and_name_the_strongest():
    df = pd.concat([quakes().iloc[[0]]] * 5, ignore_index=True).assign(
        lat=[-8.3, -7.5, -7.9, -8.6, 0.2], lon=[116.4, 116.8, 116.5, 116.1, -179.9],
        magnitude=[4.0, 6.9, float("nan"), 5.0, 5.0])
    hexagons = d.hexagons(df).round({"x": 3, "y": 3}).set_index(["x", "y"])
    # The first three lie in one hexagon, the fourth in the one south-west of it, the last one west of the date line.
    assert hexagons["gempa"].to_dict() == {(116.5, -7.794): 3, (116.0, -8.66): 1, (-180.0, 0.0): 1}
    assert hexagons.loc[(116.5, -7.794), "magnitude"] == 6.9
    first, neighbour, _ = (
        {tuple(corner) for corner in shape[0]} for shape in d.hexagon_shapes(hexagons.reset_index())["coordinates"])
    assert len(first) == len(neighbour) == 6 and len(first & neighbour) == 2  # they share one side: no gap, no overlap


def test_every_quake_lies_in_its_hexagon_and_every_hexagon_in_the_frame():
    one = quakes().iloc[[0]]
    (west, south), _, (east, north), *_ = d.area_frame()["coordinates"]
    for lat in np.linspace(AREA["minlatitude"], AREA["maxlatitude"], 14):  # both edges are among them
        for lon in np.linspace(AREA["minlongitude"], AREA["maxlongitude"], 18):
            hexagon = d.hexagons(one.assign(lat=lat, lon=lon))
            # Inside: in none of the three directions of the sides further from the middle than half the width.
            x, y = lon - hexagon["x"].item(), (lat - hexagon["y"].item()) * 3 ** 0.5
            assert max(abs(x), abs(x + y) / 2, abs(x - y) / 2) <= d.HEXAGON / 2 + 1e-9
            for corner_lon, corner_lat in d.hexagon_shapes(hexagon)["coordinates"][0][0]:
                assert west < corner_lon < east and south < corner_lat < north


def test_class_of_a_hexagon_follows_its_number_of_quakes():
    one = quakes().iloc[[0]].assign(lat=-8.3, lon=116.4)
    classes = [d.hexagons(pd.concat([one] * n))["kelas"].item() for n in (1, 9, 10, 49, 50, 99, 100, 249, 250, 700)]
    assert classes == [0, 0, 1, 1, 2, 2, 3, 3, 4, 4] and len(d.HEXAGON_CLASSES) == 5


@pytest.mark.parametrize(("start", "end", "expected"), [
    (date(2016, 1, 1), date(2026, 12, 30), ["2016", "2018", "2020", "2022", "2024", "2026"]),
    (date(2024, 6, 1), date(2026, 12, 30), ["2025", "2026"]),
    (date(2026, 1, 1), date(2026, 12, 30), ["Jan 2026", "Mar 2026", "Mei 2026", "Jul 2026", "Sep 2026", "Nov 2026"]),
    (date(2026, 12, 1), date(2026, 12, 30), ["Des 2026"])])
def test_axis_of_the_monthly_chart_is_in_indonesian(start, end, expected):
    ticks, names = d.month_ticks(d.monthly_counts(quakes(), start, end))
    assert names == expected and len(ticks) == len(names)


def test_comparison_needs_both_magnitudes():
    df = quakes().assign(in_usgs=True, in_bmkg=True, usgs_magnitude=[5.0] + [None] * 4, bmkg_magnitude=5.4)
    found = d.source_comparison(df)
    assert (found["both"], len(found["pairs"])) == (5, 1) and found["mean_diff"] == pytest.approx(0.4)
    assert d.source_comparison(df[1:])["mean_diff"] is None


def test_list_leaves_out_only_the_last_columns_when_they_are_empty():
    df = quakes().assign(depth_km=10.0, felt_description=None, tsunami_potential=None)
    table = d.latest_table(df, 2)
    assert table.to_dict("records")[0] == {
        "Waktu (WIB)": "16 Des 2026, 07.47", "Magnitudo": "3,8", "Kota terdekat": "43 km barat daya Ruteng",
        "Wilayah": "Laut, dekat Nusa Tenggara Timur", "Kedalaman": "10 km", "Magnitudo menurut": "BMKG",
        "Dirasakan": "ya"}
    table = d.latest_table(df[df["earthquake_id"] == "d"].assign(magnitude=float("nan")))
    assert "Dirasakan" not in table and table["Magnitudo"].tolist() == ["–"]


def test_date_filter_uses_the_wib_date():
    df = quakes()  # quake c: 16 Dec 00:47 UTC = 16 Dec 07:47 WIB; a quake at 18:30 UTC would be the next WIB day
    late = df.iloc[[2]].assign(event_time_utc=pd.Timestamp("2026-12-15 18:30", tz="UTC"))
    late["event_date_wib"] = late["event_time_utc"].dt.tz_convert(d.WIB).dt.date
    assert len(d.filter_quakes(late, date(2026, 12, 16), date(2026, 12, 16), 0)) == 1


def test_biggest_quake_is_the_most_recent_of_the_ties():
    k = d.kpis(quakes())
    assert k["total"] == 5 and k["m5_plus"] == 3 and k["felt"] == 3
    assert k["biggest"]["earthquake_id"] == "b"  # 7,5 in 2018 beats the 7,5 from 2016
    assert k["biggest_ties"] == 2
    assert d.biggest_note(k) == "2 gempa, terbaru: Sulawesi Tengah, 28 Sep 2018"
    assert d.biggest_note(d.kpis(quakes().query("magnitude < 7"))) == "Nusa Tenggara Barat, 5 Agu 2018"
    assert d.kpis(quakes().iloc[0:0])["biggest"] is None
    for nothing_known in (quakes().iloc[0:0], quakes().assign(magnitude=float("nan"))):
        assert d.biggest_note(d.kpis(nothing_known)) == ""


def test_monthly_counts_show_empty_months_as_zero():
    df = quakes()
    monthly = d.monthly_counts(df[df["earthquake_id"].isin(["a", "b"])])  # Aug and Sep 2018
    assert monthly["label"].tolist() == ["Agu 2018", "Sep 2018"]
    monthly = d.monthly_counts(df[df["earthquake_id"].isin(["a", "d"])])  # Aug 2018 .. Dec 2026
    assert monthly["count"].sum() == 2 and len(monthly) == 101 and (monthly["count"] == 0).sum() == 99


@pytest.mark.parametrize(
    ("part", "age", "expected"),
    [("bmkg", timedelta(minutes=10), "ok"), ("bmkg", timedelta(minutes=45), "late"),
     ("bmkg", timedelta(hours=3), "stopped"), ("usgs", timedelta(hours=1), "ok"),
     ("usgs", timedelta(hours=4), "late"), ("published", timedelta(hours=7), "stopped"),
     ("unpublished", timedelta(minutes=1), "ok"), ("unpublished", timedelta(minutes=45), "late"),
     ("unpublished", timedelta(hours=3), "stopped")],
)
def test_freshness(part, age, expected):
    assert d.freshness(part, NOW - age, NOW) == expected


def test_one_stopped_part_makes_the_whole_status_red():
    health = {"bmkg": NOW, "usgs": NOW, "published": NOW, "unpublished": None, "backup": None}
    assert d.overall_freshness(health, NOW) == "ok"  # nothing waits to be published; the backup is not the page's
    assert d.overall_freshness({**health, "published": None}, NOW) == "stopped"


@pytest.mark.parametrize(
    ("waiting", "published", "expected"),
    [(None, 50, ("ok", "BMKG dicek 8 menit lalu · USGS dicek 55 menit lalu")),
     # Both checks are on time, but the page does not have everything they brought: it says so at once.
     (1, 50, ("ok", "Data baru sedang diproses. Halaman ini terakhir diperbarui 50 menit lalu.")),
     (40, 50, ("late", "Data terbaru belum tampil. Halaman ini terakhir diperbarui 50 menit lalu.")),
     (180, 200, ("stopped", "Data terbaru belum tampil. Halaman ini terakhir diperbarui 3 jam lalu.")),
     (None, 180, ("late", "Halaman ini terakhir diperbarui 3 jam lalu."))],  # nothing known to be missing
)
def test_the_page_says_when_it_does_not_show_all_that_came_in(waiting, published, expected):
    health = {"bmkg": NOW - timedelta(minutes=8), "usgs": NOW - timedelta(minutes=55),
              "published": NOW - timedelta(minutes=published),
              "unpublished": NOW - timedelta(minutes=waiting) if waiting else None}
    assert (d.overall_freshness(health, NOW), d.freshness_note(health, NOW)) == expected
    assert d.status_report(health, NOW)["ok"] == (expected[0] != "stopped")  # what the monitor asks


def test_the_monitor_alarms_when_a_part_stopped_not_when_it_is_late():
    health = {"bmkg": NOW - timedelta(minutes=45), "usgs": NOW, "published": NOW, "backup": NOW - timedelta(days=8)}
    assert d.status_report({**health, "unpublished": None}, NOW)["ok"]  # nothing waits: that is fine
    report = d.status_report(health, NOW)
    assert report["ok"] and report["parts"]["backup"] == {"state": "late", "last": "2026-12-09T03:00:00+00:00"}
    for part in health:
        assert not d.status_report({**health, part: None}, NOW)["ok"]  # never ran
        assert not d.status_report({**health, part: NOW - timedelta(days=15)}, NOW)["ok"]


def test_felt_text_never_shows_none_or_nan():
    rows = pd.DataFrame({"felt_description": ["III Kab. Manggarai", None, float("nan"), "  "],
                         "has_felt_report": [True, True, False, False]})
    assert [d.felt_text(r) for _, r in rows.iterrows()] == ["III Kab. Manggarai", "ya", "–", "–"]


def test_unknown_magnitude_and_depth_still_show():
    df = quakes()
    df.loc[0, "magnitude"] = float("nan")
    df.loc[1, "magnitude"] = -0.2
    all_time = (date(2016, 1, 1), date(2026, 12, 31))
    assert len(d.filter_quakes(df, *all_time, None)) == 5  # "semua" keeps unknown and negative magnitudes
    assert len(d.filter_quakes(df, *all_time, 5)) == 1
    assert d.magnitude_label(df.loc[0]) == "Magnitudo tidak diketahui" and d.fmt_mag(float("nan")) == "–"
    assert [d.fmt_depth(x) for x in (69.8, float("nan"), None)] == ["69 km", "tidak diketahui", "tidak diketahui"]


def test_monthly_counts_cover_the_selected_period():
    df = quakes()
    monthly = d.monthly_counts(df[df["earthquake_id"] == "a"], date(2018, 6, 1), date(2018, 10, 31))
    assert monthly["label"].tolist() == ["Jun 2018", "Jul 2018", "Agu 2018", "Sep 2018", "Okt 2018"]
    assert monthly["count"].tolist() == [0, 0, 1, 0, 0]


def test_monthly_counts_split_off_the_quakes_only_bmkg_has():
    df = quakes()  # December 2026: c only BMKG, d USGS
    df.loc[3, "in_bmkg"] = True  # in both catalogues: comparable with earlier years, so not split off
    december = d.monthly_counts(df).set_index("label").loc["Des 2026"]
    assert (december["count"], december["usgs"], december["only_bmkg"]) == (2, 1, 1)
    empty = d.monthly_counts(df.iloc[0:0], date(2026, 12, 1), date(2026, 12, 31))
    assert empty[["count", "usgs", "only_bmkg"]].to_numpy().tolist() == [[0, 0, 0]]
