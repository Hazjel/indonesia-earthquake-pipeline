"""Draw docs/img/pipeline.png, the pipeline overview with standard ETL symbols.

    uv run --with matplotlib python docs/make_pipeline_diagram.py

When a stage is finished, flip its BUILT flag and update the numbers.
Canvas units: 180 x 82, 1 unit = 0.1 inch.
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Arc, Circle, Ellipse, FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle

BUILT = {"extract": True, "load": True, "raw": True, "transform": True, "serve": True, "airflow": True, "ci": True}

BLUE, ORANGE, GREEN, RED, GREY, DARK = "#2f6fab", "#d0812f", "#2e8b57", "#b03a2e", "#9a9a9a", "#333333"
FILL = {BLUE: "#dbe7f3", ORANGE: "#f9e1c6", GREEN: "#d8efe0", RED: "#f6dcd9", GREY: "#f0f0f0", DARK: "#e6e6e6"}

fig, ax = plt.subplots(figsize=(18, 8.2))
ax.set(xlim=(0, 180), ylim=(0, 82), aspect="equal")
ax.axis("off")


def col(color, built):
    """Planned parts are drawn in grey."""
    return color if built else GREY


def text(x, y, s, size=11, color=DARK, ha="center", va="center", **kw):
    ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va, linespacing=1.3, **kw)


def tag(x, y, built):
    c = GREEN if built else GREY
    ax.add_patch(FancyBboxPatch((x - 5, y - 1.3), 10, 2.6, boxstyle="round,pad=0,rounding_size=1.2",
                                fc="white", ec=c, lw=1))
    text(x, y, "✓ built" if built else "planned", size=9, color=c, weight="bold")


def arrow(x1, y1, x2, y2, color=DARK, lw=2.5, ls="-"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=22, color=color, lw=lw,
                                 ls=ls, shrinkA=0, shrinkB=0))


def server(cx, cy, color):
    """API symbol: a server rack with three slots."""
    w, h = 13, 12
    for i in range(3):
        y = cy - h / 2 + i * h / 3
        ax.add_patch(FancyBboxPatch((cx - w / 2, y + 0.4), w, h / 3 - 0.8, boxstyle="round,pad=0,rounding_size=0.8",
                                    fc=FILL[color], ec=color, lw=2))
        ax.add_patch(Circle((cx + w / 2 - 2, y + h / 6), 0.55, color=color))
        ax.plot([cx - w / 2 + 1.5, cx + 1], [y + h / 6] * 2, color=color, lw=2)


def files(cx, cy, color):
    """Landing zone symbol: a stack of JSON documents with a folded corner."""
    w, h, fold = 10, 13, 3
    for dx in (2.4, 1.2, 0):
        x0, y0 = cx - w / 2 + dx, cy - h / 2 + dx
        ax.add_patch(Polygon([(x0, y0), (x0 + w, y0), (x0 + w, y0 + h - fold), (x0 + w - fold, y0 + h), (x0, y0 + h)],
                             closed=True, fc=FILL[color] if dx == 0 else "white", ec=color, lw=2))
    x0, y0 = cx - w / 2, cy - h / 2
    ax.add_patch(Polygon([(x0 + w - fold, y0 + h), (x0 + w - fold, y0 + h - fold), (x0 + w, y0 + h - fold)],
                         closed=True, fc=color, ec=color, lw=1.5))
    for i in range(4):
        ax.plot([x0 + 1.5, x0 + w - 2], [y0 + 1.8 + i * 1.8] * 2, color=color, lw=1.4)
    text(cx - 0.8, y0 + h - 3, "{ }", size=12, color=color, weight="bold")


def cylinder(cx, cy, color, label):
    """Database symbol."""
    w, h, e = 14, 15, 4.5
    y0 = cy - h / 2
    ax.add_patch(Ellipse((cx, y0), w, e, fc=FILL[color], ec=color, lw=2))
    ax.add_patch(Rectangle((cx - w / 2, y0), w, h, fc=FILL[color], ec="none"))
    ax.plot([cx - w / 2] * 2, [y0, y0 + h], color=color, lw=2)
    ax.plot([cx + w / 2] * 2, [y0, y0 + h], color=color, lw=2)
    for k in (0.36, 0.68):  # the classic disk bands
        ax.add_patch(Arc((cx, y0 + h * k), w, e, theta1=180, theta2=360, color=color, lw=1.2))
    ax.add_patch(Ellipse((cx, y0 + h), w, e, fc="white", ec=color, lw=2))
    text(cx, cy - 1.5, label, size=12, color=color, weight="bold")


def monitor(cx, cy, color):
    """Dashboard symbol: a screen with a bar chart and a trend line."""
    w, h = 18, 12
    x0, y0 = cx - w / 2, cy - h / 2 + 2
    ax.add_patch(FancyBboxPatch((x0, y0), w, h, boxstyle="round,pad=0,rounding_size=0.8", fc="white", ec=color, lw=2.2))
    for i, bh in enumerate([3, 5.5, 4, 8, 6.5]):
        ax.add_patch(Rectangle((x0 + 2 + i * 2.9, y0 + 1.5), 2, bh, fc=FILL[color], ec=color, lw=1))
    ax.plot([x0 + 3 + i * 2.9 for i in range(5)], [y0 + 6, y0 + 8.5, y0 + 7, y0 + 10.6, y0 + 9.6],
            color=color, lw=1.6, marker="o", ms=3)
    ax.add_patch(Rectangle((cx - 1, y0 - 2.2), 2, 2.2, fc=color, ec=color))
    ax.add_patch(FancyBboxPatch((cx - 4.5, y0 - 3.2), 9, 1.2, boxstyle="round,pad=0,rounding_size=0.5",
                                fc=color, ec=color))


# ------------------------------------------------------------ orchestration band (top)
c = col(BLUE, BUILT["airflow"])
ax.add_patch(FancyBboxPatch((2, 69), 176, 10, boxstyle="round,pad=0,rounding_size=1.5", fc=FILL[c], ec=c, lw=2))
ax.add_patch(Circle((8, 74), 3, fc="white", ec=c, lw=2))  # clock = schedule
ax.plot([8, 8], [74, 76.2], color=c, lw=2)
ax.plot([8, 9.7], [74, 74], color=c, lw=2)
text(13, 75.6, "Apache Airflow  (orchestration)", size=14, color=c, weight="bold", ha="left")
text(13, 72.1, "runs every step on a schedule: BMKG every 10 min, USGS hourly + weekly full check · retries · logs",
     size=11, ha="left")
tag(170, 74, BUILT["airflow"])

# ------------------------------------------------------------ sources
Y_USGS, Y_BMKG = 51, 25
text(12, 64, "SOURCES", size=11, color="#555", weight="bold")
server(12, Y_USGS, BLUE)
text(12, Y_USGS - 9, "USGS API", size=12.5, weight="bold")
text(12, Y_USGS - 12, "history since 2016", size=10, color="#555")
server(12, Y_BMKG, ORANGE)
text(12, Y_BMKG - 9, "BMKG feeds + InaTEWS", size=12.5, weight="bold")
text(12, Y_BMKG - 12, "latest quakes only (~15, ~7 days)", size=10, color="#555")

# ------------------------------------------------------------ EXTRACT
c = col(BLUE, BUILT["extract"])
arrow(20, Y_USGS, 44, 41, c)
arrow(20, Y_BMKG, 44, 37, c)
tag(32, 64.5, BUILT["extract"])
text(32, 61, "EXTRACT", size=17, color=c, weight="bold")
text(32, 57.5, "Python", size=10.5, color="#555")

# ------------------------------------------------------------ landing zone
files(53, 40, BLUE)
text(53, 28.5, "Landing zone", size=12.5, weight="bold")
text(53, 25.5, "raw JSON + XML files", size=10, color="#555")

# ------------------------------------------------------------ LOAD
c = col(ORANGE, BUILT["load"])
arrow(62, 39, 84, 39, c)
tag(73, 64.5, BUILT["load"])
text(73, 61, "LOAD", size=17, color=c, weight="bold")
text(73, 57.5, "validate + upsert", size=10.5, color="#555")

# ------------------------------------------------------------ warehouse: raw -> staging -> marts
ax.add_patch(FancyBboxPatch((86, 13), 66, 41, boxstyle="round,pad=0,rounding_size=1.5", fc="none", ec=DARK, lw=1.5,
                            ls="--"))
text(119, 51, "Data warehouse: PostgreSQL + PostGIS", size=12.5, weight="bold")
c_raw, c_t = col(ORANGE, BUILT["raw"]), col(GREEN, BUILT["transform"])
cylinder(97, 33, c_raw, "raw")
cylinder(119, 33, c_t, "staging")
cylinder(141, 33, c_t, "marts")
arrow(104.5, 33, 111.5, 33, c_t, lw=2.2)
arrow(126.5, 33, 133.5, 33, c_t, lw=2.2)
text(97, 21.3, "data as received", size=10, color="#555")
text(119, 21, "clean + province\n+ match sources", size=10, color="#555")
text(141, 21, "star schema, published\nif blocking tests pass", size=9, color="#555")
text(97, 16, "23,906 USGS rows\n230 BMKG rows", size=9, color=ORANGE, weight="bold")
text(141, 16, "24,057 earthquakes\n74 dbt tests pass", size=9, color=c_t, weight="bold")
tag(130, 64.5, BUILT["transform"])
text(130, 61, "TRANSFORM", size=17, color=c_t, weight="bold")
text(130, 57.5, "dbt (SQL) + tests", size=10.5, color="#555")

# ------------------------------------------------------------ serve
c = col(RED, BUILT["serve"])
arrow(152, 36, 159, 36, c)
monitor(168.5, 38, c)
text(168.5, 28.5, "Dashboard", size=12.5, weight="bold")
text(168.5, 24.5, "Streamlit: map, trends,\ndata freshness status", size=10, color="#555")
tag(168.5, 64.5, BUILT["serve"])
text(168.5, 61, "SERVE", size=17, color=c, weight="bold")

# ------------------------------------------------------------ footer: CI + credits
text(2, 5, "CI: GitHub Actions runs lint + pytest + dbt build on every push", size=10.5, ha="left",
     color=DARK if BUILT["ci"] else GREY)
tag(68, 5, BUILT["ci"])
text(178, 6.2, "Data: USGS Earthquake Hazards Program · BMKG", size=10, ha="right", color="#555", style="italic")
text(178, 3.4, "Maps: geoBoundaries (© OpenStreetMap contributors, ODbL) · Natural Earth", size=9, ha="right",
     color="#555", style="italic")

out = Path(__file__).parent / "img" / "pipeline.png"
out.parent.mkdir(exist_ok=True)
fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
print(out)
