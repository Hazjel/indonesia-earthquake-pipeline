# The dashboard: Streamlit + Plotly + psycopg only (dependency group "dashboard" plus the project's own
# dependencies). Like the Airflow image, the code is mounted at /opt/project, so no rebuild for code changes.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock /tmp/quake/
RUN cd /tmp/quake \
 && UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --frozen --no-default-groups --group dashboard --no-install-project \
 && rm -rf /tmp/quake /root/.cache

ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/opt/project/src HOME=/tmp
WORKDIR /opt/project
USER nobody
EXPOSE 8501
CMD ["streamlit", "run", "dashboard/app.py", "--server.port", "8501", "--server.address", "0.0.0.0"]
