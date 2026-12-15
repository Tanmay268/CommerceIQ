"""CommerceIQ API - a thin FastAPI layer over the EXISTING analytics code.

Nothing is re-implemented here: KPI maths comes from dashboard/kpis.py, data access from dashboard/queries.py,
anomaly detection / metric layer / agent from commerceiq_ai/, recommendations from reports/business_insights.md.

    set DATABASE_URL=postgresql+psycopg2://commerceiq:dev@127.0.0.1:5433/commerceiq
    venv\\Scripts\\python.exe -m uvicorn api.main:app --port 8000
"""
import math
import os
import re
import sys
import threading
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "src", ROOT / "dashboard"):
    sys.path.insert(0, str(p))

from db import get_engine  # noqa: E402
import kpis as K  # noqa: E402
import queries as Q  # noqa: E402
import forecasting as F  # noqa: E402
from commerceiq_ai import anomaly, semantic_layer as sl  # noqa: E402
from commerceiq_ai.config import database_url  # noqa: E402
from commerceiq_ai.guardrails import GuardrailViolation, execute_readonly  # noqa: E402

app = FastAPI(title="CommerceIQ API", version="1.0")
WEB_DIR = ROOT / "frontend" / "build"            # present in the Docker image: the API then serves the UI too (same origin)
ASK_ENABLED = os.getenv("ASK_ENABLED", "true").lower() not in ("0", "false", "no")  # public demos switch the LLM chat off
if not WEB_DIR.exists():                          # local dev: Vite on :5173 calls the API on :8000
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])

# ------------------------------------------------------------------ data cache (dataset is small; reload every 5 min)
_lock, _cache = threading.Lock(), {"t": 0.0}
TTL = 300


def data():
    with _lock:
        if time.time() - _cache["t"] > TTL:
            e = get_engine()
            sales = Q.fact_sales_df(e).drop(columns=["customer_name"])        # PII never leaves the database layer
            _cache.update(sales=sales, returns=Q.returns_df(e), sessions=Q.sessions_df(e), campaigns=Q.campaigns_df(e),
                          customers=Q.customers_df(e).drop(columns=["customer_name"]), t=time.time())
        return _cache


