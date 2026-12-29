# The dashboard: Streamlit + Plotly + psycopg only (dependency group "dashboard" plus the project's own
# dependencies). Like the Airflow image, the code is mounted at /opt/project, so no rebuild for code changes.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.16 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock /tmp/quake/
RUN cd /tmp/quake \
 && UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --frozen --no-default-groups --group dashboard --no-install-project \
 && rm -rf /tmp/quake /root/.cache

# Title and link preview (WhatsApp, LinkedIn): these read only Streamlit's static page, which says "Streamlit".
# The build fails here if a new Streamlit version changes that line.
COPY dashboard/head.html /tmp/head.html
RUN page=/opt/venv/lib/python3.12/site-packages/streamlit/static/index.html \
 && grep -q '<title>Streamlit</title>' "$page" \
 && sed -i -e 's/<html lang="en">/<html lang="id">/' \
           -e '/<title>Streamlit<\/title>/{' -e 'r /tmp/head.html' -e 'd' -e '}' "$page" \
 && rm /tmp/head.html

ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/opt/project/src HOME=/tmp
WORKDIR /opt/project
USER nobody
EXPOSE 8501
CMD ["streamlit", "run", "dashboard/server.py", "--server.port", "8501", "--server.address", "0.0.0.0"]
