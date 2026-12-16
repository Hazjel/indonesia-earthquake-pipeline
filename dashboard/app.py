"""Dashboard: `uv run streamlit run dashboard/app.py` (or the `dashboard` service in docker compose).

Layout follows docs/design-thinking-dashboard.md: the top layer answers four questions without scrolling
(where do quakes happen most, the latest quakes, the trend, can the data be trusted); detail tabs follow.
"""

import os
from datetime import UTC, datetime

import plotly.express as px
import psycopg
import streamlit as st

from quake import dashboard as d

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")
# Colours from a validated palette (colour-blind safe, see the guide): one blue, light -> dark = shallow -> deep.
DEPTH_COLOURS = {"dangkal": "#84b9f3", "menengah": "#257de0", "dalam": "#0f4a96"}
BAR_COLOUR = "#257de0"
INK, INK_2, GRID = "#191919", "#666666", "#e7e7e7"

st.set_page_config(page_title="Gempa Indonesia", page_icon="🌏", layout="wide")
# Less empty space above the title, so the map fits on the first screen (design test: no scrolling).
st.markdown("<style>.block-container {padding-top: 1.2rem; padding-bottom: 1rem;}</style>", unsafe_allow_html=True)


@st.cache_data(ttl=300, show_spinner="Memuat data gempa…")
def facts():
    with psycopg.connect(DATABASE_URL) as conn:
        return d.load_facts(conn)


@st.cache_data(ttl=60)
def health():
    with psycopg.connect(DATABASE_URL) as conn:
        return d.load_health(conn)


df_all, status = facts(), health()

# ------------------------------------------------------------------ sidebar: filters
with st.sidebar:
    st.header("Filter")
    first, last = df_all["event_date_wib"].min(), df_all["event_date_wib"].max()
    period = st.date_input("Rentang tanggal (WIB)", value=(first, last), min_value=first, max_value=last,
                           format="DD/MM/YYYY")
    start, end = period if len(period) == 2 else (period[0], period[0])
    min_mag = st.select_slider("Magnitudo minimum", options=[0.0, 3.0, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0],
                               value=0.0, format_func=lambda m: "semua" if m == 0 else d.fmt_mag(m))
    regions = st.multiselect(
        "Wilayah", ["Sumatera", "Jawa", "Bali dan Nusa Tenggara", "Kalimantan", "Sulawesi", "Maluku", "Papua",
                    d.OUTSIDE_PROVINCES],
        placeholder="Semua wilayah",
    )
    source = st.radio("Tercatat oleh", ["Semua", "BMKG", "USGS"], horizontal=True)

df = d.filter_quakes(df_all, start, end, min_mag, regions, source)
k = d.kpis(df)
monthly = d.monthly_counts(df)
state = d.overall_freshness(status)
icon, word = d.STATUS[state]

# ------------------------------------------------------------------ top layer
st.header("Gempa di sekitar Indonesia")
st.caption("Sejak 2016 · sumber USGS dan BMKG · diperbarui otomatis setiap jam · waktu dalam WIB")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Jumlah gempa", d.fmt_int(k["total"]), border=True, chart_data=monthly["count"].tolist(),
          chart_type="bar", help="Grafik kecil: jumlah gempa per bulan. Grafik lengkapnya ada di bawah.")
c2.metric("Gempa magnitudo 5 ke atas", d.fmt_int(k["m5_plus"]), border=True,
          help="Magnitudo 5 ke atas biasanya dirasakan luas dan bisa merusak bangunan di dekat pusat gempa.")
if k["biggest"] is not None:
    b = k["biggest"]
    c3.metric("Magnitudo terbesar", d.fmt_mag(b["magnitude"]), border=True,
              help="Di berita, angka magnitudo ini biasa disebut 'SR'.")
    prefix = f"{k['biggest_ties']} gempa dengan magnitudo ini; terbaru: " if k["biggest_ties"] > 1 else ""
    c3.caption(f"{prefix}{d.location_label(b)}, {d.wib_time(b['event_time_utc'])}")
