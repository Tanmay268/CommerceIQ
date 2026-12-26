"""The agent's tools. Each returns (text for the model, structured payload for UI/evals)."""

import json
import re
import time
from dataclasses import dataclass, field

from . import semantic_layer as sl
from .guardrails import GuardrailViolation, QueryResult, execute_readonly, neutralize_cell, safe_label, wrap_untrusted

MAX_ROWS_TO_MODEL = 25

TOOL_SCHEMAS = {
    "query_metric": {
        "type": "function",
        "function": {
            "name": "query_metric",
            "description": "Query governed business metrics (preferred). Metrics of the same data set can be combined and grouped by dimensions. SQL is generated with the official definitions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metrics": {"type": "array", "items": {"type": "string"}, "description": "Metric names, e.g. [\"revenue\", \"orders\"]"},
                    "group_by": {"type": "array", "items": {"type": "string"}, "description": "ONLY for breakdowns/rankings/trends; omit for a single overall number. e.g. [\"category\"] or [\"month\"]"},
                    "filters": {"type": "object", "description": "dimension -> list of allowed values, e.g. {\"category\": [\"Electronics\"]}"},
                    "date_from": {"type": "string", "description": "YYYY-MM-DD inclusive; omit unless the user named a period"},
                    "date_to": {"type": "string", "description": "YYYY-MM-DD inclusive"},
                    "order_by": {"type": "string"},
                    "descending": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
                "required": ["metrics"],
            },
        },
    },
    "run_sql": {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": "Run one read-only PostgreSQL SELECT. Use only if query_metric cannot express the question.",
            "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
        },
    },
    "search_docs": {
        "type": "function",
        "function": {
            "name": "search_docs",
            "description": "Search project documentation (metric definitions, decisions, validation reports, SQL query notes). Use for 'how is X defined / why' questions.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        },
    },
}


def _fmt(v):
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) < 1e15 else str(v)
    return "n/a" if v is None else str(v)


def table_text(res: QueryResult, total_note: bool = True) -> str:
    if not res.rows:
        return "(0 rows)"
    lines = [" | ".join(res.columns)]
    for r in res.rows[:MAX_ROWS_TO_MODEL]:
        lines.append(" | ".join(_fmt(neutralize_cell(v)) for v in r))
    n = len(res.rows)
    if total_note:
        lines.append(f"({n} rows{', showing first %d' % MAX_ROWS_TO_MODEL if n > MAX_ROWS_TO_MODEL else ''}{'; result truncated at row cap' if res.truncated else ''})")
    return "\n".join(lines)


@dataclass
class ToolOutcome:
    text: str
    ok: bool
    tool: str
    args: dict
    result: QueryResult | None = None
    sql: str | None = None
    meta: dict = field(default_factory=dict)
    seconds: float = 0.0


class Toolbox:
    def __init__(self, db_url: str, docs=None, enabled: tuple = ("query_metric", "run_sql", "search_docs")):
        self.db_url, self.docs, self.enabled = db_url, docs, enabled
        if docs is None and "search_docs" in enabled:
            self.enabled = tuple(t for t in enabled if t != "search_docs")

    def schemas(self) -> list:
        return [TOOL_SCHEMAS[t] for t in self.enabled]

    def call(self, name: str, args: dict) -> ToolOutcome:
        t0 = time.perf_counter()
        try:
            if name not in self.enabled:
                raise GuardrailViolation(f"Unknown tool '{name}'. Available: {', '.join(self.enabled)}")
            if not isinstance(args, dict):
                raise GuardrailViolation("Tool arguments must be a JSON object.")
            out = getattr(self, f"_{name}")(args)
        except (GuardrailViolation, sl.MetricError) as e:
            out = ToolOutcome(f"ERROR: {e}", False, name, args)
        except TypeError as e:
            out = ToolOutcome(f"ERROR: bad arguments ({e})", False, name, args)
        out.seconds = time.perf_counter() - t0
        return out

    # ---- tools -----------------------------------------------------------------
    def _query_metric(self, a: dict) -> ToolOutcome:
        metrics = a.get("metrics") or a.get("metric") or []
        c = sl.compile_metric_query(
            metrics, a.get("group_by") or a.get("dimensions"), a.get("filters"), a.get("date_from"), a.get("date_to"),
            a.get("order_by"), a.get("descending", True), a.get("limit"))
        res = sl.run_metric_query(self.db_url, c)
        text = table_text(res)
        if not res.rows or (len(res.rows) == 1 and all(v in (0, None) for v in res.rows[0][len(c.group_by):])):
            text += "\n" + self._filter_hint(c, a)
        return ToolOutcome(text, True, "query_metric", a, res, c.sql,
                           {"base": c.base, "metrics": c.metrics, "group_by": c.group_by, "params": c.params})

    def _filter_hint(self, c, a) -> str:
        hints = []
        for dim in (a.get("filters") or {}):
            try:
                r = execute_readonly(self.db_url, sl.distinct_values_sql(c.base, dim, 30))
                hints.append(f"valid values for '{dim}': {', '.join(safe_label(x[0]) for x in r.rows)}")
            except Exception:
                pass
        return "HINT: no data matched. " + ("; ".join(hints) if hints else "Check date range and filters.")

    def _run_sql(self, a: dict) -> ToolOutcome:
        res = execute_readonly(self.db_url, a.get("sql", ""))
        return ToolOutcome(table_text(res), True, "run_sql", a, res, res.sql)

    def _search_docs(self, a: dict) -> ToolOutcome:
        q = a.get("query", "")
        hits = self.docs.search(q, k=3)
        body = "\n\n".join(f"[{c.source} > {c.heading}]\n{c.text[:900]}" for c, _ in hits) or "(no matching documentation)"
        return ToolOutcome(body, True, "search_docs", a, None, None, {"sources": [c.source for c, _ in hits]})

    def wrapped(self, outcome: ToolOutcome) -> str:
        return wrap_untrusted(outcome.tool, outcome.text)
