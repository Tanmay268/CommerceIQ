"""Governed metrics: compile a structured request into SQL. The LLM picks *what* to ask for
(metrics, dimensions, filters); this module owns *how* it is computed, so definitions can't drift
and a small model can't mis-write a join (the classic fan-out bug that inflates revenue)."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .guardrails import QueryResult, execute_readonly

_CATALOG = yaml.safe_load((Path(__file__).parent / "metrics.yml").read_text(encoding="utf-8"))["bases"]
DEFAULT_LIMIT, MAX_LIMIT = 50, 500
_TIME_DIMS = {"date", "week", "month", "start_month"}


class MetricError(Exception):
    """Message is shown to the model so it can correct its request."""


@dataclass
class Compiled:
    sql: str
    params: dict
    base: str
    metrics: list
    group_by: list
    limit: int = DEFAULT_LIMIT


def _expand(base: dict, name: str, seen=()) -> str:
    if name in seen:
        raise MetricError(f"circular metric definition: {name}")
    expr = base["metrics"][name]["sql"]
    return re.sub(r"\{(\w+)\}", lambda m: _expand(base, m.group(1), seen + (name,)), expr)


def all_metrics() -> dict:
    return {m: base_name for base_name, b in _CATALOG.items() for m in b["metrics"]}


def all_dimensions() -> dict:
    out = {}
    for base_name, b in _CATALOG.items():
        for d in b["dimensions"]:
            out.setdefault(d, []).append(base_name)
    return out


def catalog_for_prompt() -> str:
    """Compact catalogue for the system prompt."""
    lines = []
    for bn, b in _CATALOG.items():
        lines.append(f"[{bn}] {b['description']}")
        lines.append("  dimensions: " + ", ".join(b["dimensions"]))
        for m, spec in b["metrics"].items():
            lines.append(f"  - {m} ({spec['unit']}): {spec['description']}")
    return "\n".join(lines)


def describe_catalog() -> list:
    """Structured form for MCP / UI."""
    return [{"base": bn, "description": b["description"], "dimensions": list(b["dimensions"]),
             "metrics": [{"name": m, "unit": s["unit"], "description": s["description"]} for m, s in b["metrics"].items()]}
            for bn, b in _CATALOG.items()]


def compile_metric_query(metrics: list, group_by: list | None = None, filters: dict | None = None,
                         date_from: str | None = None, date_to: str | None = None,
                         order_by: str | None = None, descending: bool = True, limit: int | None = None,
                         max_limit: int = MAX_LIMIT) -> Compiled:
    if not isinstance(group_by or [], (list, tuple)) or not isinstance(filters or {}, dict):
        raise MetricError("group_by must be a list of dimension names and filters an object of dimension -> values")
    group_by = list(group_by or [])
    filters = dict(filters or {})
    if isinstance(metrics, str):
        metrics = [metrics]
    if not metrics:
        raise MetricError("Provide at least one metric. Available: " + ", ".join(sorted(all_metrics())))
    index = all_metrics()
    unknown = [m for m in metrics if m not in index]
    if unknown:
        raise MetricError(f"Unknown metric(s) {unknown}. Available: {', '.join(sorted(index))}")
    bases = {index[m] for m in metrics}
    if len(bases) > 1:
        raise MetricError("Metrics come from different data sets and cannot be combined in one query: "
                          + "; ".join(f"{m} is in '{index[m]}'" for m in metrics) + ". Make one query per data set.")
    base_name = bases.pop()
    base = _CATALOG[base_name]

    for d in group_by + list(filters):
        if d not in base["dimensions"]:
            raise MetricError(f"'{d}' is not a dimension of the '{base_name}' data set. Valid dimensions: {', '.join(base['dimensions'])}")
    if len(group_by) > 3:
        raise MetricError("At most 3 group_by dimensions.")

    params, where = {}, []
    for i, (dim, vals) in enumerate(filters.items()):
        vals = vals if isinstance(vals, list) else [vals]
        if not vals:
            continue
        names = []
        for j, v in enumerate(vals):
            key = f"f{i}_{j}"
            params[key] = v if not isinstance(v, bool) else v
            names.append(f":{key}")
        col = base["dimensions"][dim]
        if dim in _TIME_DIMS:
            where.append(f"{col}::date IN ({', '.join(f'CAST({n} AS date)' for n in names)})")
        else:
            where.append(f"LOWER({col}::text) IN ({', '.join(f'LOWER({n})' for n in names)})")

    for label, val, op in (("date_from", date_from, ">="), ("date_to", date_to, "<=")):
        if val:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(val)):
                raise MetricError(f"{label} must be YYYY-MM-DD, got '{val}'.")
            params[label] = val
    if "date_range_columns" in base:                      # campaigns: overlap with the window
        s, e = base["date_range_columns"]
        if date_from:
            where.append(f"COALESCE({e}, {s}) >= CAST(:date_from AS date)")
        if date_to:
            where.append(f"{s} <= CAST(:date_to AS date)")
    else:
        col = base["date_column"]
        if date_from:
            where.append(f"{col} >= CAST(:date_from AS date)")
        if date_to:
            where.append(f"{col} <= CAST(:date_to AS date)")

    select = [f"{base['dimensions'][d]} AS {d}" for d in group_by]
    select += [f"{_expand(base, m)} AS {m}" for m in metrics]
    valid_order = set(group_by) | set(metrics)
    if order_by and order_by not in valid_order:
        raise MetricError(f"order_by must be one of {sorted(valid_order)}")
    if not order_by:
        time_dim = next((d for d in group_by if d in _TIME_DIMS), None)
        order_by, descending = (time_dim, False) if time_dim else (metrics[0], True)
    try:
        limit = max(1, min(int(limit or DEFAULT_LIMIT), max_limit))
    except (TypeError, ValueError):
        raise MetricError("limit must be an integer")

    sql = f"SELECT {', '.join(select)}\nFROM (\n{base['sql'].strip()}\n) f"
    if where:
        sql += "\nWHERE " + " AND ".join(where)
    if group_by:
        sql += "\nGROUP BY " + ", ".join(str(i + 1) for i in range(len(group_by)))
    sql += f"\nORDER BY {order_by} {'DESC' if descending else 'ASC'} NULLS LAST"
    sql += f"\nLIMIT {limit}"
    return Compiled(sql, params, base_name, list(metrics), group_by, limit)


def run_metric_query(url: str, c: Compiled) -> QueryResult:
    """Execute a compiled query, reporting honestly when LIMIT cut rows off (one extra row is fetched to find out)."""
    probe = c.sql.rsplit("LIMIT", 1)[0] + f"LIMIT {c.limit + 1}"
    res = execute_readonly(url, probe, c.params, max_rows=c.limit)
    res.sql = c.sql
    return res


def base_of_dimension(dim: str, prefer: str | None = None) -> str:
    bases = all_dimensions().get(dim)
    if not bases:
        raise MetricError(f"Unknown dimension '{dim}'. Valid: {', '.join(sorted(all_dimensions()))}")
    return prefer if prefer in bases else bases[0]


def distinct_values_sql(base_name: str, dim: str, limit: int = 40) -> str:
    base = _CATALOG[base_name]
    col = base["dimensions"][dim]
    return f"SELECT DISTINCT {col}::text AS value FROM (\n{base['sql'].strip()}\n) f WHERE {col} IS NOT NULL ORDER BY 1 LIMIT {int(limit)}"


# dimensions whose values are short, stable categories worth listing in the prompt
ENUM_DIMENSIONS = {"sales": ["category", "payment_method", "order_status", "membership_tier", "gender", "rfm_segment", "risk_tier", "state"],
                   "marketing": ["channel"], "sessions": ["channel", "device"]}
