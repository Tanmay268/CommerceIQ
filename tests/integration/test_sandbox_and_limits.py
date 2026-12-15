"""Execution-layer safety on the real database: row caps, timeouts, read-only."""
import pytest

from commerceiq_ai import guardrails as g


def test_row_cap_truncates_large_results(db_url):
    """A query returning 4,987 rows is cut to the cap and flagged as truncated."""
    r = g.execute_readonly(db_url, "SELECT order_id FROM orders", max_rows=100)
    assert len(r.rows) == 100 and r.truncated


def test_small_results_are_not_flagged_truncated(db_url):
    """Normal results are returned in full."""
    r = g.execute_readonly(db_url, "SELECT order_id FROM orders LIMIT 10")
    assert len(r.rows) == 10 and not r.truncated


def test_bind_parameters_work(db_url):
    """Named parameters are passed safely to the database."""
    r = g.execute_readonly(db_url, "SELECT COUNT(*) FROM orders WHERE order_status = :s", {"s": "Delivered"})
    assert r.rows[0][0] > 0


def test_decimals_and_dates_come_back_json_friendly(db_url):
    """NUMERIC columns arrive as floats and dates as ISO strings."""
    r = g.execute_readonly(db_url, "SELECT selling_price, MIN(order_date) FROM products, orders GROUP BY 1 LIMIT 1")
    assert isinstance(r.rows[0][0], float) and isinstance(r.rows[0][1], str)


def test_slow_query_is_killed_by_the_timeout(db_url, monkeypatch):
    """A query that runs too long is cancelled by the database (here with a 200 ms limit)."""
    monkeypatch.setattr(g, "STATEMENT_TIMEOUT_MS", 200)
    with pytest.raises(g.GuardrailViolation, match="Database error"):
        g.execute_readonly(db_url, "SELECT COUNT(*) FROM orders a, orders b, orders c")


def test_database_errors_become_guardrail_violations(db_url):
    """A bad column name is reported as a clean, short message."""
    with pytest.raises(g.GuardrailViolation, match="Database error"):
        g.execute_readonly(db_url, "SELECT nope FROM orders")


def test_no_data_was_changed_by_any_of_the_above(db_url):
    """Sanity: the orders table still has its original 4,987 rows after all the attacks and timeouts."""
    assert g.execute_readonly(db_url, "SELECT COUNT(*) FROM orders").rows[0][0] == 4987
