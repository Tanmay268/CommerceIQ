"""Agent tools running against the real dev database."""
import pytest

from commerceiq_ai.rag import DocIndex
from commerceiq_ai.tools import Toolbox


@pytest.fixture
def tb(db_url):
    return Toolbox(db_url, docs=DocIndex(llm=None, use_dense=False))


def test_query_metric_returns_a_table(tb):
    """query_metric returns formatted text plus the structured result and the SQL that produced it."""
    out = tb.call("query_metric", {"metrics": ["revenue", "orders"], "group_by": ["category"], "limit": 3})
    assert out.ok and out.sql.startswith("SELECT") and len(out.result.rows) == 3 and "category | revenue | orders" in out.text


def test_empty_result_gives_the_model_a_hint_with_valid_values(tb):
    """If a filter matches nothing the model is shown the valid values so it can retry correctly."""
    out = tb.call("query_metric", {"metrics": ["revenue"], "filters": {"category": ["Gadgets"]}})
    assert out.ok and "HINT" in out.text and "Electronics" in out.text


def test_run_sql_works_for_a_safe_select(tb):
    """The escape-hatch SQL tool runs a normal SELECT."""
    out = tb.call("run_sql", {"sql": "SELECT category, COUNT(*) AS n FROM products GROUP BY 1 ORDER BY 2 DESC"})
    assert out.ok and len(out.result.rows) >= 5


def test_run_sql_rejects_database_errors_gracefully(tb):
    """A SQL typo is reported as a database error (for the model to fix), not a crash."""
    out = tb.call("run_sql", {"sql": "SELECT nonexistent_col FROM orders"})
    assert not out.ok and "Database error" in out.text


def test_search_docs_returns_sources(tb):
    """The documentation tool returns text and remembers which files it came from."""
    out = tb.call("search_docs", {"query": "how is return rate defined"})
    assert out.ok and out.meta["sources"] and "[" in out.text


def test_tool_call_records_elapsed_time(tb):
    """Each tool call is timed (used in the latency metrics)."""
    assert tb.call("run_sql", {"sql": "SELECT 1"}).seconds > 0