c4.metric("Data terakhir masuk", f"{icon} {word}", border=True,
          help="Hijau: data BMKG dan USGS masuk sesuai jadwal. Kuning: terlambat. Merah: berhenti.")
c4.caption(f"BMKG {d.ago(status['bmkg'])} · USGS {d.ago(status['usgs'])}")

# Latest quakes first: on a phone the columns stack, and someone who just felt a quake wants that list
# before the map (persona Rina in docs/design-thinking-dashboard.md).
recent_col, map_col = st.columns([1, 2])

with map_col:
    st.subheader("Di mana gempa terjadi?")
    if df.empty:
        st.info("Tidak ada gempa yang cocok dengan filter.")
    else:
        points = df.assign(
            ukuran=(df["magnitude"] - 2).clip(lower=0.5) ** 2,
            lokasi=df.apply(d.location_label, axis=1),
            waktu=df["event_time_utc"].map(d.wib_time),
            magnitudo=df["magnitude"].map(d.fmt_mag),
            kedalaman=df["depth_km"].round().astype(int).astype(str) + " km",
        )
        fig = px.scatter_map(
            points, lat="lat", lon="lon", color="depth_class", size="ukuran",
            category_orders={"depth_class": d.DEPTH_ORDER}, color_discrete_map=DEPTH_COLOURS,
            custom_data=["waktu", "magnitudo", "lokasi", "kedalaman"], size_max=11,
            map_style="carto-positron", center={"lat": -2.5, "lon": 118}, zoom=3.0, opacity=0.6, height=430,
        )
        fig.update_traces(hovertemplate="<b>Magnitudo %{customdata[1]}</b><br>%{customdata[2]}<br>"
                                        "%{customdata[0]}<br>Kedalaman %{customdata[3]}<extra></extra>")
        fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), legend=dict(
            title_text="Kedalaman", orientation="h", y=1.0, x=0, yanchor="bottom",
            bgcolor="rgba(255,255,255,0.85)", font=dict(color=INK_2)))
        for trace in fig.data:  # 'dangkal (< 70 km)' etc. in the legend
            trace.name = {"dangkal": "dangkal (< 70 km)", "menengah": "menengah (70–300 km)",
                          "dalam": "dalam (≥ 300 km)"}[trace.name]
        st.plotly_chart(fig, width="stretch", config={"displaylogo": False})
        st.caption("Titik besar = magnitudo besar. Gempa dangkal biasanya paling terasa di permukaan.")

with recent_col:
    st.subheader("Gempa terbaru")
    for _, q in d.latest(df).iterrows():
        felt = " · dirasakan" if q["has_felt_report"] else ""
        st.markdown(f"**{d.magnitude_label(q)}**  \n{d.location_label(q)}  \n"
                    f"<span style='color:{INK_2}'>{d.wib_time(q['event_time_utc'])}{felt}</span>",
                    unsafe_allow_html=True)
    st.caption("Di berita, angka magnitudo biasa disebut 'SR'.")

st.subheader("Bagaimana trennya?")
if not monthly.empty:
    bars = px.bar(monthly, x="month", y="count", custom_data=["label"], height=260)
    bars.update_traces(marker_color=BAR_COLOUR, hovertemplate="%{customdata[0]}: %{y} gempa<extra></extra>")
    bars.update_layout(margin=dict(l=0, r=0, t=10, b=0), bargap=0.15, plot_bgcolor="white",
                       xaxis=dict(title=None, showgrid=False, color=INK_2),
                       yaxis=dict(title="Gempa per bulan", gridcolor=GRID, color=INK_2, rangemode="tozero"))
    st.plotly_chart(bars, width="stretch", config={"displaylogo": False})

st.divider()
st.caption(
    "Data: USGS Earthquake Hazards Program (FDSN) dan BMKG (Data Terbuka BMKG). "
    "Peta: geoBoundaries (© kontributor OpenStreetMap, ODbL), Natural Earth, latar peta © CARTO. "
    f"Data di dashboard ini lolos semua tes kualitas; terakhir dipublikasikan {d.ago(status['published'])}. "
    f"Diperbarui {datetime.now(UTC):%H.%M} UTC."
)
