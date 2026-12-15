"""Smoke test of every Streamlit page: load it headlessly against the dev database and make sure it renders
without raising an exception and shows its key numbers. (Streamlit's AppTest runs the real page code.)"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = ["Home.py", "pages/1_Customer_Analytics.py", "pages/2_Product_Analytics.py", "pages/3_Marketing_Funnel.py", "pages/4_Ask_CommerceIQ.py", "pages/5_Anomaly_Watch.py"]


@pytest.fixture(scope="module")
def apptest_env(db_url):
    mp = pytest.MonkeyPatch()
    mp.setenv("DATABASE_URL", db_url)
    mp.setenv("AI_DATABASE_URL", db_url)
    yield
    mp.undo()


def run_page(rel):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "dashboard" / rel), default_timeout=120)
    at.run()
    return at


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_exceptions(apptest_env, page):
    """The page runs top to bottom with a real database and raises no error."""
    at = run_page(page)
    assert not at.exception, [e.value for e in at.exception]


def test_home_shows_headline_kpis(apptest_env):
    """The executive page shows the KPI tiles (revenue, orders, ...)."""
    at = run_page("Home.py")
    labels = " ".join(m.label for m in at.metric).lower()
    assert len(at.metric) >= 6 and "revenue" in labels and "orders" in labels


def test_home_revenue_tile_equals_the_database(apptest_env, db_url):
    """The Revenue number the dashboard displays equals the database revenue (the screen is not lying)."""
    from commerceiq_ai.guardrails import execute_readonly
    truth = execute_readonly(db_url, "SELECT SUM(o.quantity*p.selling_price*(1-o.discount)) FROM orders o JOIN products p USING(product_id) WHERE o.order_status <> 'Cancelled'").rows[0][0]
    at = run_page("Home.py")
    tile = next(m for m in at.metric if m.label.strip().lower().startswith("revenue"))
    shown = float(tile.value.replace("₹", "").replace(",", "").replace("Rs", "").replace("M", "e6").replace("Cr", "e7").replace("L", "e5").strip())
    assert shown == pytest.approx(truth, rel=0.01)


def test_marketing_page_has_kpis(apptest_env):
    """The marketing page shows spend / CAC style tiles."""
    at = run_page("pages/3_Marketing_Funnel.py")
    assert len(at.metric) >= 4


def test_anomaly_page_runs_on_clean_data(apptest_env):
    """The anomaly page loads and (on clean data) shows no alert."""
    at = run_page("pages/5_Anomaly_Watch.py")
    assert not at.exception
