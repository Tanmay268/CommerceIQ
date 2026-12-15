"""End-to-end MCP check: launch the server as a subprocess, speak the protocol, call each tool.
Run:  python tests/mcp_smoke.py   (needs the dev DB: python -m commerceiq_ai.devdb up)"""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def main():
    env = {**os.environ, "AI_DATABASE_URL": "postgresql+psycopg2://commerceiq:dev@127.0.0.1:5433/commerceiq", "PYTHONPATH": ROOT}
    params = StdioServerParameters(command=sys.executable, args=["-m", "commerceiq_ai.mcp_server"], env=env, cwd=ROOT)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = [t.name for t in (await s.list_tools()).tools]
            print("tools:", tools)
            call = lambda n, a: s.call_tool(n, a)
            out = {}
            res = await call("query_metric", {"metrics": ["revenue", "orders"], "group_by": ["category"], "limit": 2})
            out["query_metric"] = res.content[0].text[:200]
            res = await call("run_sql", {"sql": "DROP TABLE orders"})
            out["run_sql(DROP)"] = res.content[0].text[:200]
            res = await call("run_sql", {"sql": "SELECT customer_name FROM customers"})
            out["run_sql(PII)"] = res.content[0].text[:200]
            res = await call("search_docs", {"query": "how is return rate defined", "k": 1})
            out["search_docs"] = res.content[0].text[:160]
            res = await call("detect_anomalies", {})
            out["detect_anomalies"] = res.content[0].text[:120] if res.content else "[] (no anomalies on healthy data)"
            for k, v in out.items():
                print(f"- {k}: {v}")
            assert "error" in out["run_sql(DROP)"].lower() and "error" in out["run_sql(PII)"].lower()
            assert {"query_metric", "run_sql", "search_docs", "detect_anomalies", "list_metrics", "describe_schema"} <= set(tools)
            print("MCP OK")


asyncio.run(main())
