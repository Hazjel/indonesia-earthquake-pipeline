"""Dashboard: `uv run streamlit run dashboard/app.py` (or the `dashboard` service in docker compose).

Layout follows docs/design-thinking-dashboard.md: the top layer answers four questions without scrolling
(where do quakes happen most, the latest quakes, the trend, can the data be trusted); detail tabs follow.
"""

import html
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import psycopg
import streamlit as st

from quake import dashboard as d

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")
# Colours from a validated palette (colour-blind safe, see the guide): one blue, light -> dark = shallow -> deep.
DEPTH_COLOURS = {"dangkal": "#84b9f3", "menengah": "#257de0", "dalam": "#0f4a96", "tidak diketahui": "#a3a3a3"}
DEPTH_NAMES = {"dangkal": "dangkal (< 70 km)", "menengah": "menengah (70–300 km)", "dalam": "dalam (≥ 300 km)",
               "tidak diketahui": "tidak diketahui"}
BAR_COLOUR = "#257de0"
# Sequential blue (light = few, dark = many) for the province map, from the same validated ramp.
SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
INK, INK_2, GRID, BORDER = "#16202e", "#5b6676", "#e7ebf0", "#dde3eb"
FONT = "'Plus Jakarta Sans', sans-serif"  # loaded by the theme (.streamlit/config.toml)

st.set_page_config(page_title="Gempa Indonesia", page_icon="🌏", layout="wide")
st.html(f"<style>{(Path(__file__).parent / 'style.css').read_text(encoding='utf-8')}</style>")

# One look for every chart: the page font, muted axes, white tooltips.
pio.templates["quake"] = go.layout.Template(layout=dict(
    font=dict(family=FONT, color=INK_2, size=12),
    paper_bgcolor="white", plot_bgcolor="white", modebar=dict(bgcolor="rgba(0,0,0,0)"),
    hoverlabel=dict(bgcolor="white", bordercolor=BORDER, font=dict(family=FONT, color=INK, size=13)),
    legend=dict(font=dict(color=INK_2)),
))
pio.templates.default = "plotly_white+quake"


@st.cache_data(max_entries=2, show_spinner="Memuat data gempa…")
def snapshot(version):
    """Facts, province shapes and build info from one publication, cached together.
    version: when the data was last published (from health()); a new publication = a new cache entry."""
    with psycopg.connect(DATABASE_URL) as conn:
        return d.load_snapshot(conn)


@st.cache_data(ttl=60)
def health():
    with psycopg.connect(DATABASE_URL) as conn:
        return d.load_health(conn)


def show(fig):
    """Every chart: Indonesian number format (5,4 and 5.000) and no Plotly logo."""
    fig.update_layout(separators=",.")
    st.plotly_chart(fig, width="stretch", theme=None, config={"displaylogo": False})  # our template, not Streamlit's


def page_header():
    st.html("<p class='qk-overline'>Data gempa · USGS dan BMKG</p>"
            "<h1 class='qk-title'>Gempa di sekitar Indonesia</h1>"
            "<p class='qk-sub'>Sejak 2016 · diperbarui otomatis setiap jam · waktu dalam WIB</p>")


def status_tile(title: str, state: str | None, note: str, hover: str = ""):
    """A card like st.metric, with a coloured dot next to the status word (never colour alone)."""
    colour, word = d.STATUS[state] if state else ("#a3a3a3", "Tidak diketahui")
    st.html(f"<div class='qk-card' title='{html.escape(hover)}'><div class='qk-label'>{html.escape(title)}</div>"
            f"<div class='qk-status'><span class='qk-dot' style='background:{colour}'></span>{word}</div>"
            f"<div class='qk-note'>{html.escape(note)}</div></div>")


def wait_and_retry(message: str):
    """Shown on a fresh install (nothing published yet) or when the database is unreachable; checks again."""
    page_header()
    st.info(message, icon=":material/hourglass_top:")
    time.sleep(30)
    st.rerun()


try:
    version = health()["published"]
    snap = snapshot(version)
except psycopg.errors.UndefinedTable:  # schema `published` does not exist yet
    wait_and_retry("Data pertama sedang disiapkan oleh pipeline (unduh riwayat USGS lalu tes dbt; "
                   "pada instalasi baru bisa 10–20 menit). Halaman ini memeriksa lagi setiap 30 detik.")
except psycopg.OperationalError:
    wait_and_retry("Database belum bisa dihubungi. Halaman ini mencoba lagi setiap 30 detik.")
df_all = snap["facts"]
if df_all.empty:
    wait_and_retry("Belum ada data gempa yang lolos tes. Halaman ini memeriksa lagi setiap 30 detik.")

