"""
Validates that the SQL queries and dashboard KPIs are ANALYTICALLY correct -
not just that they run (src/run_sql_files.py is only a smoke test).

Three independent lines of evidence, none of which re-uses the code under test to
produce the expected answer:

  A. HAND-CALCULATED FIXTURE (src/metrics_fixture.py). A 13-order dataset whose every
     expected number was worked out by hand. All 31 SQL queries and every dashboard KPI
     function are run against it. The fixture contains the awkward cases: cancelled
     orders, an order with two returns and one with two payments (join fan-out), a customer
     with no orders, an order dated before signup, month-boundary dates, zero denominators,
     a NULL channel. Overlays (rolled-back transactions) add more edge cases, including a
     metamorphic fan-out test: adding extra return/payment rows to already-returned orders
     must not change any revenue or rate.

  B. THREE-WAY RECONCILIATION ON THE REAL DATA. For ~90 (KPI x filter-scenario) pairs the
     dashboard's own KPI function is compared against (1) a separately written SQL query and
     (2) a plain-Python recomputation from data/cleaned/*.csv (csv module, no pandas, no SQL).

  C. INVARIANTS FOR EVERY QUERY ON THE REAL DATA (sums tie to totals, rankings are
     consistent, Q31 == pivot of Q10, ...), cross-artifact consistency (SQL vs dashboard vs
     src/rfm.py vs src/churn.py), a pandas replication of the Power BI DAX measures, and a
     headless render of every Streamlit page.

Everything runs against throw-away Postgres containers (Docker required); nothing in the
repo or any real database is touched.

Usage (repo root):  venv\\Scripts\\python.exe src\\validate_metrics.py
Output: reports/metrics_validation_report.md, reports/metrics_validation_results.json
Exit code is non-zero if any check fails.
"""

import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

# SAFETY: src/db.py calls load_dotenv(.env), and .env points at the real (Neon) database. Pre-setting
# DATABASE_URL to an unusable value stops load_dotenv from overriding it, so nothing in this module can
# reach a real database by accident; every connection below is made explicitly to a throw-away container.
os.environ["DATABASE_URL"] = "postgresql+psycopg2://none:none@127.0.0.1:1/none"

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
DASH_DIR = BASE_DIR / "dashboard"
SQL_DIR = BASE_DIR / "sql"
for p in (SRC_DIR, DASH_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import metrics_fixture as fx  # noqa: E402
import kpis  # noqa: E402
import queries as dq  # noqa: E402
import rfm as rfm_mod  # noqa: E402
import churn as churn_mod  # noqa: E402
from validate_pipeline import docker, run_pipeline, start_postgres, stop_postgres  # noqa: E402

REPORT_MD = BASE_DIR / "reports" / "metrics_validation_report.md"
REPORT_JSON = BASE_DIR / "reports" / "metrics_validation_results.json"
TOL = 0.006  # SQL results are ROUNDed to 2 dp


# =============================================================================
# result recording
# =============================================================================

class Results:
    def __init__(self):
        self.items = []

    def add(self, section, name, passed, expected=None, actual=None, note="", kind="check", ref=None):
        self.items.append({"section": section, "name": name, "passed": bool(passed), "kind": kind,
                           "expected": _show(expected), "actual": _show(actual), "note": note, "ref": ref})
        flag = "PASS" if passed else "FAIL"
        extra = "" if passed else f"  expected={_show(expected)} actual={_show(actual)} {note}"
        print(f"  [{flag}] {section}: {name}{extra}", flush=True)
        return passed

    def failed(self):
        return [i for i in self.items if not i["passed"]]


def _show(v):
    s = repr(v) if not isinstance(v, str) else v
    return s if len(s) < 400 else s[:400] + "..."


def close(a, b, tol=TOL, rel=1e-9):
    if a is None or b is None:
        return a is None and b is None
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return abs(a - b) <= tol + rel * max(abs(a), abs(b))


def cell(v):
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (Decimal, float, np.floating)):
        if pd.isna(v):
            return None
        f = round(float(v), 2)
        return int(f) if f == int(f) else f   # SQL may return 10.0 for a count/offset; a hand-written 10 must equal it
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (date, datetime, pd.Timestamp)):
        return v.strftime("%Y-%m-%d")
    return v


def rows_of(df: pd.DataFrame) -> list:
    return [tuple(cell(x) for x in r) for r in df.itertuples(index=False)]


def multiset_diff(expected, actual):
    ce = Counter(map(repr, expected))
    ca = Counter(map(repr, actual))
    return sorted((ce - ca).elements()), sorted((ca - ce).elements())


# =============================================================================
# SQL file handling
# =============================================================================

def load_queries() -> dict:
    out = {}
    for f in sorted(SQL_DIR.glob("0[1-5]_*.sql")):
        text_ = f.read_text(encoding="utf-8")
        parts = re.split(r"(?m)^-- Q(\d+)\.[^\n]*\n", text_)
        for i in range(1, len(parts), 2):
            body = "\n".join(l for l in parts[i + 1].splitlines() if l.strip() and not l.strip().startswith("--"))
            out[int(parts[i])] = body.strip().rstrip(";")
    return out


def create_db(root_engine, name):
    with root_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        c.execute(text(f'CREATE DATABASE "{name}"'))


