"""The governed metric layer must give the same numbers as an *independent* calculation done in pandas
straight from the cleaned CSV files. Two different routes to the same answer = the number can be trusted."""
import pandas as pd
import pytest

from commerceiq_ai import semantic_layer as sl
from commerceiq_ai.guardrails import execute_readonly


@pytest.fixture(scope="module")
def truth(cleaned):
    o = cleaned["orders"].merge(cleaned["products"][["product_id", "selling_price", "unit_cost", "category"]], on="product_id")
    o = o.merge(cleaned["customers"][["customer_id", "state"]], on="customer_id")
    o["revenue"] = o["quantity"] * o["selling_price"] * (1 - o["discount"])
    o["cost"] = o["quantity"] * o["unit_cost"]
    o["month"] = pd.to_datetime(o["order_date"]).dt.to_period("M").astype(str)
    return o[o["order_status"] != "Cancelled"]


def q(db_url, metrics, group_by=None, **kw):
    c = sl.compile_metric_query(metrics, group_by, limit=500, **kw)
    return execute_readonly(db_url, c.sql, c.params, max_rows=5000)


def test_total_revenue_orders_cost(db_url, truth):
    """Total revenue, order count and cost equal the pandas calculation."""
    r = q(db_url, ["revenue", "orders", "cost"]).as_dicts()[0]
    assert r["revenue"] == pytest.approx(truth["revenue"].sum(), rel=1e-9)
    assert r["orders"] == len(truth) and r["cost"] == pytest.approx(truth["cost"].sum(), rel=1e-9)


def test_average_order_value(db_url, truth):
    """AOV = revenue / orders."""
    r = q(db_url, ["aov"]).as_dicts()[0]
    assert r["aov"] == pytest.approx(truth["revenue"].sum() / len(truth), rel=1e-9)


def test_revenue_by_category_matches_and_sums_to_total(db_url, truth):
    """Revenue per category matches pandas AND the categories add up to the total (no join fan-out inflating revenue)."""
    rows = q(db_url, ["revenue"], ["category"]).as_dicts()
    got = {r["category"]: r["revenue"] for r in rows}
    exp = truth.groupby("category")["revenue"].sum()
    for k, v in exp.items():
        assert got[k] == pytest.approx(v, rel=1e-9)
    assert sum(got.values()) == pytest.approx(truth["revenue"].sum(), rel=1e-9)


@pytest.mark.parametrize("dim", ["state", "month", "payment_method", "brand", "rfm_segment", "risk_tier", "membership_tier", "gender"])
def test_any_breakdown_adds_up_to_the_total(db_url, truth, dim):
    """Whatever dimension you group by, the pieces sum to the same total - a classic fan-out check."""
    rows = q(db_url, ["revenue", "orders"], [dim]).as_dicts()
    assert sum(r["revenue"] for r in rows) == pytest.approx(truth["revenue"].sum(), rel=1e-9)
    assert sum(r["orders"] for r in rows) == len(truth)


def test_monthly_revenue_matches(db_url, truth):
    """Each calendar month's revenue matches pandas."""
    got = {str(r["month"])[:7]: r["revenue"] for r in q(db_url, ["revenue"], ["month"]).as_dicts()}
    for m, v in truth.groupby("month")["revenue"].sum().items():
        assert got[m] == pytest.approx(v, rel=1e-9)


def test_return_rate_counts_distinct_returned_orders(db_url, truth, cleaned):
    """Return rate = distinct returned completed orders / completed orders (not return rows)."""
    returned = truth["order_id"].isin(cleaned["returns"]["order_id"]).sum()
    r = q(db_url, ["returned_orders", "orders", "return_rate_pct"]).as_dicts()[0]
    assert r["returned_orders"] == returned and r["return_rate_pct"] == pytest.approx(returned / len(truth) * 100, rel=1e-6)


def test_case_insensitive_filter_gives_same_answer(db_url):
    """Filtering on 'electronics' and 'ELECTRONICS' returns identical results."""
    a = q(db_url, ["revenue"], filters={"category": ["electronics"]}).rows
    b = q(db_url, ["revenue"], filters={"category": ["ELECTRONICS"]}).rows
    assert a == b and a[0][0] > 0


def test_date_window_is_inclusive_on_both_ends(db_url, truth):
    """date_from and date_to include the first and last day."""
    d = truth.assign(order_date=pd.to_datetime(truth["order_date"]))
    sel = d[(d.order_date >= "2026-03-01") & (d.order_date <= "2026-03-31")]
    r = q(db_url, ["orders", "revenue"], date_from="2026-03-01", date_to="2026-03-31").as_dicts()[0]
    assert r["orders"] == len(sel) and r["revenue"] == pytest.approx(sel["revenue"].sum(), rel=1e-9)


def test_filter_that_matches_nothing_returns_zero_not_error(db_url):
    """An impossible filter gives 0 (COALESCEd), not NULL or an error."""
    assert q(db_url, ["revenue", "orders"], filters={"category": ["NoSuchCategory"]}).rows == [[0.0, 0]]


def test_every_metric_runs_on_real_data(db_url):
    """All metrics in the catalogue execute without a database error and return a row."""
    for metric in sl.all_metrics():
        assert q(db_url, [metric]).rows, metric


def test_every_dimension_can_be_grouped_on_real_data(db_url):
    """Every (data set, dimension) combination can be used for GROUP BY."""
    for base in sl.describe_catalog():
        first_metric = base["metrics"][0]["name"]
        for dim in base["dimensions"]:
            assert q(db_url, [first_metric], [dim]).rows, (base["base"], dim)


def test_metric_layer_matches_the_dashboard_kpi_code(engine, db_url):
    """The AI layer and the Streamlit dashboard give the same revenue, orders and return rate (one definition of truth)."""
    import kpis
    from queries import fact_sales_df, returns_df
    sales = fact_sales_df(engine); sales = sales[sales["order_status"] != "Cancelled"]
    k = kpis.executive_kpis(sales, returns_df(engine))
    r = q(db_url, ["revenue", "orders", "profit", "return_rate_pct", "refunds"]).as_dicts()[0]
    assert r["revenue"] == pytest.approx(k["revenue"], rel=1e-9) and r["orders"] == k["orders"]
    assert r["profit"] == pytest.approx(k["profit"], rel=1e-9) and r["return_rate_pct"] == pytest.approx(k["return_rate"], rel=1e-6)
    assert r["refunds"] == pytest.approx(k["refunds"], rel=1e-9)
