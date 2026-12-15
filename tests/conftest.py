"""Shared fixtures. Everything that needs the database skips itself cleanly if it is not running."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "src", ROOT / "dashboard"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from commerceiq_ai.devdb import URL as DEV_URL  # noqa: E402


@pytest.fixture(scope="session")
def db_url():
    """URL of the throw-away dev Postgres (docker, port 5433). Integration tests skip if it is down."""
    from sqlalchemy import create_engine, text
    try:
        with create_engine(DEV_URL, connect_args={"connect_timeout": 3}).connect() as c:
            if c.execute(text("SELECT COUNT(*) FROM orders")).scalar() == 0:
                pytest.skip("dev database is empty - run: python -m commerceiq_ai.devdb up")
    except pytest.skip.Exception:
        raise
    except Exception as e:
        pytest.skip(f"dev database not reachable ({type(e).__name__}) - run: python -m commerceiq_ai.devdb up")
    return DEV_URL


@pytest.fixture(scope="session")
def engine(db_url):
    from sqlalchemy import create_engine
    return create_engine(db_url, pool_pre_ping=True)


@pytest.fixture
def ai_env(db_url, monkeypatch):
    """Point the AI layer at the dev DB for tests that call database_url()."""
    monkeypatch.setenv("AI_DATABASE_URL", db_url)
    return db_url


@pytest.fixture(scope="session")
def cleaned():
    """All cleaned CSVs as DataFrames, keyed by table name."""
    import pandas as pd
    d = ROOT / "data" / "cleaned"
    return {p.stem: pd.read_csv(p) for p in sorted(d.glob("*.csv"))}


def _admin_engine(db_url):
    from sqlalchemy import create_engine
    return create_engine(db_url.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")


def _make_db(db_url, name, clone: bool):
    from sqlalchemy import text
    admin = _admin_engine(db_url)
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        if clone:   # Postgres cannot copy a database while others are connected: drop idle pooled sessions (engines reconnect by themselves)
            c.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'commerceiq' AND pid <> pg_backend_pid()"))
            c.execute(text(f"CREATE DATABASE {name} TEMPLATE commerceiq"))
        else:
            c.execute(text(f"CREATE DATABASE {name}"))
    return admin, db_url.rsplit("/", 1)[0] + "/" + name


@pytest.fixture
def scratch_db(db_url):
    """A throw-away COPY of the dev database. Tests may damage it freely; it is dropped afterwards."""
    admin, url = _make_db(db_url, "commerceiq_pytest_scratch", clone=True)
    yield url
    from sqlalchemy import text
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS commerceiq_pytest_scratch WITH (FORCE)"))
    admin.dispose()


@pytest.fixture
def empty_db(db_url):
    """A brand-new EMPTY database (no tables), for testing the pipeline from scratch."""
    admin, url = _make_db(db_url, "commerceiq_pytest_empty", clone=False)
    yield url
    from sqlalchemy import text
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS commerceiq_pytest_empty WITH (FORCE)"))
    admin.dispose()
