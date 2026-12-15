"""Throw-away local Postgres for developing and evaluating the AI layer.

The real (hosted) database is never touched by evals or red-team runs. This starts a
disposable Docker container on port 5433, loads data/cleaned/*.csv, and computes the RFM and
churn tables exactly as the main pipeline does.

    python -m commerceiq_ai.devdb up      # start + load
    python -m commerceiq_ai.devdb down    # remove
    python -m commerceiq_ai.devdb url     # print the connection URL
"""

import os
import subprocess
import sys
import time
from pathlib import Path

NAME = "commerceiq_ai_dev"
PORT = 5433
URL = f"postgresql+psycopg2://commerceiq:dev@127.0.0.1:{PORT}/commerceiq"
ROOT = Path(__file__).resolve().parent.parent


def _run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True)


def up():
    if NAME in _run("docker", "ps", "-a", "--format", "{{.Names}}").stdout.split():
        _run("docker", "start", NAME, check=False)
    else:
        _run("docker", "run", "-d", "--name", NAME, "-p", f"{PORT}:5432",
             "-e", "POSTGRES_USER=commerceiq", "-e", "POSTGRES_PASSWORD=dev",
             "-e", "POSTGRES_DB=commerceiq", "postgres:16")
    for _ in range(60):
        if _run("docker", "exec", NAME, "pg_isready", "-U", "commerceiq", check=False).returncode == 0:
            break
        time.sleep(1)
    time.sleep(2)

    # Point the pipeline modules at the throw-away DB *before* they import src/db.py (.env must not win).
    os.environ["DATABASE_URL"] = URL
    sys.path.insert(0, str(ROOT / "src"))
    import load_to_db, rfm, churn  # noqa: E402
    load_to_db.main()
    rfm.main()
    churn.main()
    print(f"\nDev database ready: {URL}")


def down():
    _run("docker", "rm", "-f", NAME, check=False)
    print("removed", NAME)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "up"
    {"up": up, "down": down, "url": lambda: print(URL)}[cmd]()
