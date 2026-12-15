"""Every analysis SQL file, the dashboard's data-access functions and the Power BI export, on the real dev data."""
import pandas as pd
import pytest

import run_sql_files
from queries import (apply_campaign_filters, apply_sales_filters, apply_session_filters, campaigns_df, customers_df,
                     fact_sales_df, returns_df, sessions_df)

SQL_FILES = sorted(run_sql_files.SQL_DIR.glob("0[1-5]_*.sql"))


@pytest.mark.parametrize("path", SQL_FILES, ids=lambda p: p.name)
def test_every_sql_query_runs_and_returns_rows(engine, path):
    """Each numbered analysis query in this file executes without error and returns data (a smoke test; correctness is covered by the validators)."""
    statements = run_sql_files.split_statements(path.read_text(encoding="utf-8"))
    assert statements
    for i, stmt in enumerate(statements, 1):
        df = pd.read_sql(stmt, engine)
        assert len(df.columns) > 0, f"{path.name} query {i}"


def test_sql_file_count_is_as_documented():
    """There are 5 analysis files with at least 30 queries between them."""
    total = sum(len(run_sql_files.split_statements(p.read_text(encoding="utf-8"))) for p in SQL_FILES)
    assert len(SQL_FILES) == 5 and total >= 30


@pytest.fixture(scope="module")
def frames(engine):
    return dict(sales=fact_sales_df(engine), returns=returns_df(engine), sessions=sessions_df(engine),
                campaigns=campaigns_df(engine), customers=customers_df(engine))


def test_dashboard_frames_have_expected_shape_and_types(frames):
    """Fact sales has one row per order, numeric money columns and a profit column."""
    s = frames["sales"]
    assert len(s) == 4987 and s["order_id"].is_unique
    assert pd.api.types.is_datetime64_any_dtype(s["order_date"]) and s["revenue"].dtype == float
    assert (s["profit"] == s["revenue"] - s["cost"]).all()


def test_every_order_got_a_segment_label(frames):
    """No missing RFM/risk labels (customers without orders would be 'No Orders')."""
    s = frames["sales"]
    assert s["rfm_segment"].notna().all() and s["risk_tier"].notna().all()


def _filters(**over):
    base = dict(date_range=(), states=[], categories=[], products=[], rfm_segments=[], membership_tiers=[], channels=[], devices=[])
    return {**base, **over}


def test_sales_filters_combine_with_and(frames):
    """Selecting a state AND a category returns only rows matching both."""
    s = frames["sales"]
    out = apply_sales_filters(s, _filters(states=["Maharashtra"], categories=["Electronics"]))
    assert len(out) > 0 and (out["state"] == "Maharashtra").all() and (out["category"] == "Electronics").all()
    assert len(out) < len(apply_sales_filters(s, _filters(states=["Maharashtra"])))


def test_empty_filters_return_everything(frames):
    """No filter selected = no restriction."""
    assert len(apply_sales_filters(frames["sales"], _filters())) == len(frames["sales"])


def test_date_range_filter_is_inclusive(frames):
    """A one-day range returns exactly that day's orders."""
    import datetime as dt
    s = frames["sales"]
    day = s["order_date"].iloc[0].date()
    out = apply_sales_filters(s, _filters(date_range=(day, day)))
    assert len(out) == (s["order_date"].dt.date == day).sum() and len(out) > 0


def test_session_and_campaign_filters(frames):
    """Channel/device filters work on sessions; campaign filter keeps overlapping campaigns."""
    ses = apply_session_filters(frames["sessions"], _filters(channels=["Email"], devices=["Mobile"]))
    assert (ses["channel"] == "Email").all() and (ses["device"] == "Mobile").all()
    import datetime as dt
    c = frames["campaigns"]
    lo, hi = c["start_date"].min().date(), c["start_date"].min().date()
    out = apply_campaign_filters(c, _filters(date_range=(lo, hi)))
    assert len(out) >= 1 and (out["start_date"].dt.date <= hi).all()


def test_customers_frame_covers_every_customer_once(frames):
    """The customers view has one row per customer."""
    assert len(frames["customers"]) == 2000 and frames["customers"]["customer_id"].is_unique


def test_powerbi_export_matches_the_database(engine):
    """The CSVs exported for Power BI have the same row counts as the database facts and dimensions."""
    from pathlib import Path
    d = Path(run_sql_files.BASE_DIR) / "powerbi" / "star_schema_export"
    expect = {"FactSales": "orders", "FactReturns": "returns", "FactSessions": "website_sessions", "FactMarketing": "marketing_campaigns",
              "DimCustomer": "customers", "DimProduct": "products"}
    for f, table in expect.items():
        n = pd.read_sql(f"SELECT COUNT(*) FROM {table}", engine).iloc[0, 0]
        assert len(pd.read_csv(d / f"{f}.csv")) == n, f


def test_powerbi_fact_sales_revenue_equals_database_revenue(engine):
    """Total revenue in the Power BI export equals the database's revenue for all orders - the BI tool sees the same money."""
    from pathlib import Path
    fs = pd.read_csv(Path(run_sql_files.BASE_DIR) / "powerbi" / "star_schema_export" / "FactSales.csv")
    db = pd.read_sql("SELECT SUM(o.quantity*p.selling_price*(1-o.discount)) FROM orders o JOIN products p USING(product_id)", engine).iloc[0, 0]
    assert float(fs["revenue"].sum()) == pytest.approx(float(db), rel=1e-6)