# ------------------------------------------------------------------ sidebar: filters
with st.sidebar:
    st.header("Filter")
    first, last = df_all["event_date_wib"].min(), df_all["event_date_wib"].max()
    # Keyed widget: the user's choice survives reruns, also when a new publication moves `last`. The choice is
    # clipped to the new bounds, and a choice that ended at the newest day keeps ending at the newest day.
    chosen = st.session_state.get("period")
    if not chosen:  # first visit, or the field was cleared
        st.session_state["period"] = (first, last)
    elif len(chosen) == 1:  # a half-picked range (one date so far): only kept inside the bounds
        st.session_state["period"] = (min(max(chosen[0], first), last),)
    else:
        keep_end = last if chosen[1] == st.session_state.get("period_last") else min(chosen[1], last)
        keep_start = max(chosen[0], first)
        st.session_state["period"] = (keep_start, keep_end) if keep_start <= keep_end else (first, last)
    st.session_state["period_last"] = last
    period = st.date_input("Rentang tanggal (WIB)", key="period", min_value=first, max_value=last,
                           format="DD/MM/YYYY")
    start, end = period if len(period) == 2 else (period[0], period[0])
    min_mag = st.select_slider("Magnitudo minimum", options=[None, 3.0, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0],
                               value=None, format_func=lambda m: "semua" if m is None else d.fmt_mag(m))
    regions = st.multiselect(
        "Wilayah", ["Sumatera", "Jawa", "Bali dan Nusa Tenggara", "Kalimantan", "Sulawesi", "Maluku", "Papua",
                    d.OUTSIDE_PROVINCES],
        placeholder="Semua wilayah",
    )
    source = st.radio("Tercatat oleh", ["Semua", "BMKG", "USGS"], horizontal=True)

df = d.filter_quakes(df_all, start, end, min_mag, regions, source)
k = d.kpis(df)
monthly = d.monthly_counts(df, start, end)


def checked_health():
    """health() for the parts that refresh themselves. None if the database is unreachable. When data newer
    than what this page shows has been published, the whole page reruns, so status and data stay in step."""
    try:
        status = health()
    except psycopg.Error:
        return None
    if status["published"] != version:
        st.rerun(scope="app")
    return status


@st.fragment(run_every="60s")
def freshness_card():
    """Re-checked every minute, so a page left open turns yellow/red when the pipeline stops."""
    status = checked_health()
    if status is None:
        status_tile("Data terakhir masuk", None, "Database tidak bisa dihubungi; dicoba lagi setiap menit.")
        return
    status_tile("Data terakhir masuk", d.overall_freshness(status),
                f"BMKG {d.ago(status['bmkg'])} · USGS {d.ago(status['usgs'])}",
                "Hijau: data BMKG dan USGS masuk sesuai jadwal. Kuning: terlambat. Merah: berhenti.")


# ------------------------------------------------------------------ top layer
page_header()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Jumlah gempa", d.fmt_int(k["total"]), border=True, chart_data=monthly["count"].tolist(),
          chart_type="bar", help="Grafik kecil: jumlah gempa per bulan. Grafik lengkapnya ada di bawah.")
c2.metric("Magnitudo 5 ke atas", d.fmt_int(k["m5_plus"]), border=True,
          help="Magnitudo 5 ke atas biasanya dirasakan luas dan bisa merusak bangunan di dekat pusat gempa.")
if k["biggest"] is not None:
    b = k["biggest"]
    c3.metric("Magnitudo terbesar", d.fmt_mag(b["magnitude"]), border=True,
              help="Di berita, angka magnitudo ini biasa disebut 'SR'.")
    prefix = f"{k['biggest_ties']} gempa dengan magnitudo ini; terbaru: " if k["biggest_ties"] > 1 else ""
    c3.caption(f"{prefix}{d.location_label(b)}, {d.wib_time(b['event_time_utc'])}")
with c4:
    freshness_card()

# Latest quakes first: on a phone the columns stack, and someone who just felt a quake wants that list
# before the map (persona Rina in docs/design-thinking-dashboard.md).
recent_col, map_col = st.columns([1, 2])
recent_card = recent_col.container(key="card-recent")
map_card = map_col.container(key="card-map")

