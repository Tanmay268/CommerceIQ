"""The pipeline scripts themselves, run for real in throw-away places:
  generate -> clean -> load into an EMPTY database -> RFM -> churn -> forecast -> Power BI export.
Nothing here touches the repo's data files or the real database."""
import filecmp
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]


def test_data_generator_is_deterministic_and_matches_the_committed_raw_data(tmp_path):
    """Running generate_data.py again (seed 42) recreates the committed raw CSVs byte for byte - so every number in the project is reproducible."""
    code = (f"import sys; sys.path.insert(0, r'{ROOT / 'src'}'); import generate_data as g; from pathlib import Path; "
            f"g.OUT_DIR = Path(r'{tmp_path / 'raw'}'); g.TRUTH_DIR = Path(r'{tmp_path / 'truth'}'); "
            "g.OUT_DIR.mkdir(); g.TRUTH_DIR.mkdir(); g.main()")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert p.returncode == 0, p.stderr[-800:]
    for f in sorted((ROOT / "data" / "raw").glob("*.csv")):
        assert filecmp.cmp(f, tmp_path / "raw" / f.name, shallow=False), f.name
    man = json.loads((tmp_path / "truth" / "manifest.json").read_text())
    assert man["seed"] == 42 and man["raw_row_counts"]["orders"] == 5020


def test_cleaning_the_committed_raw_data_reproduces_the_committed_cleaned_data(tmp_path, monkeypatch):
    """Running the whole cleaning step on data/raw gives exactly the committed data/cleaned files."""
    import clean_data as cd
    monkeypatch.setattr(cd, "CLEAN_DIR", tmp_path)
    monkeypatch.setattr(cd, "report_lines", [])
    monkeypatch.setattr(cd, "log", lambda line="": cd.report_lines.append(line))
    # same steps, same order as clean_data.main() (which also appends to the repo's decisions log - we do not want that here)
    customers, products = cd.clean_customers(), cd.clean_products()
    orders = cd.clean_orders(customers, products)
    cd.clean_payments(orders, products); cd.clean_returns(orders); cd.clean_marketing_campaigns(); cd.clean_website_sessions(customers)
    for f in sorted((ROOT / "data" / "cleaned").glob("*.csv")):
        pd.testing.assert_frame_equal(pd.read_csv(f), pd.read_csv(tmp_path / f.name), check_dtype=False, obj=f.name)
    assert sum("Cleaned row count" in line for line in cd.report_lines) == 7


def test_pipeline_steps_exist_and_are_in_dependency_order():
    """run_all.py lists real scripts, with generate before clean before load before the analytics steps."""
    import run_all
    assert all((ROOT / "src" / s).exists() for s in run_all.STEPS)
    order = {s: i for i, s in enumerate(run_all.STEPS)}
    assert order["generate_data.py"] < order["clean_data.py"] < order["load_to_db.py"] < order["rfm.py"] < order["export_powerbi_star_schema.py"]


@pytest.fixture(scope="module")
def built(db_url, tmp_path_factory):
    """Run load -> rfm -> churn -> forecast -> export ONCE inside a brand-new empty database (shared by the tests below)."""
    from sqlalchemy import text
    from tests.conftest import _make_db
    tmp = tmp_path_factory.mktemp("pipeline")
    admin, url = _make_db(db_url, "commerceiq_pytest_empty", clone=False)
    mp = pytest.MonkeyPatch()
    mp.setenv("DATABASE_URL", url)
    import churn, export_powerbi_star_schema as ex, forecasting, load_to_db, rfm
    mp.setattr(forecasting, "FIG_DIR", tmp)
    mp.setattr(ex, "OUT_DIR", tmp / "pbi")
    (tmp / "pbi").mkdir()
    load_to_db.main(); rfm.main(); churn.main(); forecasting.main(); ex.main()
    eng = create_engine(url)
    yield eng, tmp
    eng.dispose(); mp.undo()
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS commerceiq_pytest_empty WITH (FORCE)"))
    admin.dispose()


def count(e, t):
    with e.connect() as c:
        return c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()


def test_load_to_db_builds_the_schema_and_loads_every_table(built):
    """From an empty database: the schema is created and every table has exactly the CSV's row count (load_to_db also asserts this itself)."""
    e, _ = built
    for t, n in {"customers": 2000, "products": 150, "orders": 4987, "payments": 4987, "returns": 297, "marketing_campaigns": 24, "website_sessions": 15000}.items():
        assert count(e, t) == n, t


def test_rfm_and_churn_scripts_populate_their_tables(built):
    """The RFM and churn scripts fill customer_rfm (customers with orders) and customer_risk (all customers)."""
    e, _ = built
    assert count(e, "customer_rfm") == 1800 and count(e, "customer_risk") == 2000


def test_from_scratch_database_equals_the_dev_database(built, engine):
    """A database built from scratch by the scripts holds the same RFM and risk results as the dev database (reproducible pipeline)."""
    e, _ = built
    for q in ("SELECT customer_id, rfm_segment, r_score, f_score, m_score FROM customer_rfm ORDER BY 1",
              "SELECT customer_id, risk_tier, total_orders FROM customer_risk ORDER BY 1"):
        pd.testing.assert_frame_equal(pd.read_sql(q, e), pd.read_sql(q, engine))


def test_forecast_script_stores_actuals_and_three_forecast_months(built):
    """monthly_revenue_forecast holds the actual months plus 3 forecast months and a chart image is written."""
    e, tmp = built
    df = pd.read_sql("SELECT * FROM monthly_revenue_forecast ORDER BY forecast_month", e)
    assert (~df["is_actual"]).sum() == 3 and df["is_actual"].sum() >= 10 and (df["forecast_revenue"] > 0).all()
    assert (tmp / "revenue_forecast.png").stat().st_size > 5000


def test_forecast_actuals_exclude_partial_months(built):
    """The first and the in-progress last month are not in the actual series (they would look like fake dips)."""
    e, _ = built
    months = pd.read_sql("SELECT forecast_month FROM monthly_revenue_forecast WHERE is_actual ORDER BY 1", e)["forecast_month"].astype(str)
    assert "2026-08-01" not in set(months) and "2025-08-01" not in set(months)


def test_powerbi_export_produces_all_eight_files_with_the_right_content(built):
    """The star-schema export writes 8 CSVs; facts have one row per source row; DimDate covers every order date."""
    e, tmp = built
    files = {p.name: pd.read_csv(p) for p in (tmp / "pbi").glob("*.csv")}
    assert len(files) == 8 and len(files["FactSales.csv"]) == 4987 and len(files["DimCustomer.csv"]) == 2000
    dates = set(pd.to_datetime(files["DimDate.csv"]["date"]).dt.date)
    assert set(pd.to_datetime(files["FactSales.csv"]["order_date"]).dt.date) <= dates
    assert set(files["DimChannel.csv"]["channel_type"]) <= {"Paid", "Owned", "Organic", "Other"}


def test_powerbi_fact_profit_equals_revenue_minus_cost(built):
    """In the exported sales fact, profit = revenue - cost for every row."""
    _, tmp = built
    f = pd.read_csv(tmp / "pbi" / "FactSales.csv")
    assert ((f["revenue"] - f["cost"]).round(2) - f["profit"]).abs().max() < 0.011


def test_marketing_fact_handles_zero_conversions(built):
    """Campaigns with zero conversions get an empty CAC (not infinity)."""
    _, tmp = built
    m = pd.read_csv(tmp / "pbi" / "FactMarketing.csv")
    assert not m["cac"].isin([float("inf")]).any()