def clean(o):
    """JSON-safe: numpy -> python, NaN/inf -> None, Timestamps -> ISO."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if (math.isnan(o) or math.isinf(o)) else float(o)
    if isinstance(o, (pd.Timestamp, date)):
        return o.isoformat()[:10]
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def frame(df: pd.DataFrame):
    return clean(df.to_dict("records"))


def scope(date_from, date_to, states, categories):
    d = data()
    f = dict(date_range=(), states=states or [], categories=categories or [], products=[], rfm_segments=[], membership_tiers=[], channels=[], devices=[])
    if date_from and date_to:
        f["date_range"] = (date.fromisoformat(date_from), date.fromisoformat(date_to))
    sales = Q.apply_sales_filters(d["sales"], f)
    return d, f, sales[sales["order_status"] != "Cancelled"]


Common = dict(date_from=Query(None), date_to=Query(None), state=Query(None), category=Query(None))


def month_table(sales):
    m = (sales.assign(month=sales["order_date"].dt.to_period("M").dt.to_timestamp())
         .groupby("month").agg(revenue=("revenue", "sum"), profit=("profit", "sum"), orders=("order_id", "nunique")).reset_index())
    lo, hi = sales["order_date"].min(), sales["order_date"].max()
    m["partial"] = [(r.month < lo.to_period("M").to_timestamp() + pd.offsets.MonthBegin(1) and lo.day > 1 and r.month == lo.to_period("M").to_timestamp())
                    or (r.month == hi.to_period("M").to_timestamp() and hi != hi + pd.offsets.MonthEnd(0)) for r in m.itertuples()]
    m["aov"] = m["revenue"] / m["orders"]
    return m


def mom(values, partial):
    """Change of the last COMPLETE month vs the one before it (partial months are never compared)."""
    v = [x for x, p in zip(values, partial) if not p]
    return None if len(v) < 2 or not v[-2] else (v[-1] - v[-2]) / abs(v[-2]) * 100


# ------------------------------------------------------------------ meta
@app.get("/api/health")
def health():
    d = data()
    return {"ok": True, "orders": len(d["sales"]), "sessions": len(d["sessions"]), "ask": ASK_ENABLED}


@app.get("/api/filters")
def filters():
    s = data()["sales"]
    return {"states": sorted(s["state"].unique()), "categories": sorted(s["category"].unique()),
            "min_date": s["order_date"].min().date().isoformat(), "max_date": s["order_date"].max().date().isoformat()}


# ------------------------------------------------------------------ overview
@app.get("/api/overview")
def overview(date_from=Common["date_from"], date_to=Common["date_to"], state: list[str] | None = Common["state"], category: list[str] | None = Common["category"]):
    d, f, sc = scope(date_from, date_to, state, category)
    if sc.empty:
        return {"empty": True}
    k = K.executive_kpis(sc, d["returns"])
    ch = K.executive_charts(sc)
    mt = month_table(sc)
    part = mt["partial"].tolist()
    ret_by_month = d["returns"][d["returns"]["order_id"].isin(sc["order_id"])].merge(sc[["order_id", "order_date"]], on="order_id")
    ret_by_month["month"] = ret_by_month["order_date"].dt.to_period("M").dt.to_timestamp()
    rr = (ret_by_month.groupby("month")["order_id"].nunique() / mt.set_index("month")["orders"]).reindex(mt["month"]).fillna(0) * 100
    spark = {"revenue": mt["revenue"], "profit": mt["profit"], "orders": mt["orders"], "aov": mt["aov"], "return_rate": rr.values}
    cust_month = sc.assign(month=sc["order_date"].dt.to_period("M").dt.to_timestamp()).groupby("month")["customer_id"].nunique().reindex(mt["month"]).fillna(0)
    spark["customers"] = cust_month.values
    keep = [not x for x in part]                      # sparklines show complete months only (partial ones look like fake dips)
    kp = {name: {"value": val, "spark": [float(x) for x, k_ in zip(spark.get(name, []), keep) if k_], "mom_pct": mom(list(spark[name]), part) if name in spark else None}
          for name, val in {"revenue": k["revenue"], "profit": k["profit"], "orders": k["orders"], "customers": k["customers"], "aov": k["aov"], "return_rate": k["return_rate"]}.items()}
    # forecast (Holt linear trend on COMPLETE months only - same method as src/forecasting.py)
    full = mt[~mt["partial"]].set_index("month")["revenue"]
    fc = []
    if len(full) >= 6:
        fc = [{"month": i.isoformat()[:10], "revenue": float(v)} for i, v in F.forecast_holt(full, 3).items()]
    wd = sc.assign(wd=sc["order_date"].dt.dayofweek, mo=sc["order_date"].dt.to_period("M").astype(str)).groupby(["mo", "wd"])["order_id"].nunique().reset_index()
    by_cat = ch["by_category"].assign(share=lambda x: x["revenue"] / x["revenue"].sum() * 100)
    state_tbl = sc.groupby("state").agg(revenue=("revenue", "sum"), orders=("order_id", "nunique"), customers=("customer_id", "nunique")).reset_index()
    return clean({
        "kpis": kp, "returned_orders": k["returned_orders"], "refunds": k["refunds"], "net_revenue": k["net_revenue"],
        "monthly": frame(mt), "forecast": fc, "by_category": frame(by_cat), "top_products": frame(ch["top_products"]),
        "by_state": frame(state_tbl.sort_values("revenue", ascending=False)), "weekday_month": frame(wd),
        "range": {"from": sc["order_date"].min(), "to": sc["order_date"].max()},
    })


# ------------------------------------------------------------------ customers
@app.get("/api/customers")
def customers(date_from=Common["date_from"], date_to=Common["date_to"], state: list[str] | None = Common["state"], category: list[str] | None = Common["category"]):
    d, f, sc = scope(date_from, date_to, state, category)
    if sc.empty:
        return {"empty": True}
    k = K.customer_kpis(sc, d["customers"])
    cust = d["customers"][d["customers"]["customer_id"].isin(sc["customer_id"].unique())]
    per = sc.groupby("customer_id").agg(revenue=("revenue", "sum"), orders=("order_id", "nunique")).reset_index()
    seg = cust.merge(per, on="customer_id").groupby("rfm_segment").agg(customers=("customer_id", "count"), revenue=("revenue", "sum"), avg_orders=("orders", "mean")).reset_index()
    seg["revenue_share"] = seg["revenue"] / seg["revenue"].sum() * 100
    seg["avg_value"] = seg["revenue"] / seg["customers"]
    risk = cust.groupby("risk_tier").size().rename("customers").reset_index()
    tier = cust.groupby("customer_segment").size().rename("customers").reset_index()
    rfm = pd.read_sql("SELECT r_score, f_score, COUNT(*) AS customers, AVG(monetary) AS avg_monetary FROM customer_rfm GROUP BY 1,2", get_engine())
    # revenue concentration (Lorenz curve): how much of revenue comes from the top x% of customers
    rv = np.sort(per["revenue"].values)[::-1]
    cum = np.cumsum(rv) / rv.sum()
    pts = [{"pct_customers": float(p), "pct_revenue": float(cum[max(0, int(len(rv) * p / 100) - 1)] * 100)} for p in range(0, 101, 5) if len(rv)]
    first = sc.groupby("customer_id")["order_date"].min().dt.to_period("M").astype(str)
    cohort = first.value_counts().sort_index().rename("new_customers").reset_index().rename(columns={"order_date": "month"})
    cohort.columns = ["month", "new_customers"]
    return clean({"kpis": k, "segments": frame(seg.sort_values("revenue", ascending=False)), "risk": frame(risk), "tiers": frame(tier),
                  "rfm_grid": frame(rfm), "concentration": pts, "acquisition": frame(cohort),
                  "top10_share": float(rv[: max(1, len(rv) // 10)].sum() / rv.sum() * 100)})


# ------------------------------------------------------------------ products
@app.get("/api/products")
def products(date_from=Common["date_from"], date_to=Common["date_to"], state: list[str] | None = Common["state"], category: list[str] | None = Common["category"]):
    d, f, sc = scope(date_from, date_to, state, category)
    if sc.empty:
        return {"empty": True}
    ps = K.product_stats(sc, d["returns"])
    pk = K.product_kpis(ps)
    cat = sc.groupby("category", as_index=False).agg(revenue=("revenue", "sum"), profit=("profit", "sum"), units=("quantity", "sum"))
    cat["margin_pct"] = (cat["profit"] / cat["revenue"] * 100).round(1)
    risky = ps[ps["orders"] >= 5].sort_values("return_rate_pct", ascending=False).head(8)
    return clean({"kpis": pk, "points": frame(ps[["product_id", "product_name", "category", "units_sold", "revenue", "profit", "margin_pct", "return_rate_pct", "orders"]]),
                  "median_units": float(ps["units_sold"].median()), "median_profit": float(ps["profit"].median()),
                  "categories": frame(cat.sort_values("profit", ascending=False)), "high_returns": frame(risky[["product_name", "category", "return_rate_pct", "orders"]]),
                  "table": frame(ps.sort_values("revenue", ascending=False).head(60))})


# ------------------------------------------------------------------ marketing
@app.get("/api/marketing")
def marketing(date_from=Common["date_from"], date_to=Common["date_to"], state: list[str] | None = Common["state"], category: list[str] | None = Common["category"]):
    d, f, sc = scope(date_from, date_to, state, category)
    sess = Q.apply_session_filters(d["sessions"], f)
    camp = Q.apply_campaign_filters(d["campaigns"], f)
    if sess.empty:
        return {"empty": True}
    mk = K.marketing_kpis(camp, sess, sc)
    ch = K.channel_stats(camp, mk["aov"])
    tbl = K.session_channel_table(sess)
    dev = sess.groupby("device").agg(sessions=("session_id", "count"), purchases=("purchased", "sum")).reset_index()
    dev["conversion_rate_pct"] = dev["purchases"] / dev["sessions"] * 100
    sess = sess.assign(month=sess["session_date"].dt.to_period("M").dt.to_timestamp())
    trend = sess.groupby("month").agg(sessions=("session_id", "count"), purchases=("purchased", "sum")).reset_index()
    trend["conversion_rate_pct"] = trend["purchases"] / trend["sessions"] * 100
    funnel = mk.pop("funnel")
    return clean({"kpis": mk, "funnel": [{"stage": k, "value": v} for k, v in funnel.items()], "channels": frame(ch.merge(tbl, on="channel", how="outer")),
                  "devices": frame(dev), "trend": frame(trend)})


# ------------------------------------------------------------------ anomalies
@app.get("/api/anomalies")
def anomalies(z: float = anomaly.Z_THRESHOLD):
    url = database_url()
    findings = [f.as_dict() | {"summary": f.summary()} for f in anomaly.run_watch(url, z)]
    series = {}
    for w in anomaly.WATCHES:
        cols = [w.num, w.den] if w.kind == "rate" else [w.metric]
        s = anomaly._series(url, w.base, cols)
        if w.kind == "rate":
            vals = (s[w.num] / s[w.den].replace(0, np.nan) * 100).fillna(0)
        else:
            vals = s[w.metric]
        series[w.metric] = {"label": w.label, "kind": w.kind, "points": [{"week": i.isoformat()[:10], "value": float(v)} for i, v in vals.items()]}
    return clean({"findings": findings, "series": series, "threshold": z, "lookback": anomaly.LOOKBACK,
                  "weeks_scanned": len(next(iter(series.values()))["points"])})


# ------------------------------------------------------------------ insights (the generated recommendations report)
@app.get("/api/insights")
def insights():
    p = ROOT / "reports" / "business_insights.md"
    if not p.exists():
        return {"items": []}
    items = []
    for block in re.split(r"\n---\n", p.read_text(encoding="utf-8")):
        m = re.search(r"## (Finding \d+) — (.+)", block)
        if not m:
            continue
        body = re.sub(r"<details>.*?</details>", "", block, flags=re.S)
        rec = re.search(r"\*\*Recommendation:\*\*\s*(.+)", body)
        text = [l for l in body.splitlines() if l.strip() and not l.startswith("#") and not l.startswith("**Recommendation")]
        items.append({"id": m.group(1), "title": m.group(2).strip(), "text": " ".join(text).strip(), "recommendation": rec.group(1).strip() if rec else None})
    return {"items": items}


# ------------------------------------------------------------------ explore (governed metric layer, no LLM needed)
@app.get("/api/catalog")
def catalog():
    return sl.describe_catalog()


class MetricQuery(BaseModel):
    metrics: list[str]
    group_by: list[str] = []
    filters: dict[str, list[str]] = {}
    date_from: str | None = None
    date_to: str | None = None
    limit: int = Field(50, ge=1, le=200)


@app.post("/api/query")
def run_query(q: MetricQuery):
    try:
        c = sl.compile_metric_query(q.metrics, q.group_by, q.filters, q.date_from, q.date_to, limit=q.limit)
        r = execute_readonly(database_url(), c.sql, c.params)
    except (sl.MetricError, GuardrailViolation) as e:
        raise HTTPException(400, str(e))
    return clean({"columns": r.columns, "rows": r.rows, "sql": c.sql, "base": c.base, "truncated": r.truncated})


# ------------------------------------------------------------------ ask (agent; needs an LLM - Ollama by default)
class Ask(BaseModel):
    question: str
    history: list[dict] = []


_agent = {}


@app.post("/api/ask")
def ask(body: Ask):
    if not ASK_ENABLED:
        raise HTTPException(503, "The AI chat is switched off on this public demo. Use Explore metrics instead.")
    from commerceiq_ai.agent import Agent
    from commerceiq_ai.llm import LLM
    from commerceiq_ai.rag import DocIndex
    if "a" not in _agent:
        llm = LLM()
        _agent["a"] = Agent(llm, docs=DocIndex(llm, use_dense=False))
    a = _agent["a"].ask(body.question[:500], body.history[-6:])
    last = a.last_result
    return clean({"text": a.text, "blocked_by": a.blocked_by, "error": a.error, "seconds": a.seconds, "model": a.model,
                  "steps": [{"tool": s.tool, "ok": s.ok, "sql": s.sql, "rows": s.rows, "error": s.error} for s in a.steps],
                  "table": {"columns": last.columns, "rows": last.rows[:50]} if last else None, "sources": sorted(set(a.doc_sources))})


# ------------------------------------------------------------------ serve the built frontend (production image only)
if WEB_DIR.exists():
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    app.mount("/_app", StaticFiles(directory=WEB_DIR / "_app"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (WEB_DIR / path).resolve()
        if path and f.is_file() and WEB_DIR in f.parents:
            return FileResponse(f)
        return FileResponse(WEB_DIR / "index.html")