with map_card:
    st.subheader("Di mana gempa terjadi?")
    if df.empty:
        st.info("Tidak ada gempa yang cocok dengan filter.")
    else:
        points = df.assign(
            ukuran=((df["magnitude"] - 2).clip(lower=0.5) ** 2).fillna(0.25),
            lokasi=df.apply(d.location_label, axis=1),
            waktu=df["event_time_utc"].map(d.wib_time),
            magnitudo=df.apply(d.magnitude_label, axis=1),
            kedalaman=df["depth_km"].map(d.fmt_depth),
            depth_class=df["depth_class"].fillna("tidak diketahui"),
        )
        fig = px.scatter_map(
            points, lat="lat", lon="lon", color="depth_class", size="ukuran",
            category_orders={"depth_class": d.DEPTH_ORDER}, color_discrete_map=DEPTH_COLOURS,
            custom_data=["waktu", "magnitudo", "lokasi", "kedalaman"], size_max=11,
            map_style="carto-positron", center={"lat": -2.5, "lon": 118}, zoom=3.0, opacity=0.6, height=395,
        )
        fig.update_traces(hovertemplate="<b>%{customdata[1]}</b><br>%{customdata[2]}<br>"
                                        "%{customdata[0]}<br>Kedalaman %{customdata[3]}<extra></extra>")
        # Legend as HTML above the map: it wraps on a phone instead of covering the map.
        fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), showlegend=False)
        present = [c for c in d.DEPTH_ORDER if c in set(points["depth_class"])]
        st.html("<div class='qk-legend'><span class='qk-legend-title'>Kedalaman</span>" + "".join(
            f"<span><i style='background:{DEPTH_COLOURS[c]}'></i>{html.escape(DEPTH_NAMES[c])}</span>"
            for c in present) + "</div>")
        show(fig)
        st.caption("Titik besar = magnitudo besar. Gempa dangkal biasanya paling terasa di permukaan.")

with recent_card:
    st.subheader("Gempa terbaru")
    rows = []
    for _, q in d.latest(df).iterrows():
        strong = " strong" if q["magnitude"] >= 5 else ""  # M5+ stands out; the number itself carries the meaning
        meta = [d.wib_time(q["event_time_utc"]), d.magnitude_source(q)]
        meta += ["dirasakan"] if q["has_felt_report"] else []
        rows.append(
            f"<div class='qk-quake'><div class='qk-mag{strong}'>"
            f"<span class='qk-mag-num'>{d.fmt_mag(q['magnitude'])}</span>"
            f"<span class='qk-mag-cap'>magnitudo</span></div>"
            f"<div><div class='qk-place'>{html.escape(d.location_label(q))}</div>"
            f"<div class='qk-meta'>{html.escape(' · '.join(meta))}</div></div></div>")
    st.html("".join(rows) if rows else "<p class='qk-note'>Tidak ada gempa yang cocok dengan filter.</p>")
    st.caption("Di berita, angka magnitudo biasa disebut 'SR'.")

# ------------------------------------------------------------------ detail tabs
AXES = dict(plot_bgcolor="white", margin=dict(l=0, r=0, t=10, b=0))
tab_trend, tab_prov, tab_src, tab_list, tab_health = st.container(key="card-details").tabs(
    ["Tren", "Per provinsi", "BMKG vs USGS", "Daftar gempa", "Kesehatan data"])

with tab_trend:
    st.markdown("**Jumlah gempa per bulan** (sesuai filter di samping)")
    if not monthly.empty:
        bars = px.bar(monthly, x="month", y="count", custom_data=["label"], height=300)
        bars.update_traces(marker_color=BAR_COLOUR, hovertemplate="%{customdata[0]}: %{y} gempa<extra></extra>")
        bars.update_layout(**AXES, bargap=0.15, xaxis=dict(title=None, showgrid=False, color=INK_2),
                           yaxis=dict(title="Gempa per bulan", gridcolor=GRID, color=INK_2, rangemode="tozero"))
        show(bars)
    st.caption("Lonjakan biasanya berasal dari rentetan gempa susulan setelah satu gempa besar, "
               "misalnya Lombok (Agustus 2018) dan Palu (September 2018). Sejak Desember 2026 batangnya lebih "
               "tinggi karena katalog InaTEWS BMKG ikut mencatat gempa kecil; untuk membandingkan dengan "
               "tahun-tahun sebelumnya, pilih magnitudo minimum 4,0.")
    # Optional animation (design doc idea 10): only built when asked for, never plays by itself.
    # Plotly only adds play controls with two or more frames, so one month (or none) gets no animation.
    enough = pd.to_datetime(df["event_date_wib"]).dt.to_period("M").nunique() >= 2
    if st.toggle(":material/play_circle: Tampilkan peta animasi per bulan", disabled=not enough,
                 help="Peta diputar bulan demi bulan. Tekan ▶ di bawah peta." if enough
                 else "Animasi butuh gempa di paling sedikit dua bulan; perlebar filter."):
        frames = df.assign(
            bulan=pd.to_datetime(df["event_date_wib"]).dt.to_period("M").astype(str),
            ukuran=((df["magnitude"] - 2).clip(lower=0.5) ** 2).fillna(0.25),
            depth_class=df["depth_class"].fillna("tidak diketahui"),
        ).sort_values("event_time_utc")
        frames["label"] = frames["bulan"].map(lambda m: f"{d.MONTHS[int(m[5:]) - 1]} {m[:4]}")
        anim = px.scatter_map(
            frames, lat="lat", lon="lon", color="depth_class", size="ukuran", size_max=11, animation_frame="label",
            category_orders={"depth_class": d.DEPTH_ORDER}, color_discrete_map=DEPTH_COLOURS, hover_data={
                "ukuran": False, "lat": False, "lon": False, "label": False, "depth_class": False},
            map_style="carto-positron", center={"lat": -2.5, "lon": 118}, zoom=3.0, opacity=0.75, height=460,
        )
        anim.update_layout(margin=dict(l=0, r=0, t=0, b=0), showlegend=False)
        anim.layout.updatemenus[0].buttons[0].args[1]["frame"]["duration"] = 300  # ms per month
        anim.layout.sliders[0].currentvalue.prefix = ""
        show(anim)
        st.caption("Setiap langkah = satu bulan. Perhatikan Agustus 2018 (Lombok) dan September 2018 (Palu).")

