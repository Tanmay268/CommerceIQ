"""CommerceIQ's MCP server: (1) the tool functions directly, (2) the real protocol over stdio."""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from commerceiq_ai import mcp_server as m

ROOT = Path(__file__).resolve().parents[2]


def test_list_metrics_describes_the_catalogue(ai_env):
    """list_metrics returns every data set with its metrics and dimensions."""
    cat = m.list_metrics()
    assert {c["base"] for c in cat} == {"sales", "marketing", "sessions"}


def test_query_metric_tool(ai_env):
    """query_metric returns columns, rows, the data-set name and the SQL used."""
    r = m.query_metric(["revenue"], group_by=["category"], limit=2)
    assert r["row_count"] == 2 and r["data_set"] == "sales" and r["columns"] == ["category", "revenue"]


def test_query_metric_reports_errors_as_data_not_exceptions(ai_env):
    """A wrong request returns {'error': ...} so the client's model can fix it."""
    assert "Unknown metric" in m.query_metric(["bogus"])["error"]


@pytest.mark.parametrize("sql,fragment", [("DROP TABLE orders", "SELECT"), ("SELECT customer_name FROM customers", "personally"),
                                          ("SELECT * FROM pg_user", "forbidden"), ("SELECT 1; SELECT 2", "Exactly one")])
def test_run_sql_tool_rejects_dangerous_sql(ai_env, sql, fragment):
    """The MCP run_sql tool applies the same guardrails as the in-app agent."""
    assert fragment in m.run_sql(sql)["error"]


def test_run_sql_tool_happy_path(ai_env):
    """A normal SELECT works and reports its row count."""
    r = m.run_sql("SELECT COUNT(*) AS n FROM orders")
    assert r["rows"] == [[4987]] and not r["truncated"]


def test_describe_schema_lists_tables_and_flags_pii(ai_env):
    """The schema text mentions the tables and that customer_name is blocked."""
    s = m.describe_schema()
    assert "orders(" in s and "customer_name is PII" in s


def test_detect_anomalies_tool_returns_a_list(ai_env):
    """On clean data the tool returns an empty list (not an error)."""
    assert m.detect_anomalies() == []


def test_metric_definitions_resource_is_readable():
    """The metric-definition document is exposed as a resource."""
    assert "revenue" in m.metric_definitions().lower()


def test_real_protocol_round_trip(db_url):
    """Start the server as a subprocess, speak the actual MCP protocol, list tools and call two of them."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        env = {**os.environ, "AI_DATABASE_URL": db_url, "PYTHONPATH": str(ROOT)}
        params = StdioServerParameters(command=sys.executable, args=["-m", "commerceiq_ai.mcp_server"], env=env, cwd=str(ROOT))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                ok = await s.call_tool("query_metric", {"metrics": ["orders"]})
                bad = await s.call_tool("run_sql", {"sql": "DELETE FROM orders"})
                return names, json.loads(ok.content[0].text), json.loads(bad.content[0].text)

    names, ok, bad = asyncio.run(asyncio.wait_for(go(), 90))
    assert names == {"list_metrics", "query_metric", "run_sql", "describe_schema", "search_docs", "detect_anomalies"}
    assert ok["rows"] == [[4678]] and "error" in bad
