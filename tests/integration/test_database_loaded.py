"""The dev database must hold exactly what the cleaned CSV files contain, and be internally consistent."""
import pandas as pd
import pytest
from sqlalchemy import text

TABLES = ["customers", "products", "orders", "payments", "returns", "marketing_campaigns", "website_sessions"]


def scalar(engine, sql):
    with engine.connect() as c:
        return c.execute(text(sql)).scalar()


@pytest.mark.parametrize("table", TABLES)
def test_row_counts_match_cleaned_csv(engine, cleaned, table):
    """Every table has exactly as many rows as its cleaned CSV (nothing lost or duplicated while loading)."""
    assert scalar(engine, f"SELECT COUNT(*) FROM {table}") == len(cleaned[table])


@pytest.mark.parametrize("table,pk", [("customers", "customer_id"), ("products", "product_id"), ("orders", "order_id"),
                                      ("payments", "payment_id"), ("returns", "return_id"), ("marketing_campaigns", "campaign_id"),
                                      ("website_sessions", "session_id")])
def test_primary_keys_are_unique_and_not_null(engine, table, pk):
    """No table has duplicate or empty primary keys."""
    assert scalar(engine, f"SELECT COUNT(*) - COUNT(DISTINCT {pk}) FROM {table}") == 0
    assert scalar(engine, f"SELECT COUNT(*) FROM {table} WHERE {pk} IS NULL") == 0


@pytest.mark.parametrize("child,col,parent,pcol", [
    ("orders", "customer_id", "customers", "customer_id"), ("orders", "product_id", "products", "product_id"),
    ("payments", "order_id", "orders", "order_id"), ("returns", "order_id", "orders", "order_id"),
    ("website_sessions", "customer_id", "customers", "customer_id"),
    ("customer_rfm", "customer_id", "customers", "customer_id"), ("customer_risk", "customer_id", "customers", "customer_id"),
])
def test_no_orphan_foreign_keys(engine, child, col, parent, pcol):
    """Every reference points at a row that exists (sessions may have a NULL customer = anonymous visitor)."""
    n = scalar(engine, f"SELECT COUNT(*) FROM {child} c LEFT JOIN {parent} p ON p.{pcol} = c.{col} WHERE c.{col} IS NOT NULL AND p.{pcol} IS NULL")
    assert n == 0


def test_business_rule_ranges(engine):
    """Quantities are positive, discounts are 0-1, prices positive and above cost, refunds non-negative."""
    assert scalar(engine, "SELECT COUNT(*) FROM orders WHERE quantity <= 0 OR discount < 0 OR discount > 1") == 0
    assert scalar(engine, "SELECT COUNT(*) FROM products WHERE selling_price <= 0 OR unit_cost < 0") == 0
    assert scalar(engine, "SELECT COUNT(*) FROM returns WHERE refund_amount < 0") == 0


def test_rfm_and_risk_cover_the_expected_customers(engine):
    """RFM exists only for customers with a completed order; risk exists for every customer."""
    assert scalar(engine, "SELECT COUNT(*) FROM customer_risk") == scalar(engine, "SELECT COUNT(*) FROM customers")
    assert scalar(engine, "SELECT COUNT(*) FROM customer_rfm") == scalar(engine, "SELECT COUNT(DISTINCT customer_id) FROM orders WHERE order_status <> 'Cancelled'")


def test_stored_rfm_equals_a_fresh_recomputation(engine):
    """The customer_rfm table is exactly what rfm.compute_rfm produces now (the pipeline is reproducible)."""
    import rfm
    fresh = rfm.compute_rfm(engine).sort_values("customer_id").reset_index(drop=True)
    stored = pd.read_sql("SELECT * FROM customer_rfm ORDER BY customer_id", engine)
    pd.testing.assert_frame_equal(fresh[rfm.COLUMNS], stored[rfm.COLUMNS], check_dtype=False)


def test_stored_risk_equals_a_fresh_recomputation(engine):
    """Same reproducibility check for customer_risk."""
    import churn
    fresh = churn.compute_risk(engine).sort_values("customer_id").reset_index(drop=True)
    stored = pd.read_sql("SELECT customer_id, days_since_last_order, total_orders, risk_tier FROM customer_risk ORDER BY customer_id", engine)
    pd.testing.assert_frame_equal(fresh, stored, check_dtype=False)


def test_all_rfm_segments_are_valid_and_scores_in_range(engine):
    """Stored segments are from the known list and all scores are 1..5."""
    import rfm
    df = pd.read_sql("SELECT * FROM customer_rfm", engine)
    assert set(df["rfm_segment"]) <= set(rfm.SEGMENTS)
    assert df[["r_score", "f_score", "m_score"]].stack().between(1, 5).all()
