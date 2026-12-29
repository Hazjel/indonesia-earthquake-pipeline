"""Starts the dashboard (app.py) with one extra address, /status, for monitoring:

    streamlit run dashboard/server.py

/status answers 200, or 503 when a part of the pipeline has stopped or the database is down, with the details as
JSON. .github/workflows/monitor.yml asks it from outside the server.
"""

import os
import time
from functools import lru_cache

import psycopg
import streamlit as st
from starlette.responses import JSONResponse
from starlette.routing import Route

from quake import dashboard as d

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://quake:quake@localhost:5433/quake")


@lru_cache(maxsize=1)
def health(minute: int) -> dict:
    """Read at most once a minute, however often the public address is called."""
    with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
        return d.load_health(conn)


def status(request) -> JSONResponse:
    try:
        report = d.status_report(health(int(time.time() // 60)))
    except psycopg.Error:
        report = {"ok": False, "error": "database not ready"}
    return JSONResponse(report, status_code=200 if report["ok"] else 503)


app = st.App("app.py", routes=[Route("/status", status)])
