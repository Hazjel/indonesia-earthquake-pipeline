"""Draw docs/img/pipeline.png, the step-by-step pipeline diagram.

    uv run --with matplotlib python docs/make_pipeline_diagram.py

Update the STATUS tags and the numbers when a stage is finished.
Canvas units: 180 x 110, 1 unit = 0.1 inch.
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Polygon

BLUE, GREEN, PURPLE, RED, ORANGE, GREY = "#2f6fab", "#2e7d4f", "#6b3d8f", "#b03a2e", "#c77d2e", "#555555"
LIGHT = {"blue": "#dde8f3", "orange": "#f8dcc0", "green": "#dcefe2", "purple": "#ece2f3", "red": "#fbe3e1",
         "yellow": "#fdf6dc", "grey": "#eeeeee", "white": "white"}
MONO = "DejaVu Sans Mono"

fig, ax = plt.subplots(figsize=(18, 11))
ax.set(xlim=(0, 180), ylim=(0, 110), aspect="equal")
ax.axis("off")


def box(x, y, w, h, text="", fc="white", ec=GREY, size=10, lw=1.2, color="black", ls="-", weight="normal",
        family=None, r=0.8):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                fc=fc, ec=ec, lw=lw, ls=ls))
    if text:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size, color=color,
                weight=weight, family=family, linespacing=1.35)


def text(x, y, s, size=10, ha="center", va="center", **kw):
    ax.text(x, y, s, fontsize=size, ha=ha, va=va, linespacing=1.35, **kw)


def arrow(points, color="black", lw=1.6):
    """Polyline with an arrow head at the last point."""
    for a, b in zip(points[:-2], points[1:-1]):
        ax.plot([a[0], b[0]], [a[1], b[1]], color=color, lw=lw, solid_capstyle="butt")
    ax.add_patch(FancyArrowPatch(points[-2], points[-1], arrowstyle="-|>", mutation_scale=16,
                                 color=color, lw=lw, shrinkA=0, shrinkB=0))


def panel(x, y, w, h, num, title, color, status, built):
    box(x, y, w, h, ec=color, lw=2.2, r=1.2)
    top = y + h
    ax.add_patch(Circle((x + 3.2, top - 3.4), 1.6, color=color))
    text(x + 3.2, top - 3.4, str(num), size=12, color="white", weight="bold")
    text(x + 5.8, top - 3.4, title, size=14, ha="left", color=color, weight="bold")
    tag_w = 1.05 * len(status) + 1.5
    box(x + w - tag_w - 1.2, top - 4.6, tag_w, 2.4, status, size=8.5,
        fc=LIGHT["green"] if built else LIGHT["grey"], ec=GREEN if built else GREY, lw=0.8,
        color=GREEN if built else GREY, weight="bold", r=0.6)


# ---------------------------------------------------------------- row 1: extract and load (M1)
Y1, H1, W1 = 60, 48, 42
X = [1, 46, 91, 136]

# 1 Data sources
x = X[0]
panel(x, Y1, W1, H1, 1, "Data sources", BLUE, "input", True)
box(x + 2, Y1 + 26, W1 - 4, 15,
    "USGS FDSN event API\nhistory since 2016, M ≥ 2.5\nIndonesia box: 23,905 events\nevents get revised later",
    fc=LIGHT["blue"], ec=BLUE)
box(x + 2, Y1 + 8, W1 - 4, 15,
    "BMKG open data (3 JSON feeds)\nonly the latest ~15 quakes\nno history, text fields:\n\"8.89 LS\", \"10 km\", \"5.4\"",
    fc=LIGHT["orange"], ec=ORANGE)
text(x + W1 / 2, Y1 + 4, "free · no API key · public data", size=9.5, color=GREY, style="italic")

# 2 Extract
x = X[1]
panel(x, Y1, W1, H1, 2, "Extract", BLUE, "M1 · built", True)
text(x + 2.5, Y1 + 38, "BMKG snapshot", size=10.5, ha="left", weight="bold")
text(x + 2.5, Y1 + 35.4, "3 feeds per run, every 10–15 min", size=9.5, ha="left")
text(x + 2.5, Y1 + 31, "USGS backfill (once)", size=10.5, ha="left", weight="bold")
text(x + 2.5, Y1 + 28.4, "one window per calendar year:", size=9.5, ha="left")
years = list(range(2016, 2027))
seg = (W1 - 5) / len(years)
for i in range(len(years)):
    box(x + 2.5 + i * seg, Y1 + 22.5, seg, 3.6, fc=LIGHT["blue"], ec=BLUE, lw=0.8, r=0.2)
text(x + 2.5, Y1 + 21.6, "2016", size=8, ha="left", va="top", color=GREY)
text(x + W1 / 2, Y1 + 21.6, "11 windows, 1,826–3,069 events each", size=8, va="top", color=GREY)
text(x + W1 - 2.5, Y1 + 21.6, "2026", size=8, ha="right", va="top", color=GREY)
text(x + W1 / 2, Y1 + 16.4, "one query for 2016–now is rejected (> 20,000);\na window over the limit is split in half",
     size=8.8, color=RED)
text(x + 2.5, Y1 + 11.5, "USGS incremental (hourly)", size=10.5, ha="left", weight="bold")
text(x + 2.5, Y1 + 8.9, "updatedafter = max(updated)  ← watermark", size=9.5, ha="left")
text(x + W1 / 2, Y1 + 4, "httpx · 1 s pause between USGS requests", size=9.5, color=GREY, style="italic")

# 3 Landing zone
x = X[2]
panel(x, Y1, W1, H1, 3, "Landing zone", BLUE, "M1 · built", True)
box(x + 2, Y1 + 31, W1 - 4, 9, "data/raw/<source>/<date>/\n<name>_<sha256[:12]>.json",
    fc=LIGHT["blue"], ec=BLUE, family=MONO, size=9.5)
text(x + W1 / 2, Y1 + 23.5,
     "response saved byte-for-byte\nsame content → same file name,\nwritten once",
     size=10)
text(x + W1 / 2, Y1 + 15, "quake reload rebuilds the raw\ntables from these files (replay)", size=10)
box(x + 4, Y1 + 3, W1 - 8, 6, "files are never edited after landing", fc=LIGHT["red"], ec=RED, color=RED,
    size=9.5)

# 4 Raw layer
x = X[3]
panel(x, Y1, W1, H1, 4, "Raw layer", BLUE, "M1 · built", True)
text(x + W1 / 2, Y1 + 37.5, "PostgreSQL, schema raw\npydantic validation on load:\nUTC timestamps only, \"8.89 LS\" → −8.89",
     size=9.5)
box(x + 2, Y1 + 22.3, (W1 - 6) / 2, 10, "raw.usgs_events\nkey: event_id\n23,905 rows", fc=LIGHT["blue"],
    ec=BLUE, size=9)
box(x + 4 + (W1 - 6) / 2, Y1 + 22.3, (W1 - 6) / 2, 10, "raw.bmkg_events\nkey: feed + time\n31 rows",
    fc=LIGHT["orange"], ec=ORANGE, size=9)
text(x + W1 / 2, Y1 + 20.2, "row counts on 16 Dec 2026", size=8.5, color=GREY, style="italic")
box(x + 2, Y1 + 4, W1 - 4, 14,
    "UPSERT (insert or update)\na USGS revision replaces the row\nonly if its \"updated\" is newer\nre-run → +0 rows (idempotent)",
    fc="white", ec="black", size=9.5)

for i in range(3):
    arrow([(X[i] + W1, Y1 + H1 / 2), (X[i + 1], Y1 + H1 / 2)])

# ---------------------------------------------------------------- row 2: transform and serve
Y2, H2 = 18, 35
# dbt group
box(1, 16, 124, 41.5, ec=GREEN, ls="--", lw=1.5, r=1.2)
text(63, 55.4, "Transform inside the warehouse with dbt", size=11.5, color=GREEN, weight="bold")
arrow([(X[3] + W1 / 2, Y1), (X[3] + W1 / 2, 58.8), (30, 58.8), (30, Y2 + H2)])

# 5 Staging and intermediate
x, w = 3, 58
panel(x, Y2, w, H2, 5, "Clean, enrich, match", GREEN, "M2 · planned", False)
steps = [
    ("staging: one clean view per source\n(rename, types, BMKG feeds de-duplicated)", "white", GREY),
    ("province for each quake:\nPostGIS spatial join with province polygons", LIGHT["green"], GREEN),
    ("match USGS ↔ BMKG records of the same quake\n(close in time and distance)", LIGHT["yellow"], ORANGE),
]
for i, (s, fc, ec) in enumerate(steps):
    yy = Y2 + 21.5 - i * 10
    box(x + 3, yy, w - 6, 7.5, s, fc=fc, ec=ec, size=9.5)
    if i:
        arrow([(x + w / 2, yy + 10), (x + w / 2, yy + 7.5)], lw=1.2)

# 6 Marts + tests
x, w = 64, 59
panel(x, Y2, w, H2, 6, "Marts + tests", PURPLE, "M2 · planned", False)
cx, cy = x + 15, Y2 + 17
box(cx - 8.5, cy - 2.5, 17, 5, "fct_earthquakes", fc=LIGHT["purple"], ec=PURPLE, size=9, weight="bold")
for dx, dy, name in [(-8.5, 9, "dim_province"), (8.5, 9, "dim_date"), (0, -10.5, "dim_source")]:
    box(cx + dx - 5.5, cy + dy - 2, 11, 4, name, fc="white", ec=PURPLE, size=8.5)
    ax.plot([cx, cx + dx], [cy + (2.5 if dy > 0 else -2.5), cy + dy + (-2 if dy > 0 else 2)], color=PURPLE, lw=1)
text(cx, Y2 + 2.2, "star schema", size=9, color=GREY, style="italic")
dx0, dy0 = x + 43, Y2 + 17.5
ax.add_patch(Polygon([(dx0 - 12, dy0), (dx0, dy0 + 6.5), (dx0 + 12, dy0), (dx0, dy0 - 6.5)],
                     closed=True, fc="white", ec=PURPLE, lw=1.6))
text(dx0, dy0, "dbt tests\npass?", size=10, weight="bold")
text(dx0, dy0 + 9, "unique · not_null ·\nrelationships · accepted_values", size=8.5, color=GREY)
box(x + 32, Y2 + 2.5, 11, 6, "no: run fails,\nalert", fc=LIGHT["red"], ec=RED, size=8.5, color=RED)
box(x + 45, Y2 + 2.5, 12, 6, "yes: publish\nmarts", fc=LIGHT["green"], ec=GREEN, size=8.5, color=GREEN)
arrow([(dx0 - 6, dy0 - 3.25), (x + 37.5, Y2 + 8.5)], lw=1.2)
arrow([(dx0 + 6, dy0 - 3.25), (x + 51, Y2 + 8.5)], lw=1.2)
arrow([(cx + 8.5, cy), (dx0 - 12, dy0)], lw=1.2)

arrow([(61, Y2 + H2 / 2), (64, Y2 + H2 / 2)])

# 7 Serve
x, w = 130, 49
panel(x, 16, w, 41.5, 7, "Serve", RED, "M4 · planned", False)
box(x + 4, 39, w - 8, 9, "Streamlit dashboard\n(Postgres marts → charts)", fc=LIGHT["yellow"], ec=ORANGE,
    size=10.5, weight="bold")
text(x + w / 2, 29.5,
     "map + monthly trend per province\nfelt vs not felt\nUSGS vs BMKG differences\ndata freshness panel",
     size=10)
box(x + 4, 18, w - 8, 5.5, "credits: USGS and BMKG as data sources", fc="white", ec="black", size=9)
arrow([(123, Y2 + H2 / 2), (130, Y2 + H2 / 2)])

# ---------------------------------------------------------------- strip: orchestration + CI
box(1, 1, 124, 12.5, ec=BLUE, lw=2.2, r=1.2)
ax.add_patch(Circle((4.2, 7.25), 1.6, color=BLUE))
text(4.2, 7.25, "8", size=12, color="white", weight="bold")
text(6.8, 9.6, "Orchestration: Apache Airflow", size=13, ha="left", color=BLUE, weight="bold")
text(6.8, 4.6, "runs steps 2–7 on a schedule: BMKG every 10–15 min · USGS hourly · backfill on demand\n"
     "retries, run history and logs in the Airflow web UI; a failed run is visible", size=9.5, ha="left")
box(108.5, 9.2, 15, 2.4, "M3 · planned", size=8.5, fc=LIGHT["grey"], ec=GREY, color=GREY, weight="bold",
    lw=0.8, r=0.6)
box(130, 1, 49, 12.5, ec=GREY, lw=2.2, r=1.2)
ax.add_patch(Circle((133.2, 7.25), 1.6, color=GREY))
text(133.2, 7.25, "9", size=12, color="white", weight="bold")
text(135.8, 9.6, "CI: GitHub Actions", size=13, ha="left", color=GREY, weight="bold")
text(135.8, 4.6, "every commit: lint · pytest · dbt build", size=9.5, ha="left")
box(163, 9.2, 15, 2.4, "M5 · planned", size=8.5, fc=LIGHT["grey"], ec=GREY, color=GREY, weight="bold",
    lw=0.8, r=0.6)

out = Path(__file__).parent / "img" / "pipeline.png"
out.parent.mkdir(exist_ok=True)
fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
print(out)
