"""Data and wording for the dashboard (dashboard/app.py), kept apart from the UI so it can be tested.

The dashboard reads only schema `published` (marts that passed every dbt test, see `quake transform`)
plus a few raw timestamps for the data-health status. Text is Indonesian, numbers use Indonesian
formatting (23.916; 5,4) and times are shown in WIB.
"""

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import psycopg

WIB = "Asia/Jakarta"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
DEPTH_ORDER = ["dangkal", "menengah", "dalam", "tidak diketahui"]  # USGS sometimes publishes no depth
BMKG_FEEDS = ("gempaterkini", "gempadirasakan", "autogempa", "inatews")  # inatews: the InaTEWS catalogue
OUTSIDE_PROVINCES = "Di luar provinsi Indonesia"
BMKG_SINCE = date(2026, 12, 1)  # the month in which this pipeline began to collect BMKG's data, small quakes included

FACTS_SQL = """
select f.earthquake_id, f.event_time_utc, f.event_date_wib, f.lat, f.lon, f.depth_km, f.depth_class,
       f.magnitude, f.magnitude_type, f.magnitude_class, f.primary_source, f.in_usgs, f.in_bmkg,
       f.location_type, f.province_iso, p.province_name, p.region, f.country_name_id, f.has_felt_report,
       f.felt_description, f.tsunami_potential, f.usgs_magnitude, f.usgs_magnitude_type, f.bmkg_magnitude,
       f.source_time_diff_s, f.source_distance_km
from published.fct_earthquakes as f
left join published.dim_province as p using (province_iso)
"""


def load_facts(conn: psycopg.Connection) -> pd.DataFrame:
    cur = conn.execute(FACTS_SQL)
    df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    df["event_time_utc"] = pd.to_datetime(df["event_time_utc"], utc=True)
    df["event_date_wib"] = pd.to_datetime(df["event_date_wib"]).dt.date
    for column in ("lat", "lon", "depth_km", "magnitude", "usgs_magnitude", "bmkg_magnitude",
                   "source_time_diff_s", "source_distance_km"):
        df[column] = pd.to_numeric(df[column])
    return df


def load_provinces(conn: psycopg.Connection) -> dict:
    """Province shapes as GeoJSON for the choropleth, simplified (~1 km) so the page stays light."""
    rows = conn.execute("""
        select province_iso, province_name, st_asgeojson(st_simplifypreservetopology(geom, 0.01))::json
        from published.dim_province
    """).fetchall()
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"iso": iso, "name": name}, "geometry": geometry}
        for iso, name, geometry in rows
    ]}


def load_build_info(conn: psycopg.Connection) -> dict | None:
    """What the last published dbt build verified (written by `quake transform`)."""
    cur = conn.execute("select published_at, dbt_version, models, tests_passed, tests_warned from published.build_info")
    row = cur.fetchone()
    return dict(zip([c.name for c in cur.description], row, strict=True)) if row else None


def load_snapshot(conn: psycopg.Connection) -> dict:
    """Facts, province shapes and build info of one single publication. Use a fresh connection.

    All three are read in one transaction, which keeps a share lock on every table it has read until the
    end. `quake transform` replaces the published tables in one transaction too, in the order fact,
    dimensions, ..., build_info. Reading in the same order means neither side can hold a table the other
    is waiting for (no deadlock), and a publish can never land between two of our reads: either it
    finished before our first read, or it waits until we are done.
    """
    with conn.transaction():
        facts = load_facts(conn)  # locks fct_earthquakes, then dim_province (as the publisher does)
        provinces = load_provinces(conn)
        build = load_build_info(conn)  # build_info last, as the publisher does
    return {"facts": facts, "provinces": provinces, "build": build}


