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
DEPTH_ORDER = ["dangkal", "menengah", "dalam"]
OUTSIDE_PROVINCES = "Di luar provinsi Indonesia"

FACTS_SQL = """
select f.earthquake_id, f.event_time_utc, f.event_date_wib, f.lat, f.lon, f.depth_km, f.depth_class,
       f.magnitude, f.magnitude_type, f.magnitude_class, f.primary_source, f.in_usgs, f.in_bmkg,
       f.location_type, p.province_name, p.region, f.country_name_id, f.has_felt_report,
       f.felt_description, f.tsunami_potential
from published.fct_earthquakes as f
left join published.dim_province as p using (province_iso)
"""


def load_facts(conn: psycopg.Connection) -> pd.DataFrame:
    cur = conn.execute(FACTS_SQL)
    df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    df["event_time_utc"] = pd.to_datetime(df["event_time_utc"], utc=True)
    df["event_date_wib"] = pd.to_datetime(df["event_date_wib"]).dt.date
    for column in ("lat", "lon", "depth_km", "magnitude"):
        df[column] = pd.to_numeric(df[column])
    return df


def load_health(conn: psycopg.Connection) -> dict[str, datetime | None]:
    """When each part of the pipeline last delivered: BMKG snapshot, USGS check, published marts."""
    row = conn.execute("""
        select (select max(last_loaded_at) from raw.bmkg_events),
               (select value from raw.ingest_state where name = 'usgs_updated_after'),
               (select value from raw.ingest_state where name = 'marts_published')
    """).fetchone()
    return {"bmkg": row[0], "usgs": row[1], "published": row[2]}


# ------------------------------------------------------------------ filtering and numbers

def filter_quakes(df: pd.DataFrame, start: date, end: date, min_magnitude: float,
                  regions: list[str] | None = None, source: str = "Semua") -> pd.DataFrame:
    """regions: island groups (e.g. "Sulawesi") and/or OUTSIDE_PROVINCES; None or [] = all."""
    keep = df["event_date_wib"].between(start, end) & (df["magnitude"] >= min_magnitude)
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


def monthly_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Quakes per month (WIB dates), with empty months included as 0 so gaps are visible."""
    if df.empty:
        return pd.DataFrame({"month": [], "count": [], "label": []})
    months = pd.to_datetime(df["event_date_wib"]).dt.to_period("M")
    counts = months.value_counts().sort_index()
    counts = counts.reindex(pd.period_range(counts.index.min(), counts.index.max(), freq="M"), fill_value=0)
    out = pd.DataFrame({"month": counts.index.to_timestamp(), "count": counts.to_numpy()})
    out["label"] = [f"{MONTHS[m.month - 1]} {m.year}" for m in out["month"]]
    return out


def latest(df: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    return df.sort_values("event_time_utc", ascending=False).head(n)


# ------------------------------------------------------------------ wording (Indonesian)

def fmt_int(n: int) -> str:
    """23916 -> '23.916'"""
    return f"{n:,}".replace(",", ".")


def fmt_mag(m: float) -> str:
    """5.4 -> '5,4'"""
    return f"{m:.1f}".replace(".", ",")


def magnitude_label(row) -> str:
    """'Magnitudo 5,4 (BMKG)' or 'Magnitudo 4,6 (USGS, mb)'. Never converted to 'SR' (see the guide)."""
    source = "BMKG" if row["primary_source"] == "BMKG" else f"USGS, {row['magnitude_type']}"
    return f"Magnitudo {fmt_mag(row['magnitude'])} ({source})"


def location_label(row) -> str:
    kind = row["location_type"]
    if kind == "land":
        return row["province_name"]
    if kind == "sea":
        return f"Laut, dekat {row['province_name']}"
    if kind == "foreign":
        return row["country_name_id"] or "Luar negeri"
    return "Laut lepas"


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


# How old each part may get before it counts as late or stopped. BMKG is snapshotted every 10 minutes,
# USGS checked and the marts published every hour.
FRESHNESS = {
    "bmkg": (timedelta(minutes=30), timedelta(hours=2)),
    "usgs": (timedelta(hours=2), timedelta(hours=6)),
    "published": (timedelta(hours=2), timedelta(hours=6)),
}
STATUS = {"ok": ("🟢", "Segar"), "late": ("🟡", "Terlambat"), "stopped": ("🔴", "Berhenti")}


def freshness(part: str, ts: datetime | None, now: datetime | None = None) -> str:
    """'ok', 'late' or 'stopped'."""
    if ts is None:
        return "stopped"
    late, stopped = FRESHNESS[part]
    age = (now or datetime.now(UTC)) - ts
    return "ok" if age <= late else "late" if age <= stopped else "stopped"


def overall_freshness(health: dict, now: datetime | None = None) -> str:
    """The worst status of the three parts: one bad part is enough to warn."""
    order = ["ok", "late", "stopped"]
    return max((freshness(part, ts, now) for part, ts in health.items()), key=order.index)
