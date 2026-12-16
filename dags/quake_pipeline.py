"""Airflow DAGs for the earthquake pipeline.

Airflow does not move data itself. It runs the commands this project already has, on a schedule,
in the right order, retries them, and shows every run and its log in the web UI:

    quake_setup              once        maps -> USGS history -> dbt (full rebuild)
    quake_bmkg_snapshot      every 10 min  snapshot the BMKG feeds
    quake_usgs_hourly        every hour  new/revised USGS quakes -> dbt
    quake_usgs_weekly_full   weekly      revisions over the whole history -> dbt (full rebuild)

A command signals failure with a non-zero exit code (see src/quake/__main__.py), which makes the task
fail: Airflow retries it, then marks the run red.

catchup=False everywhere: the ingestion keeps its own checkpoints, so one run after an outage already
fetches everything that was missed. Replaying every skipped hourly slot would only repeat that work.
"""

from datetime import UTC, datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# The pipeline's own virtualenv and the mounted project (see airflow/Dockerfile and docker-compose.yml)
QUAKE = "cd /opt/project && /opt/quake-venv/bin/python -m quake"
DBT_BUILD = "cd /opt/project/transform && /opt/quake-venv/bin/dbt build --profiles-dir ."

START = datetime(2026, 12, 1, tzinfo=UTC)
DEFAULTS = {
    "retries": 2,
    "retry_delay": timedelta(minutes=5),  # a short network or API hiccup usually passes in minutes
}


def ingest(task_id: str, command: str, **kwargs) -> BashOperator:
    return BashOperator(task_id=task_id, bash_command=f"{QUAKE} {command}",
                        execution_timeout=timedelta(minutes=20), **kwargs)


def dbt_build(full_refresh: bool = False) -> BashOperator:
    return BashOperator(
        task_id="dbt_build",
        bash_command=DBT_BUILD + (" --full-refresh" if full_refresh else ""),
        pool="dbt",  # one dbt build at a time: they share transform/target
        execution_timeout=timedelta(minutes=30),
    )


with DAG(
    "quake_setup",
    description="First load: maps, USGS history since 2016, then a full dbt build",
    schedule="@once",
    start_date=START,
    catchup=False,
    default_args=DEFAULTS,
    tags=["quake", "setup"],
):
    (
        ingest("load_boundaries", "boundaries")
        >> ingest("backfill_usgs", "backfill", pool="usgs")
        >> dbt_build(full_refresh=True)
    )

with DAG(
    "quake_bmkg_snapshot",
    description="BMKG keeps only its ~15 latest quakes, so snapshot it often",
    schedule="*/10 * * * *",
    start_date=START,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=2)},  # the next run is only 10 min away
    tags=["quake", "ingest"],
):
    ingest("snapshot_bmkg", "bmkg")

with DAG(
    "quake_usgs_hourly",
    description="USGS quakes added or revised in the last 30 days, then refresh the marts",
    schedule="5 * * * *",
    start_date=START,
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULTS,
    tags=["quake", "ingest", "transform"],
):
    ingest("ingest_usgs", "usgs", pool="usgs") >> dbt_build()

with DAG(
    "quake_usgs_weekly_full",
    description="Revisions to older USGS quakes (whole history), then rebuild everything from scratch",
    schedule="30 3 * * 0",  # Sunday 03:30 UTC
    start_date=START,
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULTS,
    tags=["quake", "ingest", "transform"],
):
    ingest("ingest_usgs_full", "usgs --full", pool="usgs") >> dbt_build(full_refresh=True)
