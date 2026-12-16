# Airflow + this project's pipeline (ingestion CLI and dbt).
# The pipeline runs in its own virtualenv (/opt/quake-venv), so its packages (dbt, pydantic, psycopg, ...)
# never clash with Airflow's own. The project source is mounted at /opt/project at run time
# (see docker-compose.yml), so code changes need no rebuild; only dependency changes do.
FROM apache/airflow:3.4.1-python3.12

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /usr/local/bin/uv

USER root
COPY pyproject.toml uv.lock /tmp/quake/
# /usr/bin/python3.12 is the image's base interpreter; Airflow itself lives in a separate venv (~/.local).
RUN cd /tmp/quake \
 && env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/opt/quake-venv UV_PYTHON=/usr/bin/python3.12 \
    uv sync --frozen --no-default-groups --no-install-project \
 && rm -rf /tmp/quake /root/.cache
USER airflow