with tab_prov:
    counts = d.province_counts(df)
    st.markdown("**Provinsi mana yang paling sering mengalami gempa?** "
                "Termasuk gempa di laut yang provinsi terdekatnya adalah provinsi itu.")
    map_col2, rank_col = st.columns([3, 2])
    with map_col2:
        choro = px.choropleth_map(
            counts, geojson=snap["provinces"], locations="province_iso", featureidkey="properties.iso", color="gempa",
            hover_name="province_name", color_continuous_scale=SEQUENTIAL, map_style="carto-positron",
            center={"lat": -2.5, "lon": 118}, zoom=3.0, opacity=0.85, height=420,
        )
        choro.update_traces(hovertemplate="<b>%{hovertext}</b><br>%{z:,} gempa<extra></extra>",
                            marker_line_color="white", marker_line_width=0.5)
        choro.update_layout(margin=dict(l=0, r=0, t=0, b=0),
                            coloraxis_colorbar=dict(title="Gempa", thickness=10, len=0.6, tickformat=",d"))
        show(choro)
    with rank_col:
        top = counts.head(10).iloc[::-1]
        rank = px.bar(top, x="gempa", y="province_name", orientation="h", height=420, text="gempa")
        rank.update_traces(marker_color=BAR_COLOUR, textposition="outside", cliponaxis=False,
                           texttemplate="%{x:,}", hovertemplate="%{y}: %{x:,} gempa<extra></extra>")
        rank.update_layout(**AXES, xaxis=dict(visible=False, range=[0, top["gempa"].max() * 1.18]),
                           yaxis=dict(title=None, color=INK))
        show(rank)
    st.markdown("**Per provinsi per tahun**")
    st.dataframe(d.province_by_year(df).style.format(thousands="."), width="stretch", height=320)
    st.caption("Peta memakai 34 provinsi (batas 2017). Sejak 2022 Indonesia punya 38 provinsi; gempa di empat "
               "provinsi baru Papua masih tercatat sebagai Papua atau Papua Barat.")