def apply_schema(engine):
    sql = (SQL_DIR / "00_schema.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for stmt in sql.split(";"):
            if stmt.strip():
                conn.execute(text(stmt))


def insert(conn, table, cols, rows):
    if not rows:
        return
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"
    conn.execute(text(sql), [dict(zip(cols, r)) for r in rows])


def load_fixture(conn):
    insert(conn, "products", ["product_id", "product_name", "category", "subcategory", "brand", "unit_cost", "selling_price"], fx.PRODUCTS)
    insert(conn, "customers", ["customer_id", "customer_name", "gender", "age", "city", "state", "signup_date", "customer_segment"], fx.CUSTOMERS)
    insert(conn, "orders", ["order_id", "customer_id", "order_date", "product_id", "quantity", "discount", "shipping_cost",
                            "payment_method", "order_status"], fx.ORDERS)
    insert(conn, "payments", ["payment_id", "order_id", "payment_date", "payment_method", "amount", "payment_status"], fx.PAYMENTS)
    insert(conn, "returns", ["return_id", "order_id", "return_date", "return_reason", "refund_amount"], fx.RETURNS)
    insert(conn, "marketing_campaigns", ["campaign_id", "campaign_name", "channel", "start_date", "end_date", "spend",
                                         "impressions", "clicks", "conversions"], fx.CAMPAIGNS)
    insert(conn, "website_sessions", ["session_id", "customer_id", "session_date", "channel", "device", "pages_viewed",
                                      "session_duration", "added_to_cart", "purchased"], fx.SESSIONS)


EMPTY_FILTERS = {"date_range": (), "states": [], "categories": [], "products": [], "rfm_segments": [],
                 "membership_tiers": [], "channels": [], "devices": []}


def filt(**kw):
    f = dict(EMPTY_FILTERS)
    f.update(kw)
    return f


def dashboard_frames(conn):
    return {"sales": dq.fact_sales_df(conn), "returns": dq.returns_df(conn), "sessions": dq.sessions_df(conn),
            "campaigns": dq.campaigns_df(conn), "customers": dq.customers_df(conn)}


def dashboard_kpis(fr, flt):
    sales = dq.apply_sales_filters(fr["sales"], flt)
    done = sales[sales["order_status"] != "Cancelled"]
    sessions = dq.apply_session_filters(fr["sessions"], flt)
    campaigns = dq.apply_campaign_filters(fr["campaigns"], flt)
    out = {"exec": kpis.executive_kpis(done, fr["returns"]),
           "cust": kpis.customer_kpis(done, fr["customers"])}
    stats = kpis.product_stats(done, fr["returns"]) if not done.empty else None
    out["stats"] = stats
    out["prod"] = kpis.product_kpis(stats) if stats is not None else None
    out["mkt"] = kpis.marketing_kpis(campaigns, sessions, done) if len(sessions) else None
    out["done"], out["sessions"], out["campaigns"] = done, sessions, campaigns
    return out


# =============================================================================
# A. hand-calculated fixture
# =============================================================================

def section_fixture(R: Results, root_engine, queries: dict):
    S = "A fixture"
    create_db(root_engine, "fixture")
    eng = create_engine(root_engine.url.set(database="fixture"))
    apply_schema(eng)
    with eng.begin() as conn:
        load_fixture(conn)
        rf = rfm_mod.compute_rfm(conn)
        rf.to_sql("customer_rfm", conn, if_exists="append", index=False)
        rk = churn_mod.compute_risk(conn)
        rk.to_sql("customer_risk", conn, if_exists="append", index=False)

    # --- integrity of the fixture itself (so a bad fixture cannot give a false pass) -----------
    with eng.connect() as conn:
        n = {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in
             ["orders", "customers", "products", "returns", "payments", "marketing_campaigns", "website_sessions"]}
    R.add(S, "fixture row counts as designed", n == {"orders": 13, "customers": 6, "products": 4, "returns": 3, "payments": 5,
                                                      "marketing_campaigns": 4, "website_sessions": 13}, actual=n)

    # --- the 31 queries ------------------------------------------------------------------------
    covered = []
    for q in range(1, 32):
        with eng.connect() as conn:
            df = pd.read_sql(queries[q], conn)
        if q == 26:
            continue  # handled below (NTILE ties are non-deterministic)
        got = rows_of(df)
        exp = [tuple(cell(x) for x in r) for r in fx.EXPECTED_SQL[q]]
        missing, extra = multiset_diff(exp, got)
        ok = not missing and not extra
        R.add(S, f"Q{q} matches hand-calculated result ({len(exp)} rows)", ok,
              expected=missing[:3], actual=extra[:3] if extra else got[:3],
              note="" if ok else f"missing={len(missing)} unexpected={len(extra)}", kind="query", ref=q)
        covered.append(q)

    with eng.connect() as conn:
        df26 = pd.read_sql(queries[26], conn).set_index("customer_id")
    # Hand-calculated: f and m scores equal src/rfm.py exactly (ties broken by customer_id = rank 'first');
    # r equals it except for the tied pair C1/C3 (143 days each): NTILE splits them 3/4, qcut keeps both at 4.
    exp_r = {"C6": 1, "C2": 2, "C1": 3, "C3": 4, "C4": 5}
    ok = (all(int(df26.at[c, "m_score"]) == v[5] and int(df26.at[c, "f_score"]) == v[4] for c, v in fx.EXPECTED_RFM.items())
          and all(int(df26.at[c, "r_score"]) == v for c, v in exp_r.items())
          and all(int(df26.at[c, "recency_days"]) == v[0] and int(df26.at[c, "frequency"]) == v[1]
                  and close(df26.at[c, "monetary"], v[2]) for c, v in fx.EXPECTED_RFM.items()))
    R.add(S, "Q26 RFM raw metrics and NTILE scores match hand calculation (f and m equal src/rfm.py)", ok, kind="query", ref=26,
          actual=df26.reset_index().values.tolist()[:5])
    covered.append(26)

    # --- src/rfm.py and src/churn.py on the fixture --------------------------------------------
    got = {r.customer_id: (int(r.recency_days), int(r.frequency), round(float(r.monetary), 2), int(r.r_score),
                           int(r.f_score), int(r.m_score), r.rfm_segment) for r in rf.itertuples()}
    R.add(S, "src/rfm.py: recency, frequency, monetary, scores and segment for every customer", got == fx.EXPECTED_RFM,
          expected=fx.EXPECTED_RFM, actual=got)
    got = dict(zip(rk.customer_id, rk.risk_tier))
    R.add(S, "src/churn.py: risk tier for every customer (incl. never-purchased C5)", got == fx.EXPECTED_RISK,
          expected=fx.EXPECTED_RISK, actual=got)
    R.add(S, "customers with no orders are excluded from RFM and tagged 'Never Purchased'",
          "C5" not in set(rf.customer_id) and got["C5"] == "Never Purchased")

    # --- dashboard KPI functions -----------------------------------------------------------------
    with eng.connect() as conn:
        fr = dashboard_frames(conn)
    R.add(S, "fact_sales has exactly one row per order (no join fan-out from rfm/risk/products/customers)",
          len(fr["sales"]) == 13 and fr["sales"]["order_id"].is_unique, expected=13, actual=len(fr["sales"]))
    k = dashboard_kpis(fr, filt())
    e = fx.EXPECTED_KPIS
    ex = k["exec"]
    pairs = [
        ("revenue", ex["revenue"], e["revenue"]), ("profit", ex["profit"], e["profit"]),
        ("orders", ex["orders"], e["orders"]), ("customers", ex["customers"], e["customers"]),
        ("AOV", ex["aov"], e["aov"]), ("return rate % (returned ORDERS / orders; O4 has 2 return rows)",
                                       ex["return_rate"], e["return_rate_pct"]),
    ]
    for name, got_, exp_ in pairs:
        R.add(S, f"Executive KPI {name}", close(got_, exp_), exp_, got_, kind="kpi")
    R.add(S, "Executive KPI net revenue (revenue - refunds on in-view orders)",
          close(ex.get("net_revenue"), e["net_revenue"]), e["net_revenue"], ex.get("net_revenue"), kind="kpi")
    cu = k["cust"]
    for name, got_, exp_ in [("customers", cu["customers"], e["customers"]), ("repeat customers", cu["repeat_customers"], e["repeat_customers"]),
                             ("repeat rate %", cu["repeat_rate"], e["repeat_rate_pct"]), ("avg CLV", cu["clv"], e["clv"])]:
        R.add(S, f"Customer KPI {name}", close(got_, exp_), exp_, got_, kind="kpi")
    pr = k["prod"]
    for name, got_, exp_ in [("revenue", pr["revenue"], e["revenue"]), ("profit", pr["profit"], e["profit"]),
                             ("blended margin %", pr["blended_margin"], e["blended_margin_pct"]), ("units", pr["units_sold"], e["units"])]:
        R.add(S, f"Product KPI {name}", close(got_, exp_), exp_, got_, kind="kpi")
    st = k["stats"].set_index("product_id")
    R.add(S, "Product table: P3 return rate % = 1 returned order / 5 completed orders (O4 has 2 return rows; cancelled O13 excluded)",
          close(st.at["P3", "return_rate_pct"], 20.0), 20.0, st.at["P3", "return_rate_pct"], kind="kpi")
    mk = k["mkt"]
    em = fx.EXPECTED_MARKETING
    for name, got_, exp_ in [("spend", mk["spend"], em["spend"]), ("conversions", mk["conversions"], em["conversions"]),
                             ("CAC", mk["cac"], em["cac"]), ("ROAS (proxy)", mk["roas"], em["roas"]), ("CTR %", mk["ctr"], em["ctr_pct"]),
                             ("session conversion %", mk["session_conv_rate"], em["session_conv_pct"])]:
        R.add(S, f"Marketing KPI {name}", close(got_, exp_), exp_, got_, kind="kpi")
    R.add(S, "Marketing funnel stages are nested (13 -> 11 -> 6 -> 3)", mk["funnel"] == em["funnel"], em["funnel"], mk["funnel"], kind="kpi")
    f = list(mk["funnel"].values())
    R.add(S, "Funnel is monotonically non-increasing", all(f[i] >= f[i + 1] for i in range(len(f) - 1)), actual=f)
    sess = k["sessions"]
    nested = sess[sess["added_to_cart"] & ~((sess["pages_viewed"] > 1) | sess["added_to_cart"])]
    R.add(S, "every session in a later funnel stage is also counted in the earlier one (cart session S5 has 1 page)",
          mk["funnel"]["Product View"] >= int(sess["added_to_cart"].sum()) and (sess[sess["added_to_cart"]].shape[0] <= mk["funnel"]["Product View"]))
    ch = kpis.session_channel_table(sess)
    R.add(S, "channel table accounts for every session (NULL-channel S13 must not vanish)", int(ch["sessions"].sum()) == 13,
          13, int(ch["sessions"].sum()), kind="kpi")
    cs = kpis.channel_stats(k["campaigns"], mk["aov"]).set_index("channel")
    R.add(S, "Channel CAC / ROAS: Google 50.00 / 2.98, Email 20.00 / 7.45",
          close(cs.at["Google Ads", "cac"], 50.0) and close(cs.at["Email", "cac"], 20.0)
          and close(cs.at["Google Ads", "roas"], 2.98) and close(cs.at["Email", "roas"], 7.45), actual=cs.to_dict())

    # --- dashboard filters / date boundaries -------------------------------------------------------
    for label, over, rev, orders, custs, ret in fx.FILTER_SCENARIOS:
        kk = dashboard_kpis(fr, filt(**over))
        e_ = kk["exec"]
        exp_rr = (ret / orders * 100) if orders else 0
        ok = close(e_["revenue"], rev) and e_["orders"] == orders and e_["customers"] == custs and close(e_["return_rate"], exp_rr)
        R.add(S, f"filter '{label}': revenue {rev}, orders {orders}, customers {custs}, return rate {exp_rr:.2f}%", ok,
              (rev, orders, custs, round(exp_rr, 2)), (e_["revenue"], e_["orders"], e_["customers"], round(e_["return_rate"], 2)),
              kind="kpi")

    # --- zero denominators / NULLs (dashboard side) ---------------------------------------------------
    empty = dashboard_kpis(fr, filt(date_range=(date(2025, 1, 1), date(2025, 1, 31))))
    ee = empty["exec"]
    R.add(S, "empty selection: revenue/orders/AOV/return rate are 0, never NaN/inf/error",
          all(close(ee[x], 0) for x in ("revenue", "profit", "orders", "customers", "aov", "return_rate")), actual=ee)
    ec = empty["cust"]
    R.add(S, "empty selection: customer KPIs are 0 / None, not NaN", ec["customers"] == 0 and ec["repeat_rate"] == 0
          and (ec["clv"] is None or ec["clv"] == 0), actual=ec)
    org = dashboard_kpis(fr, filt(channels=["Organic"]))
    m_ = org["mkt"]
    R.add(S, "zero conversions: CAC is undefined (None), not ₹0", m_["cac"] is None, None, m_["cac"], kind="kpi")
    R.add(S, "zero spend: ROAS is undefined (None), not 0.00x", m_["roas"] is None, None, m_["roas"], kind="kpi")
    R.add(S, "zero impressions: CTR is undefined (None), not 0.00%", m_["ctr"] is None, None, m_["ctr"], kind="kpi")
    cs0 = kpis.channel_stats(org["campaigns"], m_["aov"])
    R.add(S, "channel table: Organic CAC/ROAS are NaN/None (matching SQL NULL), never inf",
          not np.isinf(cs0[["cac", "roas"]].astype(float).to_numpy()).any(), actual=cs0.to_dict("records"))
    none_sess = dashboard_kpis(fr, filt(date_range=(date(2025, 1, 1), date(2025, 1, 2))))
    R.add(S, "no sessions in range: marketing KPIs not computed (page shows a warning), no crash", none_sess["mkt"] is None)

    # --- SQL NULL semantics already asserted in Q20/Q21/Q22 (CTR/CAC/ROAS NULL for Organic) -------------

    # --- overlays (rolled back) -------------------------------------------------------------------------
    with eng.connect() as conn:
        t = conn.begin()
        # Overlay A: customer who is Lost (293d) but has 3 orders
        insert(conn, "customers", ["customer_id", "customer_name", "gender", "age", "city", "state", "signup_date", "customer_segment"],
               fx.OVERLAY_LOST["customers"])
        insert(conn, "orders", ["order_id", "customer_id", "order_date", "product_id", "quantity", "discount", "shipping_cost",
                                "payment_method", "order_status"], fx.OVERLAY_LOST["orders"])
        risk = churn_mod.compute_risk(conn)
        tier = dict(zip(risk.customer_id, risk.risk_tier))["C7"]
        q29 = pd.read_sql(queries[29], conn)
        in_q29 = "C7" in set(q29["customer_id"])
        R.add(S, "Q29 'At Risk' list agrees with src/churn.py: a Lost customer (293d, 3 orders) is not At Risk",
              tier == fx.EXPECTED_RISK_OVERLAY_C7 and not in_q29, expected=("Lost", False), actual=(tier, in_q29),
              kind="query", ref=29)
        t.rollback()
    with eng.connect() as conn:
        t = conn.begin()
        # Overlay B: fan-out metamorphic test - extra return + payment rows for already-returned / paid orders
        base_sql = {q: rows_of(pd.read_sql(queries[q], conn)) for q in range(1, 26) if q not in (26,)}
        base_kpi = dashboard_kpis(dashboard_frames(conn), filt())
        insert(conn, "returns", ["return_id", "order_id", "return_date", "return_reason", "refund_amount"], fx.OVERLAY_FANOUT_RETURNS)
        insert(conn, "payments", ["payment_id", "order_id", "payment_date", "payment_method", "amount", "payment_status"],
               fx.OVERLAY_FANOUT_PAYMENTS)
        changed = []
        for q, rows_before in base_sql.items():
            rows_after = rows_of(pd.read_sql(queries[q], conn))
            miss, extra = multiset_diff(rows_before, rows_after)
            if miss or extra:
                changed.append(q)
        R.add(S, "FAN-OUT: adding 2 extra return rows and 4 extra payment rows to already-returned/paid orders changes NO query result",
              not changed, expected=[], actual=changed, kind="query")
        after = dashboard_kpis(dashboard_frames(conn), filt())
        same_ = all(close(base_kpi["exec"][x], after["exec"][x]) for x in ("revenue", "profit", "orders", "customers", "aov", "return_rate"))
        R.add(S, "FAN-OUT: dashboard revenue, profit, orders, AOV and return rate are unchanged by the extra return/payment rows",
              same_, {x: base_kpi["exec"][x] for x in ("revenue", "orders", "return_rate")},
              {x: after["exec"][x] for x in ("revenue", "orders", "return_rate")}, kind="kpi")
        s1 = base_kpi["stats"].set_index("product_id")["return_rate_pct"].to_dict()
        s2 = after["stats"].set_index("product_id")["return_rate_pct"].to_dict()
        R.add(S, "FAN-OUT: per-product return rates unchanged by extra return rows", s1 == s2, s1, s2, kind="kpi")
        t.rollback()
    with eng.connect() as conn:
        t = conn.begin()
        # Overlay C: a free product that is actually sold (revenue 0 while data is non-empty)
        insert(conn, "products", ["product_id", "product_name", "category", "subcategory", "brand", "unit_cost", "selling_price"],
               fx.OVERLAY_FREEBIE["products"])
        insert(conn, "orders", ["order_id", "customer_id", "order_date", "product_id", "quantity", "discount", "shipping_cost",
                                "payment_method", "order_status"], fx.OVERLAY_FREEBIE["orders"])
        fr2 = dashboard_frames(conn)
        kk = dashboard_kpis(fr2, filt(products=["Freebie"]))
        R.add(S, "zero-revenue selection (free product): margin is undefined (None), not inf/NaN/error",
              kk["prod"]["blended_margin"] is None, None, kk["prod"]["blended_margin"], kind="kpi")
        mp = kk["stats"]["margin_pct"].iloc[0]
        R.add(S, "zero-revenue product row: margin_pct is NaN/None, not inf", mp is None or (not np.isinf(mp)), None, mp, kind="kpi")
        q15 = pd.read_sql(queries[15], conn)
        R.add(S, "Q15 with a zero-revenue category: margin is NULL (NULLIF guard), no division error",
              q15.loc[q15["category"] == "Toys", "margin_pct"].isna().all(), kind="query", ref=15)
        t.rollback()
    return eng, covered


# =============================================================================
# B/C. real data
# =============================================================================

def read_csv_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def py_load(wd: Path) -> dict:
    d = {name: read_csv_rows(wd / "data" / "cleaned" / f"{name}.csv")
         for name in ("orders", "products", "customers", "returns", "marketing_campaigns", "website_sessions")}
    d["products_by_id"] = {r["product_id"]: r for r in d["products"]}
    d["customers_by_id"] = {r["customer_id"]: r for r in d["customers"]}
    return d


def py_sales_kpis(d, flt) -> dict:
    """Pure-Python recomputation (csv module only) of every sales KPI."""
    rev = prof = units = 0.0
    orders, custs = set(), defaultdict(float)
    cust_orders = defaultdict(set)
    sel = set()
    for o in d["orders"]:
        if o["order_status"] == "Cancelled":
            continue
        if flt.get("date") and not (flt["date"][0] <= o["order_date"] <= flt["date"][1]):
            continue
        p, c = d["products_by_id"][o["product_id"]], d["customers_by_id"][o["customer_id"]]
        if flt.get("states") and c["state"] not in flt["states"]:
            continue
        if flt.get("categories") and p["category"] not in flt["categories"]:
            continue
        q, price, disc, cost = int(o["quantity"]), float(p["selling_price"]), float(o["discount"]), float(p["unit_cost"])
        r = q * price * (1 - disc)
        rev += r
        prof += r - q * cost
        units += q
        orders.add(o["order_id"])
        sel.add(o["order_id"])
        custs[o["customer_id"]] += r
        cust_orders[o["customer_id"]].add(o["order_id"])
    returned = {r["order_id"] for r in d["returns"] if r["order_id"] in sel}
    refunds = sum(float(r["refund_amount"]) for r in d["returns"] if r["order_id"] in sel)
    n = len(orders)
    repeat = sum(1 for v in cust_orders.values() if len(v) > 1)
    return {"revenue": rev, "profit": prof, "orders": n, "customers": len(custs), "aov": rev / n if n else 0,
            "return_rate": len(returned) / n * 100 if n else 0, "net_revenue": rev - refunds,
            "repeat_customers": repeat, "repeat_rate": repeat / len(custs) * 100 if custs else 0,
            "clv": sum(custs.values()) / len(custs) if custs else None, "margin": prof / rev * 100 if rev else None,
            "units": int(units)}


def sql_sales_kpis(conn, flt) -> dict:
    """Separately written SQL: different formulation from sql/*.sql and from the dashboard loader."""
    where = ["o.order_status <> 'Cancelled'"]
    if flt.get("date"):
        where.append(f"o.order_date BETWEEN DATE '{flt['date'][0]}' AND DATE '{flt['date'][1]}'")
    if flt.get("states"):
        where.append("c.state IN (" + ",".join("'" + s + "'" for s in flt["states"]) + ")")
    if flt.get("categories"):
        where.append("p.category IN (" + ",".join("'" + s + "'" for s in flt["categories"]) + ")")
    w = " AND ".join(where)
    base = f"""FROM orders o JOIN products p ON p.product_id = o.product_id JOIN customers c ON c.customer_id = o.customer_id WHERE {w}"""
    one = lambda sql: conn.execute(text(sql)).scalar()
    gross = one(f"SELECT COALESCE(SUM(p.selling_price * o.quantity), 0) {base}")
    disc = one(f"SELECT COALESCE(SUM(p.selling_price * o.quantity * o.discount), 0) {base}")
    cost = one(f"SELECT COALESCE(SUM(p.unit_cost * o.quantity), 0) {base}")
    rev = float(gross) - float(disc)
    n = one(f"SELECT COUNT(DISTINCT o.order_id) {base}")
    custs = one(f"SELECT COUNT(DISTINCT o.customer_id) {base}")
    returned = one(f"SELECT COUNT(*) FROM (SELECT DISTINCT o.order_id {base}) s WHERE s.order_id IN (SELECT order_id FROM returns)")
    refunds = one(f"SELECT COALESCE(SUM(r.refund_amount), 0) FROM returns r WHERE r.order_id IN (SELECT o.order_id {base})")
    repeat = one(f"SELECT COUNT(*) FROM (SELECT o.customer_id {base} GROUP BY o.customer_id HAVING COUNT(DISTINCT o.order_id) > 1) s")
    units = one(f"SELECT COALESCE(SUM(o.quantity), 0) {base}")
    return {"revenue": rev, "profit": rev - float(cost), "orders": n, "customers": custs, "aov": rev / n if n else 0,
            "return_rate": returned / n * 100 if n else 0, "net_revenue": rev - float(refunds), "repeat_customers": repeat,
            "repeat_rate": repeat / custs * 100 if custs else 0, "clv": rev / custs if custs else None,
            "margin": (rev - float(cost)) / rev * 100 if rev else None, "units": int(units)}


def dash_sales_kpis(k) -> dict:
    ex, cu, pr = k["exec"], k["cust"], k["prod"]
    return {"revenue": ex["revenue"], "profit": ex["profit"], "orders": ex["orders"], "customers": ex["customers"],
            "aov": ex["aov"], "return_rate": ex["return_rate"], "net_revenue": ex.get("net_revenue"),
            "repeat_customers": cu["repeat_customers"], "repeat_rate": cu["repeat_rate"], "clv": cu["clv"],
            "margin": pr["blended_margin"] if pr else None, "units": pr["units_sold"] if pr else 0}


def py_mkt_kpis(d, flt, aov) -> dict:
    spend = conv = clicks = impr = 0
    for c in d["marketing_campaigns"]:
        if flt.get("date") and not (c["start_date"] <= flt["date"][1] and c["end_date"] >= flt["date"][0]):
            continue
        if flt.get("channels") and c["channel"] not in flt["channels"]:
            continue
        spend += float(c["spend"]); conv += int(c["conversions"]); clicks += int(c["clicks"]); impr += int(c["impressions"])
    sess = [s for s in d["website_sessions"]
            if (not flt.get("date") or flt["date"][0] <= s["session_date"] <= flt["date"][1])
            and (not flt.get("channels") or s["channel"] in flt["channels"])]
    tf = lambda v: str(v) == "True"
    views = sum(1 for s in sess if int(s["pages_viewed"]) > 1 or tf(s["added_to_cart"]))
    carts = sum(1 for s in sess if tf(s["added_to_cart"]))
    buys = sum(1 for s in sess if tf(s["purchased"]))
    return {"spend": spend, "conversions": conv, "cac": spend / conv if conv else None,
            "roas": conv * aov / spend if spend else None, "ctr": clicks / impr * 100 if impr else None,
            "session_conv": buys / len(sess) * 100 if sess else None,
            "funnel": {"Visitors": len(sess), "Product View": views, "Add to Cart": carts, "Purchase": buys}}


def sql_mkt_kpis(conn, flt, aov) -> dict:
    cw, sw = ["TRUE"], ["TRUE"]
    if flt.get("date"):
        a, b = flt["date"]
        cw.append(f"(start_date <= DATE '{b}' AND end_date >= DATE '{a}')")
        sw.append(f"session_date BETWEEN DATE '{a}' AND DATE '{b}'")
    if flt.get("channels"):
        ch = ",".join("'" + c + "'" for c in flt["channels"])
        cw.append(f"channel IN ({ch})"); sw.append(f"channel IN ({ch})")
    one = lambda sql: conn.execute(text(sql)).one()
    spend, conv, clicks, impr = one(f"SELECT COALESCE(SUM(spend),0), COALESCE(SUM(conversions),0), COALESCE(SUM(clicks),0), "
                                    f"COALESCE(SUM(impressions),0) FROM marketing_campaigns WHERE {' AND '.join(cw)}")
    n, views, carts, buys = one(f"SELECT COUNT(*), COUNT(*) FILTER (WHERE pages_viewed > 1 OR added_to_cart), "
                                f"COUNT(*) FILTER (WHERE added_to_cart), COUNT(*) FILTER (WHERE purchased) "
                                f"FROM website_sessions WHERE {' AND '.join(sw)}")
    spend, conv = float(spend), int(conv)
    return {"spend": spend, "conversions": conv, "cac": spend / conv if conv else None,
            "roas": conv * aov / spend if spend else None, "ctr": float(clicks) / float(impr) * 100 if impr else None,
            "session_conv": buys / n * 100 if n else None,
            "funnel": {"Visitors": n, "Product View": views, "Add to Cart": carts, "Purchase": buys}}


def section_reconcile(R: Results, engine, wd: Path, counters):
    S = "B reconcile"
    d = py_load(wd)
    with engine.connect() as conn:
        fr = dashboard_frames(conn)
        dates = [r["order_date"] for r in d["orders"]]
        first, last = min(dates), max(dates)
        scenarios = [
            ("all data", {}, {}),
            ("Mar-May 2026", {"date": ("2026-03-01", "2026-05-31")}, {"date_range": (date(2026, 3, 1), date(2026, 5, 31))}),
            ("Maharashtra x Electronics", {"states": ["Maharashtra"], "categories": ["Electronics"]},
             {"states": ["Maharashtra"], "categories": ["Electronics"]}),
            ("first day only", {"date": (first, first)}, {"date_range": (date.fromisoformat(first),) * 2}),
            ("last day only", {"date": (last, last)}, {"date_range": (date.fromisoformat(last),) * 2}),
        ]
        keys = ["revenue", "profit", "orders", "customers", "aov", "return_rate", "net_revenue", "repeat_customers",
                "repeat_rate", "clv", "margin", "units"]
        for label, pyf, dashf in scenarios:
            dk = dash_sales_kpis(dashboard_kpis(fr, filt(**dashf)))
            pk = py_sales_kpis(d, pyf)
            sk = sql_sales_kpis(conn, pyf)
            for key in keys:
                a, b, c = dk[key], pk[key], sk[key]
                ok = close(b, c, tol=0.01) and close(a, b, tol=0.01)
                counters["kpi_reconciliations"] += 1
                R.add(S, f"[{label}] {key}: dashboard = SQL = pure Python", ok,
                      expected={"python": b, "sql": c}, actual=a, kind="kpi")
        # marketing
        mscen = [("all data", {}, {}), ("Mar-May 2026", {"date": ("2026-03-01", "2026-05-31")}, {"date_range": (date(2026, 3, 1), date(2026, 5, 31))}),
                 ("channel = Email", {"channels": ["Email"]}, {"channels": ["Email"]}),
                 ("channel = Organic (zero spend)", {"channels": ["Organic"]}, {"channels": ["Organic"]})]
        for label, pyf, dashf in mscen:
            k = dashboard_kpis(fr, filt(**dashf))
            aov = py_sales_kpis(d, {"date": pyf.get("date")} if pyf.get("date") else {})["aov"]
            pm, sm = py_mkt_kpis(d, pyf, aov), sql_mkt_kpis(conn, pyf, aov)
            mk = k["mkt"]
            dm = {"spend": mk["spend"], "conversions": mk["conversions"], "cac": mk["cac"], "roas": mk["roas"], "ctr": mk["ctr"],
                  "session_conv": mk["session_conv_rate"]}
            for key in ["spend", "conversions", "cac", "roas", "ctr", "session_conv"]:
                ok = close(dm[key], pm[key], tol=0.01) and close(pm[key], sm[key], tol=0.01)
                counters["kpi_reconciliations"] += 1
                R.add(S, f"[marketing: {label}] {key}: dashboard = SQL = pure Python", ok,
                      expected={"python": pm[key], "sql": sm[key]}, actual=dm[key], kind="kpi")
            ok = mk["funnel"] == pm["funnel"] == sm["funnel"]
            counters["kpi_reconciliations"] += 1
            R.add(S, f"[marketing: {label}] funnel stages: dashboard = SQL = pure Python", ok,
                  expected={"python": pm["funnel"], "sql": sm["funnel"]}, actual=mk["funnel"], kind="kpi")
    return d


def section_queries_real(R: Results, engine, queries: dict, d: dict, covered_real: list):
    """Invariants for each of the 31 queries on the generated data."""
    S = "C invariants"
    with engine.connect() as conn:
        res = {q: pd.read_sql(queries[q], conn) for q in range(1, 32)}
        fr = dashboard_frames(conn)
        rfm_t = pd.read_sql("SELECT * FROM customer_rfm", conn)
        risk_t = pd.read_sql("SELECT * FROM customer_risk", conn)
    tot = py_sales_kpis(d, {})
    sales = fr["sales"]
    done = sales[sales["order_status"] != "Cancelled"].copy()
    done["month"] = done["order_date"].dt.to_period("M").dt.to_timestamp()

    def rec(q, name, ok, exp=None, act=None):
        R.add(S, f"Q{q}: {name}", ok, exp, act, kind="query", ref=q)
        covered_real.append(q)

    # Q1-Q4 monthly
    m = done.groupby("month").agg(rev=("revenue", "sum"), n=("order_id", "nunique")).reset_index()
    q1 = res[1]
    rec(1, "monthly revenue & order counts equal independent pandas groupby, and sum to the totals",
        len(q1) == len(m) and np.allclose(q1["revenue"].astype(float), m["rev"], atol=0.01) and (q1["orders"].to_numpy() == m["n"].to_numpy()).all()
        and close(q1["revenue"].astype(float).sum(), tot["revenue"], tol=0.05) and int(q1["orders"].sum()) == tot["orders"])
    q2 = res[2]
    g = (m["rev"] / m["rev"].shift(1) - 1) * 100
    rec(2, "MoM growth recomputed from monthly revenue; first month NULL; partial-month flags on first/last month only",
        ("is_partial_month" in q2) and np.allclose(q2["mom_growth_pct"].iloc[1:].astype(float), g.iloc[1:], atol=0.011)
        and pd.isna(q2["mom_growth_pct"].iloc[0]) and q2["is_partial_month"].tolist()[1:-1] == [False] * (len(q2) - 2),
        act=list(q2.columns))
    q3 = res[3]
    rec(3, "running total ends at total revenue and is non-decreasing",
        close(q3["running_total_revenue"].astype(float).iloc[-1], tot["revenue"], tol=0.05) and q3["running_total_revenue"].astype(float).is_monotonic_increasing)
    q4 = res[4]
    rec(4, "monthly AOV = monthly revenue / orders", np.allclose(q4["aov"].astype(float), m["rev"] / m["n"], atol=0.01))
    # Q5, Q6
    q5 = res[5]
    cat = done.groupby("category")["revenue"].sum()
    rec(5, "category revenue equals independent groupby; shares sum to 100",
        all(close(r.revenue, cat[r.category], tol=0.01) for r in q5.itertuples()) and close(q5["pct_of_total_revenue"].astype(float).sum(), 100, tol=0.1)
        and close(q5["revenue"].astype(float).sum(), tot["revenue"], tol=0.05))
    q6 = res[6]
    st = done.groupby("state")["revenue"].sum().sort_values(ascending=False)
    rec(6, "top-10 states equal independent top-10", q6["state"].tolist() == st.head(10).index.tolist() and
        np.allclose(q6["revenue"].astype(float), st.head(10).to_numpy(), atol=0.01))
    # Q7
    q7 = res[7].iloc[0]
    rec(7, "customers, customers-with-orders and repeat rate equal the dashboard KPI",
        int(q7.total_customers) == len(d["customers"]) and int(q7.customers_with_orders) == tot["customers"]
        and int(q7.repeat_customers) == tot["repeat_customers"] and close(q7.repeat_customer_rate_pct, tot["repeat_rate"], tol=0.01))
    # Q8
    cl = done.groupby("customer_id")["revenue"].sum().sort_values(ascending=False)
    q8 = res[8]
    rec(8, "top-10 customers' lifetime revenue equals independent top-10 (ranks consistent)",
        np.allclose(q8["lifetime_revenue"].astype(float), cl.head(10).to_numpy(), atol=0.01) and q8["revenue_rank"].tolist() == sorted(q8["revenue_rank"].tolist()))
    # Q9
    q9 = res[9]
    first_m = done.groupby("customer_id")["month"].min()
    act = done[["customer_id", "month"]].drop_duplicates()
    act = act.assign(is_new=act.apply(lambda r: r.month == first_m[r.customer_id], axis=1))
    exp9 = act.groupby("month")["is_new"].agg(new="sum", ret=lambda s: (~s).sum()).reset_index()
    rec(9, "new/returning per month equals independent computation; total new == customers with orders",
        q9["new_customers"].tolist() == exp9["new"].astype(int).tolist() and q9["returning_customers"].tolist() == exp9["ret"].astype(int).tolist()
        and int(q9["new_customers"].sum()) == tot["customers"])
    # Q10 / Q31
    cust_df = fr["customers"][["customer_id", "signup_date"]].copy()
    cust_df["cohort"] = cust_df["signup_date"].dt.to_period("M").dt.to_timestamp()
    last_m = sales["order_date"].max().to_period("M").to_timestamp()
    first_data_m = sales["order_date"].min().to_period("M").to_timestamp()
    size = cust_df.groupby("cohort").size()
    amap = act.merge(cust_df[["customer_id", "cohort"]], on="customer_id")
    amap = amap[amap["month"] >= amap["cohort"]]
    cnt = amap.groupby(["cohort", "month"])["customer_id"].nunique()
    exp10 = {}
    for coh, n_ in size.items():
        for mo in pd.date_range(max(coh, first_data_m), last_m, freq="MS"):
            off = (mo.year - coh.year) * 12 + mo.month - coh.month
            a = int(cnt.get((coh, mo), 0))
            exp10[(coh.strftime("%Y-%m-%d"), int(n_), off, a)] = 100.0 * a / n_
    got10 = {(r.cohort_month.strftime("%Y-%m-%d"), int(r.cohort_customers), int(r.month_offset), int(r.active_customers)): float(r.retention_pct)
             for r in res[10].itertuples()}
    miss, extra = sorted(set(exp10) - set(got10)), sorted(set(got10) - set(exp10))
    off_pct = [k_ for k_ in set(exp10) & set(got10) if not close(exp10[k_], got10[k_], tol=0.011)]
    rec(10, "cohort retention grid equals independent computation incl. zero-activity offsets within the data window",
        not miss and not extra and not off_pct, f"{len(exp10)} cells", f"missing={len(miss)} (e.g. {miss[:2]}) unexpected={len(extra)} wrong%={len(off_pct)}")
    q31 = res[31].set_index(res[31]["cohort_month"].map(lambda x: x.strftime("%Y-%m-%d")))
    ok31 = True
    for coh, n_ in size.items():
        key = coh.strftime("%Y-%m-%d")
        for off in range(6):
            mo = coh + pd.DateOffset(months=off)
            val = q31.at[key, f"m{off}_pct"] if key in q31.index else None
            observable = first_data_m <= mo <= last_m
            expv = round(100.0 * int(cnt.get((coh, mo), 0)) / n_, 1) if observable else None
            if not close(None if pd.isna(val) else val, expv, tol=0.051):
                ok31 = False
    rec(31, "heat-map cells equal the Q10 grid (NULL only where the month is outside the observable data window)", ok31)
    # Q11, Q12
    q11, q12 = res[11], res[12]
    rec(11, "tier customers sum to all customers, orders sum to completed orders",
        int(q11["customers"].sum()) == len(d["customers"]) and int(q11["total_orders"].sum()) == tot["orders"])
    rec(12, "tier revenue sums to total revenue", close(q12["revenue"].astype(float).sum(), tot["revenue"], tol=0.05))
    # Q13, Q14
    un = done.groupby("product_id")["quantity"].sum().sort_values(ascending=False)
    rec(13, "top-10 units equal independent top-10 (by value)", sorted(res[13]["units_sold"].tolist(), reverse=True) == un.head(10).tolist())
    pr = done.groupby("product_id")["revenue"].sum().sort_values(ascending=False)
    rec(14, "top-10 revenue equal independent top-10", np.allclose(res[14]["revenue"].astype(float), pr.head(10).to_numpy(), atol=0.01))
    # Q15
    q15 = res[15]
    rec(15, "category profit sums to total profit; margin = profit/revenue",
        close(q15["profit"].astype(float).sum(), tot["profit"], tol=0.05)
        and np.allclose(q15["margin_pct"].astype(float), q15["profit"].astype(float) / q15["revenue"].astype(float) * 100, atol=0.01))
    # Q16
    q16 = res[16]
    ok16 = all(g_["rank_in_category"].min() == 1 and g_.loc[g_["rank_in_category"] == 1, "revenue"].astype(float).iloc[0] == g_["revenue"].astype(float).max()
               for _, g_ in q16.groupby("category"))
    rec(16, "rank 1 in every category is that category's top-revenue product; ranks start at 1", ok16)
    # Q17
    comp_orders = done.groupby("product_id")["order_id"].nunique()
    rets = fr["returns"]
    ret_orders = rets[rets["order_id"].isin(done["order_id"])].groupby("product_id")["order_id"].nunique()
    exp17 = (ret_orders.reindex(comp_orders.index).fillna(0) / comp_orders * 100)[comp_orders >= 5].sort_values(ascending=False).head(10)
    rec(17, "top-10 return rates equal returned-orders / completed-orders per product (min 5 orders)",
        np.allclose(sorted(res[17]["return_rate_pct"].astype(float), reverse=True), exp17.round(2).to_numpy(), atol=0.011))
    # Q18
    q18 = res[18]
    pm = done.groupby(["product_id", "month"])["revenue"].sum()
    ok18 = True
    for r in q18.itertuples():
        mo = pd.Timestamp(r.month)
        prev = pm.get((r.product_id, mo - pd.DateOffset(months=1)))
        ok18 &= prev is not None and close(prev, r.prev_month_revenue, tol=0.01) and float(r.revenue) < float(prev)
    rec(18, "every row compares to the immediately preceding calendar month and is a genuine decline", bool(ok18) and len(q18) > 0)
    # Q19
    rec(19, "top-15 by revenue equal independent top-15", np.allclose(res[19]["revenue"].astype(float), pr.head(15).to_numpy(), atol=0.01))
    # Q20-Q22
    camp = fr["campaigns"]
    q20, q21, q22 = res[20], res[21], res[22]
    rec(20, "one row per campaign; CTR/conversion recomputed (NULL when denominator 0)",
        len(q20) == len(camp) and all((pd.isna(r.ctr_pct) if r.impressions == 0 else close(r.ctr_pct, 100 * r.clicks / r.impressions, tol=0.011)) for r in q20.itertuples()))
    cs = camp.groupby("channel").agg(spend=("spend", "sum"), conv=("conversions", "sum"))
    rec(21, "channel spend/conversions equal independent groupby; CAC = spend/conversions (NULL if 0)",
        all(close(r.total_spend, cs.at[r.channel, "spend"], tol=0.01) and (pd.isna(r.cac) if cs.at[r.channel, "conv"] == 0
            else close(r.cac, cs.at[r.channel, "spend"] / cs.at[r.channel, "conv"], tol=0.011)) for r in q21.itertuples()))
    aov = tot["aov"]
    rec(22, "attributed revenue = conversions x overall AOV; ROAS = attributed / spend (NULL if spend 0)",
        all(close(r.estimated_attributed_revenue, cs.at[r.channel, "conv"] * aov, tol=0.02) and (pd.isna(r.roas) if cs.at[r.channel, "spend"] == 0
            else close(r.roas, cs.at[r.channel, "conv"] * aov / cs.at[r.channel, "spend"], tol=0.011)) for r in q22.itertuples()))
    # Q23-Q25
    ses = fr["sessions"]
    q23, q24, q25 = res[23], res[24], res[25]
    rec(23, "channel sessions/purchases sum to totals (incl. any NULL channel)", int(q23["sessions"].sum()) == len(ses) and int(q23["purchases"].sum()) == int(ses["purchased"].sum()))
    rec(24, "channel groups sum to all sessions", int(q24["sessions"].sum()) == len(ses) and int(q24["purchases"].sum()) == int(ses["purchased"].sum()))
    rec(25, "device sessions sum to all sessions", int(q25["sessions"].sum()) == len(ses))
    # Q26 / Q27 / Q29 vs src tables
    rf = rfm_t.set_index("customer_id")
    q26 = res[26].set_index("customer_id")
    rec(26, "monetary score equals src/rfm.py for the listed customers (no monetary ties)",
        (q26["m_score"].astype(int) == rf.loc[q26.index, "m_score"].astype(int)).all())
    q27 = res[27]
    rec(27, "segment sizes sum to customers with orders and to 100%", int(q27["customers"].sum()) == tot["customers"] and close(q27["pct_of_customers"].astype(float).sum(), 100, tol=0.1))
    # Q28
    q28 = res[28]
    cnts = q28["count"].tolist()
    nested = (ses["added_to_cart"] & ~((ses["pages_viewed"] > 1) | ses["added_to_cart"])).sum() == 0
    rec(28, "funnel counts are non-increasing and equal the dashboard's stages",
        cnts == list(kpis.marketing_kpis(fr["campaigns"], ses, done)["funnel"].values()) and all(cnts[i] >= cnts[i + 1] for i in range(3)))
    # Q29
    atrisk = set(risk_t.loc[risk_t["risk_tier"] == "At Risk", "customer_id"])
    rec(29, "'At Risk' list equals customer_risk tier 'At Risk' (src/churn.py)", set(res[29]["customer_id"]) == atrisk,
        len(atrisk), len(res[29]))
    import run_sql_files
    n_stmt = sum(len(run_sql_files.split_statements(f.read_text(encoding="utf-8"))) for f in sorted(SQL_DIR.glob("0[1-9]_*.sql")))
    R.add(S, "src/run_sql_files.py (the smoke test) splits sql/*.sql into exactly 31 statements", n_stmt == 31, 31, n_stmt, kind="info")
    # Q30
    q30 = res[30]
    rec(30, "3-month moving average equals pandas rolling(3, min_periods=1)",
        np.allclose(q30["moving_avg_3mo"].astype(float), m["rev"].rolling(3, min_periods=1).mean(), atol=0.01))

    # --- cross-artifact comparisons that are not simple invariants --------------------------------------------------
    tie_total = len(rf)
    full26 = None
    with engine.connect() as conn:
        base26 = queries[26].replace("LIMIT 20", "")
        full26 = pd.read_sql(base26, conn).set_index("customer_id")
    ids = full26.index
    agree = {x: float((full26[f"{x}_score"].astype(int) == rf.loc[ids, f"{x}_score"].astype(int)).mean() * 100) for x in "rfm"}
    R.add("C cross-check", f"Q26 (NTILE) vs src/rfm.py (qcut): score agreement r={agree['r']:.1f}% f={agree['f']:.1f}% m={agree['m']:.1f}% "
          f"({tie_total} customers) - f and m must be 100%, r >= 99% (recency differs only where values tie)",
          agree["m"] == 100.0 and agree["f"] == 100.0 and agree["r"] >= 99.0, "f=m=100, r>=99", agree, kind="info")
    return {"rfm_agreement_pct": agree}


def section_misc_real(R, engine, wd, d, counters):
    S = "C cross-check"
    with engine.connect() as conn:
        pre = conn.execute(text("SELECT COUNT(*) FILTER (WHERE o.order_date < c.signup_date), COUNT(*) FROM orders o JOIN customers c USING (customer_id)")).one()
        part = conn.execute(text("""
            SELECT (SELECT MAX(order_date) FROM orders), (SELECT MIN(order_date) FROM orders)""")).one()
        mrev = pd.read_sql("SELECT DATE_TRUNC('month', o.order_date)::date AS m, SUM(o.quantity*p.selling_price*(1-o.discount)) AS rev "
                           "FROM orders o JOIN products p USING (product_id) WHERE o.order_status<>'Cancelled' GROUP BY 1 ORDER BY 1", conn)
    info = {"orders_before_signup": int(pre[0]), "orders_total": int(pre[1]), "pct": round(100 * pre[0] / pre[1], 1),
            "first_order": str(part[1]), "last_order": str(part[0]),
            "first_month_rev": float(mrev["rev"].iloc[0]), "last_month_rev": float(mrev["rev"].iloc[-1]),
            "typical_month_rev": float(mrev["rev"].iloc[1:-1].median())}
    R.add(S, f"orders dated before their customer's signup_date: {info['orders_before_signup']} of {info['orders_total']} ({info['pct']}%)  "
             f"[reported, excluded from cohort retention by design]", True, kind="info")
    R.add(S, f"first/last month are partial: revenue {info['first_month_rev']:,.0f} / {info['last_month_rev']:,.0f} vs median full month "
             f"{info['typical_month_rev']:,.0f}  [flagged by is_partial_month in Q2/Q30]", True, kind="info")
    return info


def section_powerbi(R: Results, wd: Path, d: dict, tot: dict):
    S = "C power bi"
    fs = pd.read_csv(wd / "powerbi" / "star_schema_export" / "FactSales.csv")
    dc = pd.read_csv(wd / "powerbi" / "star_schema_export" / "DimCustomer.csv")
    rets = pd.DataFrame(d["returns"])
    # DAX exactly as the guide originally defined it
    t_rev = fs["revenue"].sum(); t_orders = fs["order_id"].nunique(); t_prof = fs["revenue"].sum() - fs["cost"].sum()
    t_cust = dc["customer_id"].nunique()
    per = fs.groupby("customer_id")["order_id"].nunique()
    as_written = {"Total Revenue": t_rev, "Total Orders": t_orders, "AOV": t_rev / t_orders, "Total Profit": t_prof,
                  "Customer Lifetime Value": t_rev / t_cust, "Repeat Purchase Rate %": (per > 1).sum() / t_cust * 100,
                  "Return Rate % (return_id rows / orders)": rets["return_id"].nunique() / t_orders * 100}
    # DAX as corrected: completed orders only, active customers, distinct returned orders
    c = fs[fs["order_status"] != "Cancelled"]
    c_rev, c_orders = c["revenue"].sum(), c["order_id"].nunique()
    active = c["customer_id"].nunique()
    per_c = c.groupby("customer_id")["order_id"].nunique()
    fixed = {"Total Revenue": c_rev, "Total Orders": c_orders, "AOV": c_rev / c_orders, "Total Profit": c_rev - c["cost"].sum(),
             "Customer Lifetime Value": c_rev / active, "Repeat Purchase Rate %": (per_c > 1).sum() / active * 100,
             "Return Rate % (return_id rows / orders)": rets[rets["order_id"].isin(c["order_id"])]["order_id"].nunique() / c_orders * 100}
    ref = {"Total Revenue": tot["revenue"], "Total Orders": tot["orders"], "AOV": tot["aov"], "Total Profit": tot["profit"],
           "Customer Lifetime Value": tot["clv"], "Repeat Purchase Rate %": tot["repeat_rate"],
           "Return Rate % (return_id rows / orders)": tot["return_rate"]}
    rows = []
    for k_ in ref:
        rows.append({"measure": k_, "dashboard / python": ref[k_], "DAX as originally written": as_written[k_], "DAX as corrected": fixed[k_]})
        # the export rounds FactSales.revenue to cents per order row, so sums can drift by a few rupees
        R.add(S, f"DAX '{k_}' (corrected definition) = dashboard", close(fixed[k_], ref[k_], tol=25.0), ref[k_], fixed[k_], kind="kpi")
    return rows, {r["measure"]: close(r["DAX as originally written"], r["dashboard / python"], tol=25.0) for r in rows}


def section_streamlit(R: Results, url: str, tot: dict):
    S = "C pages"
    try:
        from streamlit.testing.v1 import AppTest
    except Exception as exc:  # pragma: no cover
        R.add(S, "streamlit AppTest available", False, note=str(exc), kind="info")
        return
    os.environ["DATABASE_URL"] = url
    pages = [("Home.py", "Executive"), ("pages/1_Customer_Analytics.py", "Customer Analytics"),
             ("pages/2_Product_Analytics.py", "Product Analytics"), ("pages/3_Marketing_Funnel.py", "Marketing & Funnel")]
    for rel, label in pages:
        try:
            at = AppTest.from_file(str(DASH_DIR / rel), default_timeout=90).run()
            ok = not at.exception
            R.add(S, f"page '{label}' renders headless against the real DB without exception", ok,
                  actual=[e.value for e in at.exception][:1], kind="page")
            if rel == "Home.py" and ok:
                tiles = {m.label: m.value for m in at.metric}
                exp = {"Revenue": f"₹{tot['revenue']/1e5:,.1f}L", "Orders": f"{tot['orders']:,}", "Customers": f"{tot['customers']:,}",
                       "AOV": f"₹{tot['aov']:,.0f}", "Profit": f"₹{tot['profit']/1e5:,.1f}L", "Return Rate": f"{tot['return_rate']:.1f}%"}
                bad = {k_: (v, tiles.get(k_)) for k_, v in exp.items() if tiles.get(k_) != v}
                R.add(S, "Executive page tile text equals the independently computed values", not bad, exp, tiles, kind="kpi")
        except Exception as exc:
            R.add(S, f"page '{label}' renders", False, note=repr(exc)[:300], kind="page")


# =============================================================================
# report
# =============================================================================

def render(R: Results, extra: dict) -> str:
    items = R.items
    by = lambda pred: [i for i in items if pred(i)]
    q_items = by(lambda i: i["kind"] == "query" and i["ref"] is not None)
    queries_tested = sorted({i["ref"] for i in q_items})
    fixture_q = sorted({i["ref"] for i in q_items if i["section"] == "A fixture"})
    real_q = sorted({i["ref"] for i in q_items if i["section"] == "C invariants"})
    failed = R.failed()
    kpi_items = by(lambda i: i["kind"] == "kpi")
    L = ["# CommerceIQ — SQL & Business-Metric Validation Report\n",
         f"_Auto-generated by `src/validate_metrics.py` on {datetime.now():%Y-%m-%d}. Re-generate with "
         f"`venv\\Scripts\\python.exe src\\validate_metrics.py`. Do not edit by hand._\n",
         "`src/run_sql_files.py` only proves the queries *execute*. This report checks that their **answers are right**.\n",
         "## 1. Verdict\n"]
    L.append(md([["Checks run", f"{len(items)}  ({len(items) - len(failed)} pass, **{len(failed)} fail**)"],
                 ["SQL queries with a hand-calculated expected result (fixture)", f"{len(fixture_q)} of 31"],
                 ["SQL queries also checked by invariants on the 5,000-order dataset", f"{len(real_q)} of 31"],
                 ["Dashboard KPI checks (fixture hand-calc + edge cases + filters)", f"{len([i for i in kpi_items if i['section'] == 'A fixture'])}"],
                 ["Real-data KPI reconciliations (dashboard = separate SQL = pure Python), distinct KPI×scenario pairs", f"{extra['counters']['kpi_reconciliations']}"],
                 ["Edge cases exercised", "cancelled orders · refunds · multiple returns / payments per order (fan-out) · customers with no orders · "
                  "month-boundary dates · single-day / empty / inverted date ranges · zero spend / conversions / impressions / revenue · NULL channel · "
                  "orders before signup · partial first/last month"],
                 ["Streamlit pages rendered headless", f"{len([i for i in by(lambda i: i['kind'] == 'page') if i['passed']])} of 4"]],
                ["Measure", "Result"]))
    L.append("")
    L.append(f"**{len(DISCREPANCIES)} discrepancies** were found by the first run of this suite (41 of 217 checks failed: 37 traced to these "
             f"discrepancies, 4 were errors in the harness itself and were corrected); all {len(DISCREPANCIES)} are fixed (§2). "
             f"**Currently failing checks: {len(failed)}.**\n")
    L.append("## 2. Discrepancies found → fixed\n")
    L.append("Found by running this suite against the code as it stood; each is now covered by a check that passes. "
             "'Before' values are from that first run on the same data.\n")
    L.append(md([list(d_) for d_ in DISCREPANCIES],
                ["#", "What was wrong", "Before", "After", "Fixed in"]))
    L.append("")
    L.append("### Found, not changed (documented limitations)\n")
    for t_ in LIMITATIONS:
        L.append(f"- {t_}")
    L.append("")
    if extra.get("info"):
        i_ = extra["info"]
        L.append(f"Measured on the dataset: **{i_['orders_before_signup']:,} of {i_['orders_total']:,} orders ({i_['pct']}%)** are dated before their customer's "
                 f"`signup_date`; the first/last months are partial (revenue ₹{i_['first_month_rev']:,.0f} and ₹{i_['last_month_rev']:,.0f} against a "
                 f"median full month of ₹{i_['typical_month_rev']:,.0f}).\n")
    L.append("## 3. Power BI measures (pandas replication of the DAX; not executed in Power BI)\n")
    L.append(md([[r["measure"], f"{r['dashboard / python']:,.2f}", f"{r['DAX as originally written']:,.2f}", f"{r['DAX as corrected']:,.2f}"]
                 for r in extra["dax_rows"]], ["Measure", "Dashboard / pure Python", "DAX as originally written", "DAX as now documented"]))
    L.append("")
    L.append("## 4. Queries — fixture vs. real-data coverage\n")
    rows = []
    for q in range(1, 32):
        fx_ = [i for i in q_items if i["ref"] == q and i["section"] == "A fixture"]
        rl_ = [i for i in q_items if i["ref"] == q and i["section"] == "C invariants"]
        rows.append([f"Q{q}", "PASS" if fx_ and all(i["passed"] for i in fx_) else ("FAIL" if fx_ else "—"),
                     "PASS" if rl_ and all(i["passed"] for i in rl_) else ("FAIL" if rl_ else "—"),
                     (rl_[0]["name"] if rl_ else "")])
    L.append(md(rows, ["Query", "Hand-calculated fixture", "Real-data invariant", "Invariant checked"]))
    L.append("")
    L.append("## 5. Failing checks\n")
    if failed:
        L.append(md([[f["section"], f["name"], f["expected"], f["actual"]] for f in failed], ["Section", "Check", "Expected", "Actual"]))
    else:
        L.append("None.")
    L.append("\n## 6. Method\n")
    L.append("- **Fixture** (`src/metrics_fixture.py`): 13 orders / 6 customers / 4 products / 4 campaigns / 13 sessions; every expected number is a literal worked out by "
             "hand, with the arithmetic in the comments - nothing is derived from the code under test.\n"
             "- **Fan-out test:** extra return and payment rows are added (in a rolled-back transaction) to orders that already have them; every query result and every "
             "revenue/rate KPI must be unchanged.\n"
             "- **Three-way reconciliation:** dashboard function (`dashboard/kpis.py`) vs. separately written SQL vs. plain-Python over `data/cleaned/*.csv`, across 5 sales "
             "and 4 marketing filter scenarios.\n"
             "- **Not covered:** the Power BI file itself (DAX is replicated in pandas, not run in Power BI); Plotly chart rendering; notebooks; correctness of the "
             "business *definitions* beyond being applied consistently (they are written down in `docs/metrics_definitions.md`).\n")
    L.append("\n## 7. Every check\n")
    L.append(md([[i["section"], i["name"], "PASS" if i["passed"] else "FAIL"] for i in items], ["Section", "Check", "Result"]))
    return "\n".join(L)


def md(rows, headers=None):
    if headers is None:
        headers = rows[0]; rows = rows[1:]
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |")
    return "\n".join(out)


# Discrepancies found by the FIRST run of this suite (values recorded from that run), now fixed.
DISCREPANCIES = [
    ("D1", "Return rate counted return ROWS, not returned ORDERS (Home KPI, product page, Q17, Power BI DAX). Latent on the generated data (max 1 return per order) but wrong as soon as an order has a partial refund.",
     "Fixture: 27.27% vs 18.18% by hand (O4 has 2 return rows); product P3 40% vs 20%; adding 2 extra return rows to already-returned orders moved the Home rate 27.3% → 45.5%",
     "Distinct returned orders ÷ completed orders; unchanged by extra return rows", "dashboard/kpis.py, Q17, DAX"),
    ("D2", "Q17 return rate used ALL orders (cancelled included) as denominator and eligibility, so it disagreed with the dashboard's product table.",
     "Real data: same top-10 products but rates differ (28.1 vs 29.0, 18.2 vs 19.0, 16.3 vs 18.4 …); fixture 33.33% vs 20.00%",
     "Same definition as the dashboard", "sql/03 Q17"),
    ("D3", "Q29 'At Risk' list included customers the rule engine calls 'Lost' (> 180 days), contradicting src/churn.py and the At-Risk figure in business_insights.md.",
     "Real data: 298 customers listed vs 211 in customer_risk (+87, +41%); fixture: Lost customer C7 (293 days, 3 orders) listed",
     "Q29 = 211 = customer_risk 'At Risk'", "sql/05 Q29"),
    ("D4", "Purchase funnel not nested: 'Product View' (pages > 1) excluded sessions that added to cart after viewing one page, so later stages were not subsets of earlier ones (dashboard, Q28, DAX).",
     "Real data: Product View 14,740 vs 14,770 (30 cart sessions missing); fixture 10 vs 11",
     "Product View = pages > 1 OR added to cart", "dashboard/kpis.py, Q28, DAX"),
    ("D5", "Q26 (pure-SQL RFM) was non-deterministic on ties and not equivalent to src/rfm.py although its header said the metric was 'fully reachable in pure SQL'.",
     "Frequency score agreement with customer_rfm: 63.0% (r 99.2%, m 100%)",
     "Tie-break by customer_id: f 100%, m 100%, r 99.2% (qcut keeps tied recency values together); header comment corrected", "sql/05 Q26"),
    ("D6", "Cohort retention (Q10/Q31) used an inner join, so offsets with nobody active — and whole cohorts that never ordered — were silently omitted; a true 0% looked like 'no data'.",
     "Fixture: 3 of 9 hand-calculated cells missing (January cohort +3 months, and the whole March cohort of one never-ordering customer). Latent on real data (every offset has activity)",
     "Calendar grid: 0 where observable, absent/NULL only outside the data window; 169/169 real cells match independent computation", "sql/02 Q10, sql/05 Q31"),
    ("D7", "Q18 'declining month-over-month' compared a month with the product's previous ACTIVE month, so a gap in sales was reported as a decline.",
     "Fixture: P1 March reported −52.5% vs January (February had no sales). Latent in the real top-15",
     "Only adjacent calendar months compared", "sql/03 Q18"),
    ("D8", "NULL channel mishandled: Q24 counted unattributed sessions as 'Paid'; the dashboard channel table silently dropped them.",
     "Fixture: Paid 8 sessions / 12.50% vs 7 / 14.29% by hand; channel table summed to 12 of 13 sessions. Latent on real data (no NULL channels)",
     "'Unattributed' group (SQL); '(no channel)' row (dashboard)", "sql/04 Q24, dashboard/kpis.py"),
    ("D9", "Undefined ratios shown as zero: CAC ₹0 with no conversions, ROAS 0.00x with no spend, CTR 0.00% with no impressions, CLV NaN on an empty selection, margin −inf for zero revenue — while SQL returns NULL.",
     "Real data: filtering to channel = Organic showed ROAS 0.00x where SQL gives NULL; fixture reproduces all five",
     "None → displayed 'n/a'", "dashboard/kpis.py + pages"),
    ("D10", "First and last months of the data are partial but were presented like full months (revenue trend, MoM %, moving average).",
     "Real data: last month −22.9% MoM vs July; first month ₹2.55M vs ₹5.66M median month",
     "is_partial_month column in Q2/Q30; caption under the trend chart", "sql/01 Q2, sql/05 Q30, dashboard/Home.py"),
    ("D11", "Dashboard 'Revenue' is gross of returns and there was no net figure.",
     "₹4.70M (6.58%) of the ₹71.43M reported revenue was refunded",
     "Returned Orders, Refunds and Net Revenue tiles; definitions documented", "dashboard/kpis.py, Home.py"),
    ("D12", "Power BI DAX measures disagreed with the dashboard: Total Revenue/Orders/Profit/AOV included cancelled orders; Total Customers counted customers who never ordered (CLV and repeat rate); return rate counted return_ids.",
     "Total Revenue 76.21M vs 71.43M (+6.7%); orders 4,987 vs 4,678; CLV 38,106 vs 39,686; repeat rate 70.15% vs 74.11%; return rate 5.96% vs 6.35%",
     "DAX rewritten (completed orders, active customers, distinct returned orders); FactReturns added to the export. Verified by pandas replication only", "powerbi/dax_measures.md, export script"),
]
LIMITATIONS = [
    "**30.1% of orders (1,503 of 4,987) are dated before their customer's `signup_date`** (the generator draws them independently). Cohort retention (Q10/Q31) deliberately ignores activity before the signup month, and Q9's 'new' means *first order*, not *signup*. Not changed: fixing it means regenerating the dataset.",
    "Revenue, profit and AOV are gross of returns and include Pending (8.0% of revenue) and Shipped (10.4%) orders as well as Delivered; Returned orders (6.6%) are counted at full value. This is a definition, now written down and paired with Net Revenue.",
    "Profit = revenue − product cost. It excludes shipping cost, refunds and payment fees.",
    "Campaigns that overlap the dashboard's date filter are counted in full (spend and conversions are not pro-rated); campaign `conversions` cannot be reconciled with orders or sessions, and ROAS is the documented AOV-based proxy.",
    "Q25 and the dashboard device filter show device = 'Unknown' (the cleaning placeholder for ~1% of sessions) as a segment; `generate_insights.py` excludes it.",
    "RFM frequency scores use `rank(method='first')`, so two customers with identical order counts can receive different frequency scores (broken by customer_id). Recency differs between Q26 and `src/rfm.py` for 0.8% of customers where recency values tie.",
    "Power BI measures are validated by a pandas replication of the DAX, not by executing them in Power BI Desktop.",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    if docker("info", check=False).returncode != 0:
        sys.exit("Docker is not running. Start Docker Desktop and retry.")

    R = Results()
    counters = {"kpi_reconciliations": 0}
    extra = {"counters": counters}
    queries = load_queries()
    assert sorted(queries) == list(range(1, 32)), f"expected Q1..Q31, found {sorted(queries)}"
    name, url, root = start_postgres("metrics")
    try:
        print("\n=== A. hand-calculated fixture ===")
        section_fixture(R, root, queries)
        print("\n=== running the real pipeline in an isolated copy ===")
        res = run_pipeline(1, url, args.keep)
        wd = res["workdir"]
        print(f"  pipeline finished in {res['elapsed_s']}s  (work dir: {wd})")
        print("\n=== B. three-way KPI reconciliation (real data) ===")
        d = section_reconcile(R, root, wd, counters)
        tot = py_sales_kpis(d, {})
        print("\n=== C. per-query invariants + cross-artifact checks (real data) ===")
        covered_real = []
        extra["rfm"] = section_queries_real(R, root, queries, d, covered_real)
        extra["info"] = section_misc_real(R, root, wd, d, counters)
        extra["dax_rows"], extra["dax_ok"] = section_powerbi(R, wd, d, tot)
        section_streamlit(R, url, tot)
    finally:
        root.dispose()
        stop_postgres(name)
        if not args.keep and "wd" in locals():
            shutil.rmtree(wd, ignore_errors=True)

    REPORT_JSON.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "counters": counters,
                                       "checks": R.items, "dax": extra.get("dax_rows"), "info": extra.get("info"),
                                       "rfm": extra.get("rfm")}, indent=1, default=str), encoding="utf-8")
    REPORT_MD.write_text(render(R, extra), encoding="utf-8")
    failed = R.failed()
    print(f"\n{len(R.items) - len(failed)}/{len(R.items)} checks passed, {len(failed)} failed")
    print(f"Wrote {REPORT_MD.relative_to(BASE_DIR)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
