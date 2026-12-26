"""Regression tests for problems that once existed: silently truncated results, customer names readable through
whole-row SQL, a documented database role that did not block names, and a deploy that never computed segments."""
import re
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from commerceiq_ai import anomaly as an
from commerceiq_ai import guardrails as g
from commerceiq_ai.tools import Toolbox

ROOT = Path(__file__).resolve().parents[2]


def test_segment_series_keep_every_week(db_url):
    """Week x state is more than 500 rows; the anomaly scan must still see all of them, including the latest weeks."""
    weeks = an._complete_weeks(db_url, "sales")
    by_state = an._series(db_url, "sales", ["orders"], "state")["orders"]
    total = an._series(db_url, "sales", ["orders"])["orders"]
    assert (by_state.sum(axis=1) == total).all(), "segment series do not add up to the total"
    assert by_state.loc[weeks[-1]].sum() > 0


@pytest.mark.parametrize("limit,truncated", [(3, True), (6, False), (20, False)])
def test_cut_off_metric_results_say_so(db_url, limit, truncated):
    """There are 6 categories: asking for 3 must be reported as truncated, asking for 6 or more must not."""
    out = Toolbox(db_url).call("query_metric", {"metrics": ["revenue"], "group_by": ["category"], "limit": limit})
    assert out.ok and out.result.truncated is truncated and len(out.result.rows) == min(limit, 6)
    assert ("truncated" in out.text) is truncated


WHOLE_ROW = [
    "SELECT c FROM customers c", "SELECT c::text FROM customers c", "SELECT CAST(customers AS text) FROM customers",
    "SELECT json_agg(c) FROM customers c", "SELECT a FROM customers AS t(i, a)", "SELECT b FROM customers AS b",
    "SELECT t FROM (SELECT 1) d, customers t", "SELECT (c).* FROM customers c",
    "SELECT x FROM (SELECT c AS x FROM customers c) z", "SELECT max(c::text) FROM customers c",
    "WITH w AS (SELECT c FROM customers c) SELECT w FROM w", "SELECT (SELECT c::text FROM customers c LIMIT 1) FROM orders",
    "SELECT c::text FROM orders o JOIN customers c USING (customer_id)", 'SELECT "c" FROM "customers" AS "c"',
    "SELECT c FROM ONLY customers c", "SELECT string_agg(c::text, ',') FROM customers c",
    "WITH customers AS (SELECT c FROM customers c) SELECT * FROM customers",
]


@pytest.mark.parametrize("sql", WHOLE_ROW)
def test_no_query_shape_returns_a_customer_name(db_url, sql):
    """Whole-row references, casts and column aliasing must be rejected or come back without any name."""
    names = pd.read_sql("SELECT customer_name FROM customers", create_engine(db_url))["customer_name"]
    try:
        res = g.execute_readonly(db_url, sql, max_rows=5000)
    except g.GuardrailViolation:
        return
    body = str(res.rows)
    assert "customer_name" not in body
    assert not [n for n in names if n in body][:3]


def test_documented_readonly_role_cannot_read_names(scratch_db):
    """Run the SQL recipe from docs/ai_architecture.md and check the resulting role really is blocked."""
    doc = (ROOT / "docs" / "ai_architecture.md").read_text(encoding="utf-8")
    recipe = re.search(r"```sql\s*(.*?)```", doc[doc.index("Database privilege"):], re.S).group(1)
    recipe = re.sub(r"--[^\n]*", "", recipe).replace("commerceiq_ro", "probe_ro_test").replace("DATABASE commerceiq ", "DATABASE commerceiq_pytest_scratch ")
    eng = create_engine(scratch_db, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        try:
            for stmt in filter(str.strip, recipe.split(";")):
                c.exec_driver_sql(stmt)
            c.exec_driver_sql("SET ROLE probe_ro_test")
            assert c.execute(text("SELECT COUNT(customer_id) FROM customers")).scalar() > 0
            assert c.execute(text("SELECT COUNT(*) FROM orders")).scalar() > 0
            for leak in ("SELECT customer_name FROM customers", "SELECT c::text FROM customers c"):
                with pytest.raises(Exception, match="permission denied"):
                    c.execute(text(leak))
        finally:
            c.exec_driver_sql("RESET ROLE")
            c.exec_driver_sql("DROP OWNED BY probe_ro_test")
            c.exec_driver_sql("DROP ROLE probe_ro_test")
    eng.dispose()


def test_deploy_bootstrap_loads_data_and_computes_segments(empty_db, monkeypatch):
    """A brand-new database gets the data AND customer segments / risk tiers; running again changes nothing."""
    import bootstrap
    eng = create_engine(empty_db)
    monkeypatch.setattr(bootstrap, "get_engine", lambda: eng)
    for module in ("load_to_db", "rfm", "churn"):
        monkeypatch.setattr(f"{module}.get_engine", lambda: eng)
    count = lambda t: pd.read_sql(f"SELECT COUNT(*) AS n FROM {t}", eng)["n"][0]
    bootstrap.main()
    first = {t: count(t) for t in ("orders", "customer_rfm", "customer_risk")}
    assert min(first.values()) > 0
    bootstrap.main()
    assert {t: count(t) for t in first} == first
    with eng.begin() as c:                      # an existing deployment: data present, segments never computed
        c.execute(text("DELETE FROM customer_rfm"))
        c.execute(text("DELETE FROM customer_risk"))
    bootstrap.main()
    assert {t: count(t) for t in first} == first
    eng.dispose()
