"""Does Airflow itself accept the DAGs, and does the image know every command in them? Runs inside the Airflow image
(.github/workflows/ci.yml), because the project's own environment has no Airflow."""

import re
import subprocess

from airflow.dag_processing.dagbag import DagBag

bag = DagBag("/opt/project/dags")
assert not bag.import_errors, bag.import_errors
assert sorted(bag.dags) == ["quake_bmkg_snapshot", "quake_setup", "quake_usgs_hourly", "quake_usgs_weekly_full"]

for command in sorted({task.bash_command for dag in bag.dags.values() for task in dag.tasks}):
    # One call of the pipeline and nothing behind it, or the check below would only be about the first.
    assert re.fullmatch(r"cd /opt/project && /opt/quake-venv/bin/python -m quake [a-z0-9 -]+", command), command
    # There is no database here. A good command gets as far as the connection; one with a wrong name or option does not.
    run = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
    assert run.returncode == 1 and "\npsycopg.OperationalError: " in run.stderr, f"{command}\n{run.stderr}"
    print("ok:", command)