def load_health(conn: psycopg.Connection) -> dict[str, datetime | None]:
    """When each part of the pipeline last delivered: BMKG snapshot, USGS check, published marts, backup.

    BMKG counts as its worst feed: each live snapshot (`quake bmkg`) records a heartbeat per feed that was
    fetched and loaded. One feed that keeps failing is enough to show a warning; replaying files does not count.
    "published" is build_info.published_at: written by every publish, so it also tells the dashboard which
    publication is the newest (a checkpoint with greatest() would not change if the clock went back).
    "unpublished" is the odd one out: since when BMKG data has been waiting to be published. None: nothing waits.
    "backup" is written by scripts/backup.sh and only concerns the owner (status_report), not the page.
    """
    exists = conn.execute("select to_regclass('published.build_info')").fetchone()[0]  # not before the 1st publish
    # One statement sees one moment. With two, a publish in between would look like new data that still waits.
    rows = dict(conn.execute("select name, value from raw.ingest_state" + (
        " union all select 'published', published_at from published.build_info" if exists else "")).fetchall())
    feeds = [rows.get(f"bmkg_{feed}_snapshot") for feed in BMKG_FEEDS]
    return {"bmkg": None if None in feeds else min(feeds), "usgs": rows.get("usgs_updated_after"),
            "published": rows.get("published"), "unpublished": rows.get("bmkg_unpublished"),
            "backup": rows.get("backup")}


# ------------------------------------------------------------------ filtering and numbers

def filter_quakes(df: pd.DataFrame, start: date, end: date, min_magnitude: float | None,
                  regions: list[str] | None = None, source: str = "Semua") -> pd.DataFrame:
    """min_magnitude None = no magnitude filter (also keeps unknown magnitudes);
    regions: island groups (e.g. "Sulawesi") and/or OUTSIDE_PROVINCES; None or [] = all."""
    keep = df["event_date_wib"].between(start, end)
    if min_magnitude is not None:
        keep &= df["magnitude"] >= min_magnitude
    if regions:
        region = df["region"].fillna(OUTSIDE_PROVINCES)
        keep &= region.isin(regions)
    if source == "BMKG":
        keep &= df["in_bmkg"]
    elif source == "USGS":
        keep &= df["in_usgs"]
    return df[keep]


def kpis(df: pd.DataFrame) -> dict:
    """biggest: the most recent quake with the highest magnitude; biggest_ties: how many share that magnitude."""
    ranked = df.sort_values(["magnitude", "event_time_utc"], ascending=False)
    biggest = ranked.iloc[0] if len(ranked) else None
    return {
        "total": len(df),
        "m5_plus": int((df["magnitude"] >= 5).sum()),
        "felt": int(df["has_felt_report"].sum()),
        "biggest": biggest,
        "biggest_ties": int((df["magnitude"] == biggest["magnitude"]).sum()) if biggest is not None else 0,
    }