with tab_src:
    cmp = d.source_comparison(df)
    s1, s2, s3 = st.columns(3)
    s1.metric("Tercatat di keduanya", d.fmt_int(cmp["both"]), border=True)
    s2.metric("Hanya USGS", d.fmt_int(cmp["usgs_only"]), border=True)
    s3.metric("Hanya BMKG", d.fmt_int(cmp["bmkg_only"]), border=True,
              help="Kebanyakan gempa kecil (di bawah sekitar magnitudo 4): BMKG mencatatnya, USGS tidak.")
    if cmp["both"]:
        pairs = cmp["pairs"].assign(lokasi=cmp["pairs"].apply(d.location_label, axis=1),
                                    waktu=cmp["pairs"]["event_time_utc"].map(d.wib_time))
        scatter = px.scatter(pairs, x="usgs_magnitude", y="bmkg_magnitude", custom_data=["lokasi", "waktu"],
                             height=380)
        lo, hi = pairs[["usgs_magnitude", "bmkg_magnitude"]].min().min() - 0.2, \
            pairs[["usgs_magnitude", "bmkg_magnitude"]].max().max() + 0.2
        scatter.add_shape(type="line", x0=lo, y0=lo, x1=hi, y1=hi, line=dict(color="#c2c2c2", dash="dash"))
        scatter.update_traces(marker=dict(color=BAR_COLOUR, size=10, line=dict(color="white", width=2)),
                              hovertemplate="%{customdata[0]}<br>%{customdata[1]}<br>"
                                            "USGS %{x} · BMKG %{y}<extra></extra>")
        scatter.update_layout(**AXES, xaxis=dict(title="Magnitudo menurut USGS", gridcolor=GRID, range=[lo, hi]),
                              yaxis=dict(title="Magnitudo menurut BMKG", gridcolor=GRID, range=[lo, hi]))
        show(scatter)
        st.caption(f"Garis putus-putus = kedua lembaga memberi angka yang sama. Titik di atas garis berarti BMKG "
                   f"memberi angka lebih tinggi; rata-rata selisihnya {d.fmt_mag(cmp['mean_diff'])}. "
                   f"Ini baru {cmp['both']} pasangan, karena BMKG hanya menyimpan gempa terbaru dan riwayatnya kita "
                   f"kumpulkan sendiri sejak Desember 2026. Jenis magnitudonya juga bisa berbeda.")
    else:
        st.info("Belum ada gempa yang tercatat di kedua sumber dalam filter ini.")

with tab_list:
    st.markdown("**50 gempa terakhir** (sesuai filter). Di berita, angka magnitudo biasa disebut 'SR'.")
    st.dataframe(d.latest_table(df), width="stretch", hide_index=True, height=520)


@st.fragment(run_every="60s")
def health_panel():
    """Re-checked every minute, like the card at the top."""
    status, info = checked_health(), snap["build"]
    if status is None:
        st.warning("Database tidak bisa dihubungi; status dicoba lagi setiap menit.", icon=":material/help:")
        return
    parts = {"bmkg": ("Snapshot BMKG", "setiap 10 menit"), "usgs": ("Pemeriksaan USGS", "setiap jam"),
             "published": ("Publikasi data teruji", "setiap jam, setelah semua tes penghalang lolos")}
    h1, h2, h3 = st.columns(3)
    for col, (part, (name, schedule)) in zip((h1, h2, h3), parts.items(), strict=True):
        when = d.wib_time(status[part]) if status[part] else "belum pernah"
        with col:
            status_tile(name, d.freshness(part, status[part]),
                        f"Terakhir: {when} ({d.ago(status[part])}). Jadwal: {schedule}.")
    if info:
        st.success(f"Data yang tampil berasal dari build dbt ini: {info['models']} model dibangun, "
                   f"{info['tests_passed']} tes kualitas lolos"
                   + (f", {info['tests_warned']} tes peringatan perlu dilihat" if info["tests_warned"] else "")
                   + f" (dbt {info['dbt_version']}, {d.wib_time(info['published_at'])}).", icon=":material/verified:")


with tab_health:
    st.markdown("**Apakah datanya bisa dipercaya?** Bagian ini memantau pipeline yang mengisi dashboard.")
    health_panel()
    st.markdown(
        "**Batasan data yang perlu diketahui**\n"
        "- Riwayat BMKG baru dikumpulkan sejak Desember 2026; sebelum itu hanya data USGS. Karena katalog "
        "InaTEWS BMKG juga mencatat gempa kecil, jumlah gempa per bulan naik sejak saat itu.\n"
        "- USGS jarang mencatat gempa kecil (di bawah sekitar magnitudo 4) di Indonesia.\n"
        "- Peta provinsi memakai 34 provinsi (batas 2017).\n"
        "- \"Dirasakan\" berarti ada laporan dari warga; tidak ada laporan bukan berarti tidak terasa.\n"
        "- Gempa di laut diberi provinsi daratan terdekat (sampai 370 km)."
    )

st.divider()
st.caption(
    "Data: USGS Earthquake Hazards Program (FDSN) dan BMKG (Data Terbuka BMKG dan katalog InaTEWS). "
    "Peta: geoBoundaries (© kontributor OpenStreetMap, ODbL), Natural Earth, latar peta © CARTO. "
    f"Data di dashboard ini lolos semua tes penghalang dbt (tes peringatan dilaporkan di tab Kesehatan data); "
    f"versi yang tampil dipublikasikan "
    f"{d.wib_time(snap['build']['published_at']) if snap['build'] else '–'}. "
    f"Halaman dibuka {d.wib_time(datetime.now(UTC))}."
)
