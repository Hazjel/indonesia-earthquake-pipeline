# Indonesian Earthquake Data Pipeline

An end-to-end ELT pipeline that collects earthquake data around Indonesia from two public sources, **USGS** and **BMKG** (Indonesia's meteorology and geophysics agency), merges them into one tested star schema and serves it on a dashboard. It runs with one command: `docker compose up`.

**Stack:** Python (httpx, pydantic) · PostgreSQL 17 + PostGIS · dbt · Apache Airflow 3 · Streamlit + Plotly · Docker Compose · GitHub Actions

![Pipeline overview](docs/img/pipeline.png)

| | |
|---|---|
| Earthquakes in the warehouse | 23,916 (January 2016 to December 2026) |
| dbt | 12 models, 2 seeds, 68 data tests (65 blocking, 3 warnings) |
| pytest | 100 tests (parsers, idempotency, backfill limits, checkpoints, locking, dashboard logic) |
| Schedules | BMKG every 10 min, USGS hourly, full USGS revision check weekly |

*Numbers from a build on 17 December 2026.*

## The problem

Indonesia has thousands of earthquakes a year, and the data about them is split across two catalogues that do not line up:

- **USGS** has a full history with an API, but misses many small quakes and names places in English ("98 km SW of …").
- **BMKG** is the official Indonesian source and records the quakes people felt, but its open data only shows the **latest ~15 quakes**. There is no history to download.

Answering simple questions such as *"which provinces have the most damaging quakes?"* or *"do the two agencies agree on the magnitude?"* therefore needs a pipeline: keep BMKG's snapshots before they disappear, load USGS history beyond its 20,000-event query limit, match the same quake across both sources, place each quake in a province, and test all of it before anyone sees a number.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        USGS[USGS FDSN API<br/>history since 2016]
        BMKG[BMKG open data<br/>latest ~15 quakes]
        MAPS[geoBoundaries + Natural Earth<br/>province and country polygons]
    end

    subgraph Airflow["Apache Airflow (schedules, retries, logs)"]
        direction LR
        EXT["quake CLI<br/>extract + validate (pydantic)"]
        DBT["quake transform<br/>dbt build"]
    end

    LZ[("Landing zone<br/>raw JSON files")]

    subgraph PG["PostgreSQL + PostGIS"]
        RAW[("raw<br/>upserts")]
        STG[("staging / intermediate<br/>clean, match, locate")]
        MART[("marts<br/>star schema")]
        PUB[("published<br/>only after every test passes")]
    end

    DASH[Streamlit dashboard]

    USGS --> EXT
    BMKG --> EXT
    MAPS --> EXT
    EXT --> LZ --> RAW
    RAW --> DBT --> STG --> MART --> PUB --> DASH
```

1. **Extract.** `quake bmkg|usgs|backfill|boundaries` fetches the sources (rate-limited) and validates every record with pydantic: coordinates like `8.89 LS`, UTC timestamps, no NaN. The raw response is saved unchanged to a landing zone first (`data/raw/<source>/<date>/<time>_<name>_<hash>.json`), so any load can be replayed with `quake reload`.
2. **Load.** Records are upserted into the `raw` schema. Loading the same file twice changes nothing; a revised USGS event replaces the old version only when it is newer. A file that fails validation is quarantined as `*.json.bad` and the run is marked failed.
3. **Transform.** dbt builds `staging` → `intermediate` → `marts`. This is where BMKG snapshots are deduplicated, the same quake in both catalogues is matched, and every quake gets a location (province on land, nearest province at sea, a neighbouring country, or open ocean) with PostGIS.
4. **Publish and serve.** Only when the whole build passes, `quake transform` copies the marts into the `published` schema in one transaction. The dashboard reads nothing else.
5. **Orchestrate.** Four Airflow DAGs call the same CLI. Airflow holds no data logic, so every step also runs by hand and is tested without Airflow.

## How to run

Requirements: Docker with Compose. Nothing else is needed on the host.

```bash
git clone <this repository>
cd <repository folder>
docker compose up -d
```

| What | Where |
|---|---|
| Dashboard | http://localhost:8501 |
| Airflow web UI | http://localhost:8080 (user `airflow`, password `airflow`, local development only) |
| Warehouse | `postgresql://quake:quake@localhost:5433/quake` |

On the first start, the `quake_setup` DAG downloads the province and country maps, backfills USGS since 2016 (one request per calendar year, split automatically when a year exceeds 20,000 events) and runs the first `dbt build`. That takes roughly 10 to 20 minutes; until then the dashboard says that the first data is being prepared. After that the regular schedules take over. Every service binds to `127.0.0.1` only.

On Linux, add `AIRFLOW_UID=<output of id -u>` to `.env` once so Airflow can write to your checkout (see `.env.example`).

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
        r_prov[(raw.provinces)]
        r_ctry[(raw.countries)]
    end
    subgraph staging
        stg_usgs__events
        stg_bmkg__events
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
    data_sources[/"seed: data_sources"/]

    r_usgs --> stg_usgs__events
    r_bmkg --> stg_bmkg__events
    r_prov --> stg_geo__provinces
    r_ctry --> stg_geo__countries
    stg_bmkg__events --> int_bmkg__events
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
    int_earthquakes__unified --> fct_earthquakes
    int_earthquakes__located --> fct_earthquakes
    stg_geo__countries --> fct_earthquakes
    int_earthquakes__unified --> dim_date
    stg_geo__provinces --> dim_province
    province_names --> dim_province
    data_sources --> dim_source
```

(`int_earthquakes__located` also reads the raw map tables directly: it fingerprints them to know when every location must be recomputed.)

One row in `fct_earthquakes` is one real earthquake, whether USGS, BMKG or both recorded it. The model files are in `transform/models/`; `uv run dbt docs generate` in `transform/` builds the full documentation with lineage. Example analyses live in `transform/analyses/` (shallow M5+ quakes per region per year, the busiest months, BMKG vs USGS magnitude differences).

## Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| **ELT with a landing zone** | Raw responses are kept as files, so a bug in parsing or modelling is fixed by replaying, not by re-downloading. BMKG data cannot be re-downloaded at all. | Disk space; the files are not cleaned up automatically. |
| **PostgreSQL + PostGIS** instead of DuckDB | Closer to a company warehouse; several readers and writers at once (Airflow, dbt, dashboard); mature spatial functions. | Needs a server (a container here). |
| **Airflow** instead of Dagster | Far more common in job postings. The DAGs only call the CLI, so moving to Dagster or cron means rewriting one small file. | Heavier: about 1 GB of RAM for Airflow alone. |
| **Upserts with an `updated` guard** | Re-running any step never duplicates rows; an older copy of an event never overwrites a newer one. | Slightly more complex SQL than plain inserts. |
| **Incremental USGS with checkpoints** | Hourly: changes since the last successful run (1-hour overlap, last 30 days); weekly: the whole history, with its own checkpoint. A checkpoint only moves after a fully successful run. | Revisions older than 30 days wait for the weekly run. |
| **Backfill in calendar-year windows, bisected above 20,000 events** | USGS refuses larger queries; a year with a big aftershock sequence is split automatically. | More requests in dense years (paused 1 s apart). |
| **BMKG as 10-minute snapshots** | The only way to build a BMKG history from a feed that shows ~15 quakes. | No BMKG history before collection started (December 2026); gaps while the pipeline is down. |
| **Matching USGS ↔ BMKG** as mutual nearest within 60 s and 100 km | One quake should appear once, with both magnitudes. Mutual nearest avoids two BMKG quakes claiming one USGS quake. | Thresholds are judgement calls; warning tests flag doubtful cases. |
| **Exact nearest province** (geography distance, KNN only as an upper bound) | A quake at sea belongs to the closest province up to 370 km (Indonesia's EEZ), otherwise open ocean or a neighbouring country. | The location model is the slowest step, so it is incremental, keyed on coordinates plus a fingerprint of the maps and rules. |
| **Magnitudes are not converted to "SR" (Richter)** | Indonesian media say "SR", but modern catalogues use other scales (mb, Mw) and there is no honest conversion. The dashboard shows "Magnitudo 5,4 (BMKG)" or "(USGS, mb)". | Readers have to learn one sentence: "the news calls this SR". |
| **One PostgreSQL advisory lock** for every pipeline step | Ingestion and dbt never overlap, whether started by Airflow or by hand. Airflow pools were tried first, but they do not cover manual runs. | The lock is cooperative: a raw SQL session can still bypass it. |
| **Write-audit-publish** (`published` schema) | A failed test never reaches the dashboard; readers see the old set or the new set, never a mix. The dashboard reads facts, maps and build info in one transaction, in the publisher's lock order. | One copy of the marts (small here). |
| **Streamlit** instead of Metabase or Power BI | Everything is code: reviewed, tested (the numbers and wording are pure functions covered by pytest) and started by `docker compose up`. | Business users cannot build their own charts; `published` can be connected to a BI tool later. |

A full walkthrough of these concepts, with file and line references, exercises and interview questions, is in [docs/PANDUAN-BELAJAR.md](docs/PANDUAN-BELAJAR.md) (in Indonesian). The dashboard design process (personas, problem statement, ideas, prototype tests) is in [docs/design-thinking-dashboard.md](docs/design-thinking-dashboard.md).

## Data quality and observability

- **dbt tests on every build:** uniqueness, not-null, relationships, accepted values, plus project rules: every BMKG and USGS quake appears exactly once after merging, every fact row comes from a source, matches respect the time and distance limits, all 34 provinces exist, every quake has a location computed with the current maps and rules.
- **Warning tests** flag cases that need a human (BMKG feeds that disagree, BMKG quakes close together, unmatched BMKG quakes with a USGS candidate). They are reported, not blocking.
- **Failures are visible:** every command exits non-zero on failure and Airflow retries, times out and marks the run red. Exit code 99 means "not ready yet" and shows as skipped.
- **Freshness on the dashboard:** BMKG (worst of the three feeds), USGS and the last publication each show green, yellow or red based on their schedules, re-checked every minute.

## CI

`.github/workflows/ci.yml` runs on every push: `ruff check`, `pytest` against a PostGIS service, loading the sample data twice to prove the second load adds no rows, and a full `dbt build` on sample data (`tests/fixtures/`, including simplified real maps). CI never calls USGS or BMKG.

## Limitations

- BMKG history only exists from the moment this pipeline started collecting (December 2026); before that the data is USGS only.
- USGS rarely records quakes below about magnitude 4 in Indonesia, so counts of small quakes are not comparable over sources.
- Province borders are the 34 provinces of 2017. The four newer Papua provinces (2022) are counted under Papua or Papua Barat.
- Quakes at sea are attributed to the nearest province within 370 km; that is a convention, not an administrative fact.
- Airflow runs with LocalExecutor on one machine, and credentials in `docker-compose.yml` are local development defaults, not suitable for a shared server.
- Freshness is shown on the dashboard, but there is no alerting (e-mail, chat) yet.

## Project structure

```
src/quake/          extract, validate and load (CLI: python -m quake), dashboard data logic
transform/          dbt project: staging, intermediate, marts, tests, seeds, analyses
dags/               Airflow DAGs (call the CLI)
dashboard/          Streamlit app and its Dockerfile
airflow/            Airflow image (separate virtualenv for the pipeline and dbt)
tests/              pytest, sample data and CI fixtures
docs/               learning guide (Indonesian), dashboard design notes, diagrams
```

## Screenshots

Dashboard, top layer: count, M5+ quakes, largest magnitude, data freshness, latest quakes and map.

![Dashboard](docs/img/dashboard.png)

Airflow: the four DAGs.

![Airflow DAGs](docs/img/airflow-dags.png)

## Data sources and attribution

- **USGS Earthquake Hazards Program**, FDSN Event Web Service (public domain): https://earthquake.usgs.gov/fdsnws/event/1/
- **BMKG** (Badan Meteorologi, Klimatologi, dan Geofisika), Data Terbuka BMKG: https://data.bmkg.go.id/. Source: BMKG.
- **geoBoundaries**, Indonesia ADM1 (© OpenStreetMap contributors, ODbL): https://www.geoboundaries.org/
- **Natural Earth**, Admin 0 countries 1:50m (public domain): https://www.naturalearthdata.com/
- Basemap © CARTO, © OpenStreetMap contributors.