def monthly_counts(df: pd.DataFrame, start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """Quakes per month (WIB dates), with empty months included as 0 so gaps are visible.
    start/end: the selected period, so empty months at its edges show as 0 too (default: the data's range).
    usgs / only_bmkg split the count: USGS has recorded the same way since 2016, so those numbers compare over the
    years. The quakes only BMKG has start in December 2026 (BMKG_SINCE) and would look like a sudden rise."""
    months = pd.to_datetime(df["event_date_wib"]).dt.to_period("M")
    first = pd.Period(start, "M") if start else (months.min() if len(months) else None)
    last = pd.Period(end, "M") if end else (months.max() if len(months) else None)
    if first is None or last is None:
        return pd.DataFrame({"month": [], "count": [], "usgs": [], "only_bmkg": [], "label": []})
    every = pd.period_range(first, last, freq="M")
    count, usgs = (m.value_counts().reindex(every, fill_value=0).to_numpy() for m in (months, months[df["in_usgs"]]))
    out = pd.DataFrame({"month": every.to_timestamp(), "count": count, "usgs": usgs, "only_bmkg": count - usgs})
    out["label"] = [f"{MONTHS[m.month - 1]} {m.year}" for m in out["month"]]
    return out


def latest(df: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    return df.sort_values("event_time_utc", ascending=False).head(n)


def province_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Quakes per province (on land or at sea nearest to it), most first."""
    located = df[df["province_iso"].notna()]
    out = (located.groupby(["province_iso", "province_name"])
           .agg(gempa=("earthquake_id", "size"), m5=("magnitude", lambda m: int((m >= 5).sum())))
           .reset_index().sort_values(["gempa", "province_name"], ascending=[False, True]))
    return out


def province_by_year(df: pd.DataFrame) -> pd.DataFrame:
    """Rows: provinces (most quakes first); columns: years; values: number of quakes."""
    located = df[df["province_name"].notna()]
    table = pd.crosstab(located["province_name"], pd.to_datetime(located["event_date_wib"]).dt.year)
    table = table.loc[table.sum(axis=1).sort_values(ascending=False).index]
    table.index.name, table.columns.name = "Provinsi", None
    return table


def source_comparison(df: pd.DataFrame) -> dict:
    """How the two catalogues relate in the selection: overlap counts and the matched pairs."""
    both = df[df["in_usgs"] & df["in_bmkg"]]
    return {
        "both": len(both),
        "usgs_only": int((df["in_usgs"] & ~df["in_bmkg"]).sum()),
        "bmkg_only": int((df["in_bmkg"] & ~df["in_usgs"]).sum()),
        "pairs": both,
        "mean_diff": float((both["bmkg_magnitude"] - both["usgs_magnitude"]).mean()) if len(both) else None,
    }


def felt_text(row) -> str:
    """BMKG's own felt description (e.g. 'III Kab. Manggarai'), 'ya' for USGS felt reports, else '–'."""
    if pd.notna(row["felt_description"]) and str(row["felt_description"]).strip():
        return str(row["felt_description"]).strip()
    return "ya" if row["has_felt_report"] else "–"


def latest_table(df: pd.DataFrame, n: int = 50) -> pd.DataFrame:
    """The n most recent quakes, as a table with Indonesian headings."""
    rows = latest(df, n)
    return pd.DataFrame({
        "Waktu (WIB)": rows["event_time_utc"].map(lambda t: wib_time(t).removesuffix(" WIB")),
        "Magnitudo": rows["magnitude"].map(fmt_mag),
        "Lokasi": rows.apply(location_label, axis=1),
        "Sumber": rows.apply(lambda r: "BMKG" if r["primary_source"] == "BMKG" else f"USGS ({r['magnitude_type']})",
                             axis=1),
        "Kedalaman": rows["depth_km"].map(fmt_depth),
        "Dirasakan": rows.apply(felt_text, axis=1),
        "Potensi tsunami (BMKG)": rows["tsunami_potential"].fillna("–"),
    })


# ------------------------------------------------------------------ wording (Indonesian)

def fmt_int(n: int) -> str:
    """23916 -> '23.916'"""
    return f"{n:,}".replace(",", ".")


def fmt_mag(m: float | None) -> str:
    """5.4 -> '5,4'; unknown -> '–'"""
    return "–" if pd.isna(m) else f"{m:.1f}".replace(".", ",")


def fmt_depth(km: float | None) -> str:
    """33.4 -> '33 km'; unknown -> 'tidak diketahui'"""
    return "tidak diketahui" if pd.isna(km) else f"{round(km)} km"


def magnitude_source(row) -> str:
    """Whose magnitude is shown: 'BMKG' or 'USGS, mb' (USGS with its magnitude type)."""
    return "BMKG" if row["primary_source"] == "BMKG" else f"USGS, {row['magnitude_type']}"


def magnitude_label(row) -> str:
    """'Magnitudo 5,4 (BMKG)' or 'Magnitudo 4,6 (USGS, mb)'. Never converted to 'SR'."""
    if pd.isna(row["magnitude"]):
        return "Magnitudo tidak diketahui"
    return f"Magnitudo {fmt_mag(row['magnitude'])} ({magnitude_source(row)})"


def location_label(row) -> str:
    kind = row["location_type"]
    if kind == "land":
        return row["province_name"]
    if kind == "sea":
        return f"Laut, dekat {row['province_name']}"
    if kind == "foreign":
        return row["country_name_id"] or "Luar negeri"
    return "Laut lepas"


def biggest_note(k: dict) -> str:
    """Under the highest magnitude (k: kpis()): '3 gempa, terbaru: Maluku, 15 Agu 2026'; nothing if unknown."""
    quake, ties = k["biggest"], k["biggest_ties"]
    if not ties:  # no quakes, or none with a known magnitude
        return ""
    day = quake["event_date_wib"]
    where = f"{location_label(quake)}, {day.day} {MONTHS[day.month - 1]} {day.year}"
    return where if ties == 1 else f"{ties} gempa, terbaru: {where}"


def wib_time(ts: pd.Timestamp | datetime) -> str:
    """-> '16 Des 2026, 07.47 WIB'"""
    t = pd.Timestamp(ts).tz_convert(WIB)
    return f"{t.day} {MONTHS[t.month - 1]} {t.year}, {t:%H.%M} WIB"


def ago(ts: datetime | None, now: datetime | None = None) -> str:
    if ts is None:
        return "belum pernah"
    minutes = int(((now or datetime.now(UTC)) - ts).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} menit lalu"
    if minutes < 48 * 60:
        return f"{minutes // 60} jam lalu"
    return f"{minutes // (24 * 60)} hari lalu"


# How old each part may get before it counts as late or stopped. BMKG is snapshotted every 10 minutes and published
# when it sent something new; USGS is checked, and everything published, every hour. "unpublished": how long new BMKG
# data may wait for that. The backup runs daily, but on a computer that is not always on; for about 5 days nothing is
# at risk, because BMKG's catalogue still lists those quakes.
FRESHNESS = {
    "bmkg": (timedelta(minutes=30), timedelta(hours=2)),
    "usgs": (timedelta(hours=2), timedelta(hours=6)),
    "published": (timedelta(hours=2), timedelta(hours=6)),
    "unpublished": (timedelta(minutes=30), timedelta(hours=2)),
    "backup": (timedelta(days=7), timedelta(days=14)),
}
# Colour + word, never colour alone (validated status palette: good / warning / critical).
STATUS = {"ok": ("#0aac23", "Segar"), "late": ("#fbb315", "Terlambat"), "stopped": ("#dc3c3d", "Berhenti")}


def freshness(part: str, ts: datetime | None, now: datetime | None = None) -> str:
    """'ok', 'late' or 'stopped'."""
    if ts is None:
        return "ok" if part == "unpublished" else "stopped"
    late, stopped = FRESHNESS[part]
    age = (now or datetime.now(UTC)) - ts
    return "ok" if age <= late else "late" if age <= stopped else "stopped"


PUBLISHING = ("published", "unpublished")  # together: is what came in also on the page?


def overall_freshness(health: dict, now: datetime | None = None, parts=("bmkg", "usgs", *PUBLISHING)) -> str:
    """The worst status of these parts (default: all that bring data to the page): one bad part is enough to warn."""
    order = ["ok", "late", "stopped"]
    return max((freshness(part, health[part], now) for part in parts), key=order.index)


def freshness_note(health: dict, now: datetime | None = None) -> str:
    """Under the status on the first screen. When the sources were checked says how fresh the page is, but only if all
    they brought is on it. If not, this says so from the first minute, long before the status changes colour."""
    state, waits = overall_freshness(health, now, PUBLISHING), health["unpublished"]
    if state == "ok" and not waits:
        return f"BMKG dicek {ago(health['bmkg'], now)} · USGS dicek {ago(health['usgs'], now)}"
    news = "" if not waits else "Data baru sedang diproses. " if state == "ok" else "Data terbaru belum tampil. "
    return f"{news}Halaman ini terakhir diperbarui {ago(health['published'], now)}."


def status_report(health: dict, now: datetime | None = None) -> dict:
    """For the monitor (dashboard/server.py). ok: nothing has stopped; a part that is only late may still recover."""
    parts = {part: {"state": freshness(part, ts, now), "last": ts and ts.isoformat()} for part, ts in health.items()}
    return {"ok": all(part["state"] != "stopped" for part in parts.values()), "parts": parts}
