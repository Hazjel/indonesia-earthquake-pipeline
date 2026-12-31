# Indonesian Earthquake Data Pipeline

[![CI](https://github.com/Hazjel/indonesia-earthquake-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Hazjel/indonesia-earthquake-pipeline/actions/workflows/ci.yml)

An end-to-end ELT pipeline that collects earthquake data around Indonesia from two public sources, **USGS** and **BMKG** (Indonesia's meteorology and geophysics agency), merges them into one tested star schema and serves it on a dashboard. It runs with one command: `docker compose up`.

**Live dashboard:** https://gempa.tail03faae.ts.net (the full stack runs on an always-on server; the dashboard is published through Tailscale Funnel; the screenshots below show what it looks like).

**Stack:** Python (httpx, pydantic) · PostgreSQL 17 + PostGIS · dbt · Apache Airflow 3 · Streamlit + Plotly · Docker Compose · GitHub Actions

![Pipeline overview](docs/img/pipeline.png)

| | |
|---|---|
| Earthquakes in the warehouse | 24,506 (January 2016 to December 2026) |
| dbt | 13 models, 3 seeds, 83 data tests (77 blocking, 6 warnings) |
| pytest | 168 tests (parsers, idempotency, backfill limits, checkpoints, locking, publishing, database rights, dashboard logic and page) |
| Schedules | BMKG every 10 min (anything new is published at once), USGS hourly, revisions of all USGS quakes since 2016 weekly |

*Numbers from a build on 30 December 2026.*

## The problem

Indonesia has thousands of earthquakes a year, and the data about them is split across two catalogues that do not line up:

- **USGS** has a full history with an API, but misses many small quakes and names places in English ("98 km SW of …").
- **BMKG** is the official Indonesian source and also records small quakes, but its open data only shows the **latest ~15 quakes** per feed (M5+ and felt quakes), and the catalogue behind its InaTEWS map only the last ~200 quakes worldwide (5 to 7 days). There is no history to download.

Answering simple questions such as *"which provinces have the most strong, shallow quakes?"* or *"do the two agencies agree on the magnitude?"* therefore needs a pipeline: keep BMKG's snapshots before they disappear, load USGS history beyond its 20,000-event query limit, match the same quake across both sources, place each quake in a province, and test all of it before anyone sees a number.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        USGS[USGS FDSN API<br/>history since 2016]
        BMKG[BMKG open data + InaTEWS<br/>latest quakes only]
        MAPS[geoBoundaries + Natural Earth<br/>province and country polygons]
    end

    subgraph Airflow["Apache Airflow (schedules, retries, logs)"]
        direction LR
        EXT["quake CLI<br/>extract + validate (pydantic)"]
        DBT["quake transform<br/>dbt build"]
    end

    LZ[("Landing zone<br/>raw JSON and XML files")]

    subgraph PG["PostgreSQL + PostGIS"]
        RAW[("raw<br/>upserts")]
        STG[("staging / intermediate<br/>clean, match, locate")]
        MART[("marts<br/>star schema")]
        PUB[("published<br/>only after all blocking tests pass")]
    end

    DASH[Streamlit dashboard]

    USGS --> EXT
    BMKG --> EXT
    MAPS --> EXT
    EXT --> LZ --> RAW
    RAW --> DBT --> STG --> MART --> PUB --> DASH
```

1. **Extract.** `quake bmkg|usgs|backfill|boundaries` fetches the sources sparingly (USGS requests 1 s apart, BMKG's three feeds and its InaTEWS catalogue once per 10-minute snapshot, the maps once) and validates every record with pydantic: coordinates like `8.89 LS`, UTC timestamps, and only numbers that can be true (no NaN, no latitude of 100). The raw response is saved unchanged to a landing zone first (`data/raw/<source>/<date>/<time>_<name>_<hash>.json`, `.xml` for InaTEWS), so any load can be replayed with `quake reload`.
2. **Load.** Records are upserted into the `raw` schema. Loading the same file again adds no rows (it only refreshes load timestamps); an older copy never replaces a newer one, compared by USGS's own time of revision or by the time of the BMKG snapshot. During a live fetch, a response that fails validation is quarantined as `*.json.bad` (or `*.xml.bad`) and the run is marked failed; `quake reload` reports bad files and fails without moving them.
3. **Transform.** dbt builds `staging` → `intermediate` → `marts`. This is where BMKG snapshots are deduplicated, InaTEWS quakes are merged with the BMKG feeds, the same quake in USGS and BMKG is matched, and every quake gets a location (province on land, nearest province at sea, a neighbouring country, or open ocean) and its nearest Indonesian city ("43 km barat daya Ruteng") with PostGIS.
4. **Publish and serve.** Only when every model ran and every blocking test passed (warning tests are reported, not blocking), `quake transform` copies the marts into the `published` schema in one transaction. That happens every hour after USGS, and at the end of a BMKG run that brought something new. The new data leaves a note in `raw.ingest_state` that only a publish removes, so after a failed publish the next run tries again. The dashboard's numbers, maps and charts come only from `published`; its freshness status also reads the pipeline's heartbeats in `raw.ingest_state`. Of the project's data, its database account can read only those two, and it cannot change anything.
5. **Orchestrate.** Four Airflow DAGs call the same CLI. Airflow holds no data logic, so every step also runs by hand and the tests need no Airflow; CI checks apart from them that Airflow accepts the DAGs.

## How to run

Requirements: Docker with Compose; nothing else is needed on the host. The `postgis/postgis` image is published for x86-64 (amd64) only, so ARM machines need amd64 emulation: Docker Desktop (e.g. on Apple Silicon) provides it, slower but working; plain Docker Engine on ARM Linux needs QEMU binfmt handlers installed first.

```bash
git clone https://github.com/Hazjel/indonesia-earthquake-pipeline.git
cd indonesia-earthquake-pipeline
echo "AIRFLOW_UID=$(id -u)" >> .env            # Linux only: lets Airflow write to the checkout
docker compose up -d
```

| What | Where |
|---|---|
| Dashboard | http://localhost:8501 |
| Airflow web UI | http://localhost:8080 (user `airflow`, password `airflow`, local development only) |
| Warehouse | `postgresql://quake:quake@localhost:5433/quake` |

On the first start, the `quake_setup` DAG downloads the province and country maps, backfills USGS since 2016 (one request per calendar year, split automatically when a year exceeds 20,000 events) and runs the first `dbt build`. That takes roughly 10 to 20 minutes; until then the dashboard says that the first data is being prepared. After that the regular schedules take over. Every service binds to `127.0.0.1` only.

### Optional: a public link to the dashboard

The `tunnel` service opens a temporary public `https://….trycloudflare.com` link to the dashboard only, through a Cloudflare Quick Tunnel (no account, no open port on your machine). It does not start with `docker compose up`:

```bash
docker compose --profile public up -d tunnel
docker compose logs tunnel | grep trycloudflare.com   # the link
docker compose stop tunnel                            # close it
```

The link changes every time the tunnel starts and only works while your machine runs the stack. Quick Tunnels have no uptime guarantee and allow 200 concurrent requests; a permanent address needs a named Cloudflare Tunnel with your own domain.

For a fixed address, the `funnel` service runs its own [Tailscale](https://tailscale.com/) node and publishes the dashboard at `https://gempa.<tailnet>.ts.net` through Tailscale Funnel (dashboard only; Airflow and the database stay private). Create a one-time auth key in your tailnet's admin console (MagicDNS and HTTPS certificates must be on, and Funnel allowed in the tailnet policy), put it in `.env` as `TS_AUTHKEY=tskey-auth-...`, then run `docker compose --profile funnel up -d funnel`; `docker compose stop funnel` closes it. The live demo above runs this way on a server. The node talks to Funnel's relays only through Tailscale's DERP servers: on that server, direct UDP from the relays connected but the public page hung.

### Without Airflow (development)

```bash
uv sync                          # Python 3.12+, dependencies from uv.lock
docker compose up -d db          # only the warehouse
uv run quake boundaries          # province and country maps (once)
uv run quake backfill            # USGS history since 2016
uv run quake bmkg                # one BMKG snapshot
uv run quake transform           # dbt build, then publish
uv run streamlit run dashboard/app.py
uv run pytest                    # uses a separate quake_test database
uv run ruff check .
```

## Data model

```mermaid
erDiagram
    fct_earthquakes }o--o| dim_province : province_iso
    fct_earthquakes }o--|| dim_date : event_date_wib
    fct_earthquakes }o--|| dim_source : primary_source

    fct_earthquakes {
        text earthquake_id PK "USGS id, or BMKG id when only BMKG has it"
        timestamptz event_time_utc
        date event_date_wib
        float lat
        float lon
        float depth_km
        text depth_class "dangkal / menengah / dalam"
        float magnitude "BMKG when available, else USGS"
        text magnitude_type "e.g. mb, mww (USGS)"
        text location_type "land / sea / foreign / open_ocean"
        text province_iso FK
        bool in_usgs
        bool in_bmkg
        float usgs_magnitude
        float bmkg_magnitude
        bool has_felt_report
        text nearest_city "seat of a regency or city"
        float nearest_city_km
        text nearest_city_direction "e.g. barat daya: seen from the city"
    }
    dim_province {
        text province_iso PK
        text province_name "Indonesian name"
        text region "island group"
        numeric area_km2
        geometry geom
    }
    dim_date {
        date date_day PK "WIB"
        int year
        int month
        text month_name
        text year_month
        bool is_weekend
    }
    dim_source {
        text source_key PK
        text organization
        text dataset
        text attribution
    }
```

dbt lineage (models, seeds and sources; generated from `target/manifest.json`):

```mermaid
flowchart LR
    subgraph raw
        r_usgs[(raw.usgs_events)]
        r_bmkg[(raw.bmkg_events)]
        r_ina[(raw.inatews_events)]
        r_prov[(raw.provinces)]
        r_ctry[(raw.countries)]
    end
    subgraph staging
        stg_usgs__events
        stg_bmkg__events
        stg_inatews__events
        stg_geo__provinces
        stg_geo__countries
    end
    subgraph intermediate
        int_bmkg__events
        int_usgs_bmkg__matches
        int_earthquakes__unified
        int_earthquakes__located
    end
    subgraph marts
        fct_earthquakes
        dim_province
        dim_date
        dim_source
    end
    province_names[/"seed: province_names"/]
    cities[/"seed: cities"/]
    data_sources[/"seed: data_sources"/]

    r_usgs --> stg_usgs__events
    r_bmkg --> stg_bmkg__events
    r_ina --> stg_inatews__events
    r_prov --> stg_geo__provinces
    r_ctry --> stg_geo__countries
    stg_bmkg__events --> int_bmkg__events
    stg_inatews__events --> int_bmkg__events
    stg_usgs__events --> int_usgs_bmkg__matches
    int_bmkg__events --> int_usgs_bmkg__matches
    stg_usgs__events --> int_earthquakes__unified
    int_bmkg__events --> int_earthquakes__unified
    int_usgs_bmkg__matches --> int_earthquakes__unified
    int_earthquakes__unified --> int_earthquakes__located
    stg_geo__provinces --> int_earthquakes__located
    stg_geo__countries --> int_earthquakes__located
    r_prov --> int_earthquakes__located
    r_ctry --> int_earthquakes__located
    cities --> int_earthquakes__located
    int_earthquakes__unified --> fct_earthquakes
    int_earthquakes__located --> fct_earthquakes
    stg_geo__countries --> fct_earthquakes
    int_earthquakes__unified --> dim_date
    stg_geo__provinces --> dim_province
    province_names --> dim_province
    data_sources --> dim_source
```

(`int_earthquakes__located` also reads the raw map tables directly: it fingerprints them to know when every location must be recomputed.)

One row in `fct_earthquakes` is one earthquake after matching: a USGS event, a BMKG event, or both merged into one row. Matching is a rule (mutual nearest within 60 s and 200 km), so two records of one real quake can occasionally stay separate; a warning test lists BMKG quakes that stayed unmatched although a USGS candidate exists. The model files are in `transform/models/`; `uv run dbt docs generate` in `transform/` builds the full documentation with lineage. Example analyses live in `transform/analyses/` (shallow M5+ quakes per region per year, the busiest months, BMKG vs USGS magnitude differences).

## Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| **ELT with a landing zone** | Raw responses are kept as files, so a bug in parsing or modelling is fixed by replaying, not by re-downloading. BMKG data cannot be re-downloaded at all. | Disk space; the files are not cleaned up automatically. |
| **PostgreSQL + PostGIS** instead of DuckDB | Closer to a company warehouse; several readers and writers at once (Airflow, dbt, dashboard); mature spatial functions. | Needs a server (a container here). |
| **Airflow** instead of Dagster | Widely used, and its web UI shows every run, retry and log. The DAGs only call the CLI, so moving to Dagster or cron means rewriting one small file. | Heavier: about 1 GB of RAM for Airflow alone. |
| **Upserts with an age guard** | Re-running any step never duplicates rows; an older copy of an event never overwrites a newer one. | Slightly more complex SQL than plain inserts. |
| **Incremental USGS with checkpoints** | Hourly: changes since the last successful run (1-hour overlap, last 30 days); weekly: the whole history, with its own checkpoint. A checkpoint only moves after a fully successful run. | Revisions older than 30 days wait for the weekly run. |
| **Backfill in calendar-year windows, bisected above 20,000 events** | USGS refuses larger queries; a year with a big aftershock sequence is split automatically. | More requests in dense years (USGS requests are paused 1 s apart). |
| **BMKG as 10-minute snapshots** | The only way to build a BMKG history from a feed that shows ~15 quakes. | BMKG history starts with what the feeds showed in the first days (December 2026; the M5+ feed then also listed 15 older quakes, the oldest from 9 October); gaps while the pipeline is down. |
| **New BMKG data is published at once**, not with the next hourly run | People look for the quake they just felt. BMKG has something new in about 1 of 4 snapshots; that run then also builds, tests and publishes, in about 15 s. Replaying the landed files (406 quakes), 89% are on the page within 20 minutes of happening, against 16% with hourly publishing; the median falls from 39 to 11 minutes. | About 57 publications a day instead of 24. An open page redraws its charts with each one, so a map that a visitor zoomed goes back to the start (Streamlit cannot keep the zoom when a chart's data changes). |
| **BMKG's InaTEWS catalogue as a fourth BMKG feed** | The open feeds list only M5+ and felt quakes. The XML file behind the map on inatews.bmkg.go.id lists the ~200 newest quakes BMKG's analysts confirmed, from about M2 (about 170 a week around Indonesia), each with an id. | Not on BMKG's open-data list: undocumented, so it can change or disappear without notice. For small quakes its depth is often a fixed 10 km. Monthly counts jump from December 2026, when about 5 of 6 quakes are only in BMKG's data; the trend chart shows those in a second colour, because even above magnitude 4 USGS does not have them all. |
| **BMKG's newest numbers win** | A quake in both the feeds and the catalogue is matched (same rule as below) and gets the catalogue's time, position, depth and magnitude. In 12 days of snapshots BMKG revised those until about 10 hours after a quake, while no feed ever changed a number it had published. For the 14 such quakes USGS also has, the average magnitude difference to USGS fell from 0.30 to 0.19. A quake that BMKG takes out of the catalogue again is left out, even if a feed still lists it (one so far, an "M5.3" that USGS does not know either). | A magnitude can differ from the first one in the news (18 December 2026: first 6.8, later 6.3); the dashboard says so. |
| **Matching USGS ↔ BMKG** as mutual nearest within 60 s and 200 km | One quake should appear once, with both magnitudes. Mutual nearest avoids two BMKG quakes claiming one USGS quake. | Thresholds are judgement calls, here set from the data: 81 of the first 82 pairs were within 75 km, one was 173 km apart, and the next candidate was more than 800 km away. Warning tests flag doubtful cases. |
| **Exact nearest province** (geography distance, KNN only as an upper bound) | On land, the province or country it is in. At sea: open ocean if all land is more than 370 km away (Indonesia's EEZ width), a neighbouring country if that country is closer than any Indonesian province, otherwise the nearest province. | The location model is the slowest step, so it is incremental: a quake is located again when its coordinates change, or the fingerprint of the maps, the cities and the distance rule. A change of the model's own SQL needs `quake transform --full-refresh`. |
| **Nearest city next to the province** | "Laut, dekat Maluku" says little to someone who just felt a quake; "59 km selatan Masohi" does. BMKG names a place only for the quakes in its open feeds, and USGS in English. | 501 seats of regencies and cities from GeoNames; a few are missing. GeoNames has some in the wrong place: checked against the regency borders, its own districts and villages, and Wikidata, 14 were 8 to 40 km off and now use its record of the right place. For the 25 quakes whose BMKG text names the same city, the distances differ by at most 10 km, and the direction is the same or the one next to it. |
| **Magnitudes are not converted to "SR" (Richter)** | Indonesian media say "SR", but modern catalogues use other scales (mb, Mw) and there is no honest conversion. The dashboard shows "Magnitudo 5,4 (BMKG)" or "(USGS, mb)". | Readers have to learn one sentence: "the news calls this SR". |
| **One PostgreSQL advisory lock** for every pipeline step | Ingestion and dbt never overlap, whether started by Airflow or by hand. Airflow pools were tried first, but they do not cover manual runs. | The lock is cooperative: a raw SQL session can still bypass it. |
| **Write-audit-publish** (`published` schema) | Data that fails a blocking test never reaches the dashboard; readers see the old set or the new set, never a mix. The dashboard reads facts, maps and build info in one transaction, in the publisher's lock order. | One copy of the marts (small here). |
| **The public page can only read** | Of the project's data, its database account may read only `published` and the heartbeats; its container gets neither `.env` nor a route to Airflow. A mistake or a break-in there cannot change the data. | One more password to set on a shared server (`DASHBOARD_PASSWORD`). |
| **Streamlit** instead of Metabase or Power BI | Everything is code: reviewed, tested (the numbers and wording are kept apart from the page; pytest covers both) and started by `docker compose up`. | Business users cannot build their own charts; `published` can be connected to a BI tool later. |

The dashboard design process (personas, problem statement, ideas, prototype tests) is in [docs/design-thinking-dashboard.md](docs/design-thinking-dashboard.md).

## Data quality and observability

- **dbt tests on every build:** uniqueness, not-null, relationships, accepted values, plus project rules: after merging there is exactly one row for every quake in the project area that the rules keep (USGS's newest id, nothing BMKG withdrew), every fact row comes from a source, matches respect the time and distance limits, all 34 provinces exist, every quake has a location computed with the current maps and rules.
- **Known source quirks are handled, so they do not stop the next publish:** USGS sometimes gives a quake a new id (staging keeps only the row updated last; a blocking test checks from the raw rows that no quake is lost or doubled) and once listed a quake twice (`transform/macros/usgs_ids.sql`), and BMKG's feeds also list quakes far outside Indonesia (left out by one rule, `transform/macros/in_area.sql`, that the models and the tests share). New ids and quakes outside the area are in the CI sample data.
- **Warning tests** flag cases that need a human (BMKG feeds that disagree, BMKG quakes close together, a feed quake the catalogue does not have, unmatched BMKG quakes with a USGS candidate, a USGS event split in two, two USGS quakes within 4 seconds and 50 km, a catalogue quake that BMKG does not call confirmed). They are reported, not blocking.
- **Failures are visible:** every command exits non-zero on failure and Airflow retries, times out and marks the run red. Exit code 99 means "not ready yet" and shows as skipped. An empty list from BMKG counts as a failure too.
- **Freshness on the dashboard:** BMKG (worst of its three feeds and the InaTEWS catalogue), USGS and the last publication each show green, yellow or red based on their schedules, re-checked every minute. The card on the first screen also says when something that came in is not on the page yet; new BMKG data that has waited 30 minutes to be published turns it yellow, after 2 hours red.
- **Alerts from outside the server:** the dashboard also answers at [`/status`](https://gempa.tail03faae.ts.net/status): 200, or 503 when BMKG has stopped for 2 hours, new BMKG data has waited 2 hours to be published, USGS or publishing has stopped for 6 hours, or the backup for 14 days. [UptimeRobot](https://uptimerobot.com) asks it every 5 minutes and e-mails the owner when it answers with an error or not at all (set up on its website, not in this repository). It checks the result, not single tasks, so it catches a failed test, a stuck scheduler and a dead server alike. `.github/workflows/monitor.yml` is a second check, which also asks each of the page's public IPv4 addresses for a sign of life.

## Backup and restore

BMKG keeps no history, so the landed files in `data/raw` are the one thing that cannot be downloaded again. `scripts/backup.sh` copies them from the server to another computer (daily, started there, so the server has no access to the backup). It checks every file against the hash in its name and never deletes anything from the backup.

To restore, put the files back before the first start, then load them and rebuild the tables. The setup DAG, which starts by itself, fetches what USGS has added since:

```bash
ssh <user@server> 'mkdir -p "<project folder>/data"'
scp -r "<backup folder>/raw" "<user@server>:<project folder>/data/"
# then on the server, in the project folder:
docker compose up -d
docker compose exec airflow-scheduler sh -c 'cd /opt/project && /opt/quake-venv/bin/python -m quake reload && /opt/quake-venv/bin/python -m quake transform'
```

These two `quake` commands were tested on 29 December 2026 with a real backup and an empty database, in about 5 minutes: each of the 24,953 raw rows was identical to production, and so were the 24,474 earthquakes published until then.

## CI

`.github/workflows/ci.yml` runs on every push: `ruff check`, `pytest` against a PostGIS service (the dashboard page is run too, with Streamlit's AppTest), loading the sample data twice and checking the exact row counts per source and BMKG feed (InaTEWS included) both times (so a second load adds nothing and a load that loaded nothing fails), and a full `dbt build` on sample data followed by a check of the published earthquakes (`tests/fixtures/`, including simplified real maps). A second job builds the two Docker images and lets Airflow itself load the DAGs, then checks that every command in them exists. CI never calls USGS or BMKG.

## Limitations

- BMKG history only exists from December 2026, plus 15 older quakes its M5+ feed listed in the first days (the oldest from 9 October); before that the data is USGS only.
- USGS rarely records quakes below about magnitude 4 in Indonesia, so counts of small quakes are not comparable over sources. Small quakes from BMKG's InaTEWS catalogue exist only from December 2026, so monthly counts rise from then on (the second colour in the trend chart).
- The InaTEWS catalogue lists only ~200 quakes. In a strong aftershock sequence that can be a few hours' worth, so an outage of the pipeline can then lose small quakes.
- The InaTEWS catalogue is undocumented: if BMKG changes or removes the file, that feed fails (the BMKG freshness status turns yellow, later red) while the other sources keep working.
- A quake that USGS deletes, or moves out of the project area, stays here: the hourly and weekly requests only return what changed and is still in the area.
- Province borders are the 34 provinces of 2017. The four newer Papua provinces (2022) are counted under Papua or Papua Barat.
- Quakes at sea are attributed to the nearest land (an Indonesian province or a neighbouring country) within 370 km; that is an attribution rule, not an administrative fact.
- Airflow runs with LocalExecutor on one machine, and credentials in `docker-compose.yml` are local development defaults, not suitable for a shared server.
- One dead public address of the page can go unnoticed: UptimeRobot asks through one address at a time, and the check that asks every address depends on GitHub's schedule, which hardly runs (one of its first 13 planned runs took place). GitHub also stops scheduled workflows in a public repository after 60 days without activity.
- The backup goes to one laptop that is not always on.

## Project structure

```
src/quake/          extract, validate and load (CLI: python -m quake), dashboard data logic
transform/          dbt project: staging, intermediate, marts, tests, seeds, analyses
dags/               Airflow DAGs (call the CLI)
dashboard/          Streamlit app and its Dockerfile
airflow/            Airflow image (separate virtualenv for the pipeline and dbt)
scripts/            backup of the landed files
tests/              pytest, sample data and CI fixtures
docs/               dashboard design notes, diagrams
```

## Screenshots

Dashboard, top layer: count, M5+ quakes, largest magnitude, data freshness, latest quakes and map.

![Dashboard](docs/img/dashboard.png)

Airflow: the four DAGs.

![Airflow DAGs](docs/img/airflow-dags.png)

## Data sources and attribution

- **USGS Earthquake Hazards Program**, FDSN Event Web Service (public domain): https://earthquake.usgs.gov/fdsnws/event/1/
- **BMKG** (Badan Meteorologi, Klimatologi, dan Geofisika), Data Terbuka BMKG: https://data.bmkg.go.id/, and the InaTEWS catalogue behind https://inatews.bmkg.go.id/. Source: BMKG.
- **geoBoundaries**, Indonesia ADM1 (© OpenStreetMap contributors, ODbL): https://www.geoboundaries.org/
- **Natural Earth**, Admin 0 countries 1:50m (public domain): https://www.naturalearthdata.com/
- **GeoNames**, places in Indonesia (CC BY 4.0; a selection, some spellings adapted): https://www.geonames.org/
- Basemap © CARTO, © OpenStreetMap contributors.
