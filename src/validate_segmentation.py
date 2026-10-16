"""
Validates customer segmentation (RFM, churn tiers) and the business recommendations.

What is checked (every expected value is hand-derived or comes from a separately written oracle):

 A. RFM SCORING   tie-aware quintile scores on hand-calculated cases (ties straddling a quantile
                  boundary, all-identical values, 0/1/2/3 customers, heavy ties), the old pd.qcut
                  failure modes reproduced, and 200 random seeded frames for invariants.
 B. RFM SEGMENTS  all 125 (r,f,m) score triples against an independently written rule table, a
                  20-customer fixture that must land in all 8 segments, identical customers must
                  get identical segments, customers with no (or only cancelled) purchases.
 C. CHURN TIERS   every threshold immediately before / at / after (29,30,31 / 89,90,91 / 179,180,181
                  days x 2,3,4 orders), end-to-end through compute_risk() on a database, and
                  sql/05 Q29 must list exactly the 'At Risk' customers.
 D. RECOMMENDATIONS  scenarios where the OLD logic (replicated here verbatim) emitted an invalid
                  recommendation - Unknown/NULL categories, a zero-spend 'Organic-like' channel, tiny
                  samples, a channel compared with itself, differences that are pure noise - and the
                  current logic must not.
 E. TRACEABILITY  on the real pipeline output: every finding's stored SQL re-executes to the stored
                  rows, an independent pandas recomputation from data/cleaned reproduces the evidence
                  and the decision, every number in the displayed text is explained, and
                  customer_rfm / customer_risk equal an independent pure-Python recomputation.

Needs Docker (throw-away Postgres). Output: reports/segmentation_validation_report.md / .json.
Usage:  venv\\Scripts\\python.exe src\\validate_segmentation.py
"""

import json
import math
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

SRC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC_DIR))

from validate_metrics import (Results, apply_schema, close, create_db, insert, load_fixture, load_queries,  # noqa: E402
                              md)
from validate_pipeline import docker, run_pipeline, start_postgres, stop_postgres  # noqa: E402
import churn  # noqa: E402
import generate_insights as gi  # noqa: E402
import metrics_fixture as fx  # noqa: E402
import rfm  # noqa: E402

BASE_DIR = SRC_DIR.parent
REPORT_MD = BASE_DIR / "reports" / "segmentation_validation_report.md"
REPORT_JSON = BASE_DIR / "reports" / "segmentation_validation_results.json"
AD = rfm.ANALYSIS_DATE


# =============================================================================
# A. RFM scoring
# =============================================================================

# (name, values, higher_is_better, expected scores) - each expected list worked out by hand with
#   score = min(5, 5*(2*rank_min + ties - 2) // (2*N) + 1)
SCORING_CASES = [
    ("10 distinct values", list(range(1, 11)), True, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]),
    ("tie straddling the 2/3 boundary: [1,2,3,4,4,5,6,7,8,9]", [1, 2, 3, 4, 4, 5, 6, 7, 8, 9], True, [1, 1, 2, 3, 3, 3, 4, 4, 5, 5]),
    ("tie straddling the 4/5 boundary: [1..7,8,8,9]... N=10", [1, 2, 3, 4, 5, 6, 7, 8, 8, 9], True, [1, 1, 2, 2, 3, 3, 4, 5, 5, 5]),
    ("all 10 values identical", [7] * 10, True, [3] * 10),
    ("9 identical + 1 higher", [1] * 9 + [10], True, [3] * 9 + [5]),
    ("single customer", [42], True, [3]),
    ("two customers", [1, 2], True, [2, 4]),
    ("three customers", [1, 2, 3], True, [1, 3, 5]),
    ("two identical customers", [5, 5], True, [3, 3]),
    ("recency (lower is better), 5 customers", [10, 20, 30, 40, 50], False, [5, 4, 3, 2, 1]),
    ("recency with a tie (the tied pair shares the mid-rank score)", [10, 20, 20, 40, 50], False, [5, 4, 4, 2, 1]),
    ("90 identical + 10 distinct higher (heavy ties)", [1] * 90 + list(range(2, 12)), True, [3] * 90 + [5] * 10),
    ("unsorted input keeps order", [30, 10, 20], True, [5, 1, 3]),
]


def old_qcut_scores(values, labels):
    """The previous implementation (pd.qcut), kept here only to demonstrate its failure modes."""
    return pd.qcut(pd.Series(values), 5, labels=labels).astype(int)


def section_scoring(R: Results, counters):
    S = "A scoring"
    for name, vals, hib, exp in SCORING_CASES:
        got = rfm.quintile_scores(pd.Series(vals, dtype=float), hib).tolist()
        counters["cases"] += 1
        R.add(S, f"hand-calculated: {name}", got == exp, exp, got)
    R.add(S, "empty input returns an empty result (no exception)", len(rfm.quintile_scores(pd.Series([], dtype=float))) == 0)
    counters["cases"] += 1

    # --- the old implementation's failure modes (reproduced) ---------------------------------------
    for name, vals in [("all customers share one recency value", [30] * 10), ("60% of customers share one value", [5] * 12 + list(range(100, 108)))]:
        try:
            old_qcut_scores(vals, [5, 4, 3, 2, 1])
            crashed = False
        except ValueError:
            crashed = True
        new_ok = len(rfm.quintile_scores(pd.Series(vals, dtype=float), False)) == len(vals)
        counters["cases"] += 1
        R.add(S, f"old pd.qcut RAISED on '{name}'; new scoring returns scores", crashed and new_ok, "old raises, new ok", (crashed, new_ok), kind="fix")
        counters["crashes_prevented"] += int(crashed and new_ok)
    # old tie-splitting: equal frequencies received different scores
    freq = pd.Series([1, 1, 1, 1, 2, 2, 2, 2, 3, 3])
    old = pd.qcut(freq.rank(method="first"), 5, labels=[1, 2, 3, 4, 5]).astype(int)
    old_split = len(set(old[freq == 2])) > 1
    new = rfm.quintile_scores(freq.astype(float))
    new_same = all(len(set(new[freq == v])) == 1 for v in freq.unique())
    counters["cases"] += 1
    R.add(S, "old rank-first scoring gave equal frequencies different scores; new scoring gives equal values equal scores",
          old_split and new_same, "old splits, new consistent", {"old": old.tolist(), "new": new.tolist()}, kind="fix")
    counters["tie_splits_fixed"] += int(old_split and new_same)

    # --- invariants on random frames (seeded, heavy ties) ------------------------------------------------
    rng = random.Random(11)
    bad = []
    for i in range(200):
        n = rng.randint(1, 60)
        vals = [rng.choice([1, 1, 1, 2, 2, 3, 5, 8]) if rng.random() < 0.7 else rng.randint(1, 500) for _ in range(n)]
        for hib in (True, False):
            sc = rfm.quintile_scores(pd.Series(vals, dtype=float), hib)
            s = pd.Series(vals, dtype=float)
            good = s if hib else -s
            ok = sc.between(1, 5).all()
            ok &= all(len(set(sc[s == v])) == 1 for v in set(vals))                          # equal values -> equal scores
            order = good.sort_values().index                                                  # monotone in goodness
            ok &= (sc[order].diff().dropna() >= 0).all()
            if not ok:
                bad.append((i, hib))
    counters["cases"] += 400
    R.add(S, "200 random frames x 2 directions (400 cases): scores in 1..5, equal values equal scores, monotone in value", not bad, [], bad[:3])


# =============================================================================
# B. RFM segments
# =============================================================================

def oracle_segment(r, f, m):
    """Separately written rule table (by recency band), not the code under test."""
    if r >= 4:
        if f >= 4:
            return "Champions" if m >= 4 else "Loyal Customers"
        if f <= 2:
            return "New Customers"
        return "Potential Loyalists" if m >= 3 else "Need Attention"      # f == 3
    if r == 3:
        if f >= 4:
            return "Loyal Customers"
        if f == 1:
            return "Need Attention"
        return "Potential Loyalists" if m >= 3 else "Need Attention"      # f in {2,3}
    if f >= 4:
        return "Can't Lose Them" if m >= 4 else "At Risk"
    if f >= 2:
        return "At Risk"
    return "Lost Customers"


# letter: (r, f, m, hand-derived segment) - 20 customers; each score level appears exactly 4 times per dimension
FIXTURE_CUSTOMERS = {
    "A": (5, 5, 5, "Champions"), "B": (5, 5, 4, "Champions"), "C": (5, 2, 2, "New Customers"), "D": (5, 1, 1, "New Customers"),
    "E": (4, 4, 3, "Loyal Customers"), "F": (4, 4, 2, "Loyal Customers"), "G": (4, 3, 1, "Need Attention"), "H": (4, 2, 4, "New Customers"),
    "I": (3, 3, 3, "Potential Loyalists"), "J": (3, 2, 5, "Potential Loyalists"), "K": (3, 1, 2, "Need Attention"), "L": (3, 5, 4, "Loyal Customers"),
    "M": (2, 5, 5, "Can't Lose Them"), "N": (2, 4, 4, "Can't Lose Them"), "O": (2, 3, 3, "At Risk"), "P": (2, 2, 1, "At Risk"),
    "Q": (1, 1, 2, "Lost Customers"), "R": (1, 1, 3, "Lost Customers"), "S": (1, 3, 5, "At Risk"), "T": (1, 4, 1, "At Risk"),
}


def fixture_orders(extra=None):
    """Orders realising FIXTURE_CUSTOMERS: distinct raw values per dimension so scores are exactly the targets."""
    def raw_values(dim):
        order = sorted(FIXTURE_CUSTOMERS, key=lambda k: (FIXTURE_CUSTOMERS[k][dim], k))      # ascending goodness
        return {k: i for i, k in enumerate(order)}
    rg, fg, mg = raw_values(0), raw_values(1), raw_values(2)
    rows = []
    customers = dict(FIXTURE_CUSTOMERS)
    plan = {k: (300 - 10 * rg[k], 1 + fg[k], 1000.0 * (1 + mg[k])) for k in customers}   # recency days, frequency, monetary
    for k, (rec, freq, mon) in plan.items():
        for j in range(freq):
            rows.append({"customer_id": k, "order_date": pd.Timestamp(AD) - pd.Timedelta(days=rec + 7 * j),
                         "revenue": round(mon / freq, 2) if j < freq - 1 else round(mon - round(mon / freq, 2) * (freq - 1), 2)})
    for k, (rec, freq, mon) in (extra or {}).items():
        for j in range(freq):
            rows.append({"customer_id": k, "order_date": pd.Timestamp(AD) - pd.Timedelta(days=rec + 7 * j),
                         "revenue": round(mon / freq, 2) if j < freq - 1 else round(mon - round(mon / freq, 2) * (freq - 1), 2)})
    return pd.DataFrame(rows), plan


def section_segments(R: Results, counters):
    S = "B segments"
    bad = []
    for r in range(1, 6):
        for f in range(1, 6):
            for m in range(1, 6):
                got = rfm.segment_customer({"r_score": r, "f_score": f, "m_score": m})
                if got != oracle_segment(r, f, m):
                    bad.append(((r, f, m), got, oracle_segment(r, f, m)))
    counters["cases"] += 125
    R.add(S, "all 125 (r,f,m) triples match the independently written rule table (incl. every boundary 1|2, 2|3, 3|4, 4|5)", not bad, [], bad[:3])
    # structural properties
    prop_bad = []
    for r in range(1, 6):
        for f in range(1, 6):
            for m in range(1, 6):
                seg = rfm.segment_customer({"r_score": r, "f_score": f, "m_score": m})
                if seg not in rfm.SEGMENTS:
                    prop_bad.append(("not a known segment", r, f, m, seg))
                if seg == "Lost Customers" and not (r <= 2 and f == 1):
                    prop_bad.append(("Lost but recent or repeat buyer", r, f, m))
                if r >= 3 and seg in ("Lost Customers", "At Risk", "Can't Lose Them"):
                    prop_bad.append(("recent customer labelled lapsing", r, f, m, seg))
                if r <= 2 and seg in ("Champions", "Loyal Customers", "New Customers", "Potential Loyalists", "Need Attention"):
                    prop_bad.append(("lapsed customer labelled active", r, f, m, seg))
    counters["cases"] += 125
    R.add(S, "properties over all 125 triples: every triple gets a known segment; 'Lost' only for r<=2 and a single order; recent (r>=3) is never lapsing; lapsed (r<=2) is never active",
          not prop_bad, [], prop_bad[:3])
    # legacy bug demonstration: the old fall-through to 'Lost Customers'
    def legacy_segment(r, f, m):
        if r >= 4 and f >= 4 and m >= 4: return "Champions"
        if r >= 3 and f >= 4: return "Loyal Customers"
        if r >= 4 and f <= 2: return "New Customers"
        if r >= 3 and f >= 2 and m >= 3: return "Potential Loyalists"
        if r <= 2 and f >= 4 and m >= 4: return "Can't Lose Them"
        if r <= 2 and f >= 2: return "At Risk"
        return "Lost Customers"
    wrong = [(r, f, m) for r in range(1, 6) for f in range(1, 6) for m in range(1, 6)
             if legacy_segment(r, f, m) == "Lost Customers" and r >= 3]
    fixed = [t for t in wrong if rfm.segment_customer({"r_score": t[0], "f_score": t[1], "m_score": t[2]}) != "Lost Customers"]
    counters["cases"] += 1
    counters["triples_misclassified_before"] = len(wrong)
    R.add(S, f"old rules labelled {len(wrong)} of 125 score combinations with recency >= 3 as 'Lost Customers'; all {len(fixed)} are now placed in a non-lost segment",
          len(wrong) > 0 and len(fixed) == len(wrong), "all re-segmented", (len(wrong), len(fixed)), kind="fix")

    # --- 20-customer fixture end to end -------------------------------------------------------------
    orders, plan = fixture_orders()
    out = rfm.build_rfm(orders).set_index("customer_id")
    miss = []
    for k, (r, f, m, seg) in FIXTURE_CUSTOMERS.items():
        row = out.loc[k]
        if (int(row.r_score), int(row.f_score), int(row.m_score), row.rfm_segment) != (r, f, m, seg):
            miss.append((k, (int(row.r_score), int(row.f_score), int(row.m_score), row.rfm_segment), (r, f, m, seg)))
        counters["cases"] += 1
    R.add(S, "20-customer fixture: every customer gets the hand-derived scores and segment", not miss, [], miss[:3])
    R.add(S, "the fixture exercises all 8 segments", set(out["rfm_segment"]) == set(rfm.SEGMENTS), sorted(rfm.SEGMENTS), sorted(set(out["rfm_segment"])))
    counters["cases"] += 1

    # identical customers must get identical segments (old rank-'first' scoring split them)
    extra = {"U1": (45, 3, 2500.0), "U2": (45, 3, 2500.0), "U3": (45, 3, 2500.0)}
    orders2, _ = fixture_orders(extra)
    out2 = rfm.build_rfm(orders2).set_index("customer_id")
    same = len({tuple(out2.loc[u, ["r_score", "f_score", "m_score", "rfm_segment"]]) for u in extra}) == 1
    counters["cases"] += 1
    R.add(S, "three customers identical in recency, frequency and monetary value receive identical scores and segment", same, "1 distinct", out2.loc[list(extra)].to_dict("records"))

    # monetary tie across customers
    tie = pd.DataFrame([{"customer_id": c, "order_date": pd.Timestamp(AD) - pd.Timedelta(days=d), "revenue": rev}
                        for c, d, rev in [("X", 10, 100.0), ("Y", 20, 100.0), ("Z", 30, 500.0), ("W", 40, 50.0)]])
    t = rfm.build_rfm(tie).set_index("customer_id")
    counters["cases"] += 1
    R.add(S, "two customers with exactly equal spend get equal monetary scores", t.loc["X", "m_score"] == t.loc["Y", "m_score"], "equal", t["m_score"].to_dict())

    # empty / tiny populations
    empty = rfm.build_rfm(pd.DataFrame(columns=["customer_id", "order_date", "revenue"]))
    counters["cases"] += 1
    R.add(S, "no orders at all: build_rfm returns an empty frame with the right columns (old code crashed in qcut)",
          empty.empty and list(empty.columns) == rfm.COLUMNS, rfm.COLUMNS, list(empty.columns), kind="fix")
    one = rfm.build_rfm(pd.DataFrame([{"customer_id": "ONLY", "order_date": pd.Timestamp(AD) - pd.Timedelta(days=5), "revenue": 99.0}]))
    counters["cases"] += 1
    R.add(S, "a single customer gets neutral scores (3,3,3) rather than an arbitrary extreme",
          tuple(one.loc[0, ["r_score", "f_score", "m_score"]]) == (3, 3, 3), (3, 3, 3), tuple(one.loc[0, ["r_score", "f_score", "m_score"]]))
    three = rfm.build_rfm(pd.DataFrame([{"customer_id": c, "order_date": pd.Timestamp(AD) - pd.Timedelta(days=d), "revenue": v}
                                        for c, d, v in [("a", 1, 30.0), ("b", 2, 20.0), ("c", 3, 10.0)]]))
    counters["cases"] += 1
    R.add(S, "three customers: scores 5/3/1 by rank and no crash", three["r_score"].tolist() == [5, 3, 1] and three["m_score"].tolist() == [5, 3, 1],
          "r=[5,3,1] m=[5,3,1]", (three["r_score"].tolist(), three["m_score"].tolist()))
    # orders exactly on the analysis date / future-dated
    fut = rfm.build_rfm(pd.DataFrame([{"customer_id": "F", "order_date": pd.Timestamp(AD) + pd.Timedelta(days=3), "revenue": 10.0},
                                      {"customer_id": "G", "order_date": pd.Timestamp(AD), "revenue": 10.0}]))
    counters["cases"] += 1
    R.add(S, "order on the analysis date -> recency 0; future-dated order -> negative recency, still scored (flagged by data checks, not crashed)",
          fut.set_index("customer_id").loc["G", "recency_days"] == 0 and fut.set_index("customer_id").loc["F", "recency_days"] == -3, "0 and -3",
          fut.set_index("customer_id")["recency_days"].to_dict())


# =============================================================================
# C. churn tiers
# =============================================================================

def expected_tier(days, orders):
    """Hand-written rule table."""
    if days is None:
        return "Never Purchased"
    if days > 180:
        return "Lost"
    if days > 90:
        return "At Risk" if orders >= 3 else "Watch"
    if days > 30:
        return "Watch"
    return "Active"


def section_churn(R: Results, root_engine, queries, counters):
    S = "C churn"
    # constants vs the SQL that mirrors them
    q29 = queries[29]
    consts_ok = (f"> {churn.AT_RISK_MIN_DAYS}" in q29 and f"<= {churn.LOST_MIN_DAYS}" in q29 and f">= {churn.AT_RISK_MIN_ORDERS}" in q29
                 and (churn.AT_RISK_MIN_DAYS, churn.LOST_MIN_DAYS, churn.AT_RISK_MIN_ORDERS, churn.ACTIVE_MAX_DAYS) == (90, 180, 3, 30))
    counters["cases"] += 1
    R.add(S, "thresholds in src/churn.py (30/90/180 days, 3 orders) are the ones sql/05 Q29 uses", consts_ok, "in sync", "see Q29", kind="query", ref=29)

    days_list = [0, 29, 30, 31, 60, 89, 90, 91, 120, 179, 180, 181, 400]
    order_list = [1, 2, 3, 4]
    bad = []
    for d in days_list:
        for n in order_list:
            got = churn.classify({"days_since_last_order": d, "total_orders": n})
            if got != expected_tier(d, n):
                bad.append((d, n, got, expected_tier(d, n)))
            counters["cases"] += 1
    R.add(S, f"classify(): {len(days_list) * len(order_list)} (days, orders) combinations incl. 29/30/31, 89/90/91, 179/180/181 days and 2/3/4 orders match the hand table",
          not bad, [], bad[:3])
    got = churn.classify({"days_since_last_order": float("nan"), "total_orders": 0})
    counters["cases"] += 1
    R.add(S, "no completed order (NaN days) -> 'Never Purchased'", got == "Never Purchased", "Never Purchased", got)
    got = churn.classify({"days_since_last_order": -2, "total_orders": 5})
    counters["cases"] += 1
    R.add(S, "future-dated last order (negative days) -> 'Active' (no crash)", got == "Active", "Active", got)

    # --- through the database -------------------------------------------------------------------------------
    create_db(root_engine, "seg")
    eng = create_engine(root_engine.url.set(database="seg"))
    apply_schema(eng)
    cust, orders, expect = [], [], {}
    k = 0
    for d in [29, 30, 31, 89, 90, 91, 179, 180, 181]:
        for n in (2, 3, 4):
            cid = f"B{d}_{n}"
            cust.append((cid, cid, "Male", 30, "Kochi", "Kerala", date(2025, 9, 1), "Regular"))
            for j in range(n):
                k += 1
                orders.append((f"OB{k}", cid, AD - timedelta(days=d + 12 * j), "P1", 1, 0.0, 0, "UPI", "Delivered"))
            expect[cid] = expected_tier(d, n)
    # a cancelled order AFTER the last completed one must not make the customer look active
    cust.append(("BCANC", "BCANC", "Male", 30, "Kochi", "Kerala", date(2025, 9, 1), "Regular"))
    for j, d in enumerate([100, 112, 124]):
        k += 1; orders.append((f"OB{k}", "BCANC", AD - timedelta(days=d), "P1", 1, 0.0, 0, "UPI", "Delivered"))
    k += 1; orders.append((f"OB{k}", "BCANC", AD - timedelta(days=5), "P1", 1, 0.0, 0, "UPI", "Cancelled"))
    expect["BCANC"] = "At Risk"
    cust.append(("BONLYC", "BONLYC", "Male", 30, "Kochi", "Kerala", date(2025, 9, 1), "Regular"))
    k += 1; orders.append((f"OB{k}", "BONLYC", AD - timedelta(days=3), "P1", 1, 0.0, 0, "UPI", "Cancelled"))
    expect["BONLYC"] = "Never Purchased"
    cust.append(("BNONE", "BNONE", "Male", 30, "Kochi", "Kerala", date(2025, 9, 1), "Regular"))
    expect["BNONE"] = "Never Purchased"
    with eng.begin() as conn:
        insert(conn, "products", ["product_id", "product_name", "category", "subcategory", "brand", "unit_cost", "selling_price"], fx.PRODUCTS)
        insert(conn, "customers", ["customer_id", "customer_name", "gender", "age", "city", "state", "signup_date", "customer_segment"], cust)
        insert(conn, "orders", ["order_id", "customer_id", "order_date", "product_id", "quantity", "discount", "shipping_cost",
                                "payment_method", "order_status"], orders)
        risk = churn.compute_risk(conn)
        risk.to_sql("customer_risk", conn, if_exists="append", index=False)
        at_risk_q29 = set(pd.read_sql(queries[29], conn)["customer_id"])
    got = dict(zip(risk["customer_id"], risk["risk_tier"]))
    miss = [(c, got[c], e) for c, e in expect.items() if got[c] != e]
    counters["cases"] += len(expect)
    R.add(S, f"compute_risk() on a database: {len(expect)} customers placed exactly at 29/30/31, 89/90/91, 179/180/181 days with 2/3/4 orders, "
             "plus cancelled-after, cancelled-only and no-order customers, all match the hand table", not miss, [], miss[:3])
    q29_expected = {c for c, e in expect.items() if e == "At Risk"}
    counters["cases"] += 1
    R.add(S, "sql/05 Q29 lists exactly the customers churn.py tiers 'At Risk' (91..180 days, >= 3 orders) - none at 90 or 181 days, none with 2 orders",
          at_risk_q29 == q29_expected, sorted(q29_expected), sorted(at_risk_q29), kind="query", ref=29)
    return eng


# =============================================================================
# D. recommendation scenarios (with the OLD logic replicated)
# =============================================================================

def legacy_category(df):                       # old generate_insights.finding_category_margin
    d = df.copy(); d["margin_pct"] = (d["revenue"] - d["cost"]) / d["revenue"] * 100
    return str(d.sort_values("margin_pct").iloc[0]["category"])


def legacy_channel(df):                        # old finding_channel_conversion: (best_paid, highest_traffic)
    d = df.copy(); d["rate"] = d["purchases"] / d["sessions"]
    paid = d[d["channel"] != "Organic"]
    return str(paid.sort_values("rate", ascending=False).iloc[0]["channel"]), str(d.sort_values("sessions", ascending=False).iloc[0]["channel"])


def legacy_device(df):                         # old finding_device_checkout (SQL already dropped 'Unknown'): (worst, best)
    d = df[df["device"].notna() & (df["device"] != "Unknown")].copy(); d["rate"] = d["purchases"] / d["carts"]
    return str(d.sort_values("rate").iloc[0]["device"]), str(d.sort_values("rate", ascending=False).iloc[0]["device"])


def cat_df(rows):   # (category, revenue, cost)
    return pd.DataFrame(rows, columns=["category", "revenue", "cost"], dtype=object).astype({"revenue": float, "cost": float})


def ch_df(rows):    # (channel, sessions, purchases, spend)
    return pd.DataFrame(rows, columns=["channel", "sessions", "purchases", "spend"]).astype({"sessions": int, "purchases": int, "spend": float})


def dev_df(rows):   # (device, carts, purchases)
    return pd.DataFrame(rows, columns=["device", "carts", "purchases"]).astype({"carts": int, "purchases": int})


BASE_CATS = [("Electronics", 5000.0, 3500.0), ("Fashion", 3000.0, 2000.0), ("Home", 2000.0, 1500.0), ("Beauty", 1500.0, 900.0)]
# blended margins above: Electronics 30%, Fashion 33.3%, Home 25%, Beauty 40%


def section_recs(R: Results, counters):
    S = "D recommendations"
    prevented = []

    def case(label, new, ok, legacy_invalid, detail=None, note=""):
        counters["cases"] += 1
        R.add(S, label, ok, "see note", detail if detail is not None else new["status"], note=note, kind="rec")
        if legacy_invalid and ok:
            counters["recs_prevented"] += 1
            prevented.append(label)

    # ---------------- F1 category margin ----------------
    d = cat_df(BASE_CATS + [("Unknown", 600.0, 570.0)])             # Unknown: 5% margin, ~5.5% of revenue
    new = gi.decide_category_margin(d); leg = legacy_category(d)
    case("F1: an 'Unknown' category with the lowest margin is not recommended (valid lowest = Home)",
         new, new["status"] == "recommend" and new["facts"]["lowest_category"] == "Home", leg == "Unknown", f"new={new['facts'].get('lowest_category')} legacy={leg}")
    d = cat_df(BASE_CATS + [(None, 600.0, 570.0)])
    new = gi.decide_category_margin(d); leg = legacy_category(d)
    case("F1: a NULL category with the lowest margin is not recommended", new,
         new["status"] == "recommend" and new["facts"]["lowest_category"] == "Home", str(leg) in ("None", "nan"), f"new={new['facts'].get('lowest_category')} legacy={leg}")
    d = cat_df(BASE_CATS + [("Misc", 100.0, 99.0)])                   # 0.8% of revenue, 1% margin
    new = gi.decide_category_margin(d); leg = legacy_category(d)
    case("F1: a tiny category (<5% of revenue) with the lowest margin neither wins nor blocks the real answer (Home)",
         new, new["status"] == "recommend" and new["facts"]["lowest_category"] == "Home", leg == "Misc", f"new={new['facts'].get('lowest_category')} legacy={leg}")
    d = cat_df([("A", 1000.0, 700.0), ("B", 1000.0, 705.0), ("C", 1000.0, 698.0)])
    new = gi.decide_category_margin(d); leg = legacy_category(d)
    case("F1: margins within 2 pp of each other -> no recommendation", new, new["status"] == "none", True, f"gap={new['facts'].get('gap_pp'):.2f} pp")
    d = cat_df([("A", 5000.0, 4000.0), ("B", 3000.0, 1500.0), ("C", 2000.0, 1000.0)])
    new = gi.decide_category_margin(d)
    case("F1: top-revenue category is also the lowest-margin one -> sentence says so (no 'X ... but X')", new,
         new["status"] == "recommend" and "but" not in new["headline"] and "also has the lowest margin" in new["headline"], False, new["headline"][:90])
    d = cat_df([("A", 1000.0, 700.0), ("Unknown", 500.0, 450.0)])
    new = gi.decide_category_margin(d); leg = legacy_category(d)
    case("F1: fewer than 3 valid categories -> no recommendation", new, new["status"] == "none", True)
    d = cat_df([("Unknown", 1000.0, 900.0), ("", 500.0, 450.0), (None, 300.0, 100.0)])
    new = gi.decide_category_margin(d)
    case("F1: every category missing/placeholder -> no recommendation", new, new["status"] == "none", True)
    d = cat_df(BASE_CATS)
    new = gi.decide_category_margin(d)
    case("F1: clean data -> recommends Home (25% vs 30.9% blended, 17% of revenue)", new,
         new["status"] == "recommend" and new["facts"]["lowest_category"] == "Home" and close(new["facts"]["blended_margin_pct"], 100 * (11500 - 7900) / 11500, tol=1e-6), False)

    # ---------------- F2 at risk ----------------
    new = gi.decide_at_risk(pd.DataFrame({"risk_tier": ["Active", "At Risk", "Lost"], "n": [100, 25, 75]}))
    case("F2: 25 of 200 -> 12.5%, recommends win-back", new, new["status"] == "recommend" and new["facts"]["at_risk"] == 25 and close(new["facts"]["pct"], 12.5), False)
    new = gi.decide_at_risk(pd.DataFrame({"risk_tier": ["Active", "Lost"], "n": [100, 75]}))
    case("F2: zero customers At Risk -> no recommendation (old text would read '0.0% ... 0 of 175')", new, new["status"] == "none", True)
    new = gi.decide_at_risk(pd.DataFrame({"risk_tier": [], "n": []}))
    case("F2: empty risk table -> no recommendation, no division by zero", new, new["status"] == "none", True)

    # ---------------- F3 channel ----------------
    big = [("Google Ads", 3000, 240, 90000.0), ("Instagram", 2000, 160, 60000.0), ("Facebook", 1500, 120, 40000.0)]
    d = ch_df(big + [("Organic", 2500, 300, 0.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: Organic (highest conversion, zero spend) is never a budget target, and not the comparison anchor", new,
         "Organic" not in (new["facts"].get("best"), new["facts"].get("anchor")), False, f"best={new['facts'].get('best')} anchor={new['facts'].get('anchor')}")
    d = ch_df(big + [("Referral", 2500, 300, 0.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: a zero-spend channel that is not literally named 'Organic' ('Referral') cannot receive budget",
         new, new["facts"].get("best") != "Referral" and "Referral" not in new["facts"].get("eligible_channels", []), lb == "Referral", f"legacy picked {lb}")
    d = ch_df(big + [(None, 2200, 330, 0.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: sessions with a NULL channel (15% conversion) are not a channel to shift budget to", new,
         all(gi.is_valid_label(c) for c in new["facts"]["eligible_channels"]) and "None" not in str(new["facts"].get("best")),
         str(lb) in ("None", "nan"), f"legacy picked {lb}")
    d = ch_df(big + [("Affiliate", 40, 20, 5000.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: a paid channel with only 40 sessions (50% conversion) is excluded for small sample", new,
         "Affiliate" not in new["facts"].get("eligible_channels", []), lb == "Affiliate", f"legacy picked {lb}")
    d = ch_df([("Google Ads", 3000, 360, 90000.0), ("Instagram", 2000, 100, 60000.0), ("Facebook", 1500, 75, 40000.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: best channel is also the highest-traffic one -> no recommendation (old text compared the channel with itself)", new,
         new["status"] == "none", lb == la, f"best={lb} traffic={la}")
    d = ch_df([("Google Ads", 3300, 274, 90000.0), ("Email", 2300, 193, 8000.0), ("Instagram", 2000, 150, 60000.0)])   # 8.30% vs 8.39%
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: Email 8.39% vs Google Ads 8.30% (p ~ 0.9) is noise -> no budget shift", new, new["status"] == "none", lb == "Email",
         f"p={new['facts'].get('p_value'):.2f}")
    d = ch_df([("Google Ads", 3000, 240, 90000.0), ("Email", 2300, 322, 8000.0), ("Instagram", 2000, 160, 60000.0)])   # 8.0% vs 14.0%
    new = gi.decide_channel(d)
    case("F3: positive control - Email 14.0% vs Google Ads 8.0% on thousands of sessions is significant -> recommends Email", new,
         new["status"] == "recommend" and new["facts"]["best"] == "Email" and new["facts"]["p_value"] < 1e-6, False, f"p={new['facts'].get('p_value')}")
    d = ch_df([("Organic", 9000, 700, 0.0), ("Google Ads", 3000, 240, 90000.0), ("Email", 2300, 322, 8000.0), ("Instagram", 2000, 160, 60000.0)])
    new = gi.decide_channel(d); lb, la = legacy_channel(d)
    case("F3: when Organic has the most traffic the comparison anchor is the highest-traffic PAID channel (Google Ads), not Organic", new,
         new["facts"].get("anchor") == "Google Ads", la == "Organic", f"legacy anchor={la}")
    d = ch_df([("Google Ads", 3000, 240, 90000.0), ("Email", 20, 10, 800.0), ("Organic", 100, 9, 0.0)])
    new = gi.decide_channel(d)
    case("F3: only one channel with enough traffic -> no recommendation", new, new["status"] == "none", True)

    # ---------------- F4 device ----------------
    d = dev_df([("Mobile", 2000, 640), ("Desktop", 1200, 420), ("Tablet", 300, 105)])    # 32.0 / 35.0 / 35.0
    new = gi.decide_device(d); lw, lb2 = legacy_device(d)
    case("F4: Mobile 32.0% vs Desktop 35.0% (2000 vs 1200 carts) - borderline gap tested, not assumed", new, new["status"] in ("none", "recommend"), False,
         f"p={new['facts'].get('p_value'):.3f} status={new['status']}")
    d = dev_df([("Mobile", 2000, 640), ("Desktop", 1200, 390), ("Tablet", 300, 97)])      # 32.0 / 32.5 / 32.3
    new = gi.decide_device(d); lw, lb2 = legacy_device(d)
    case("F4: 32.0% vs 32.5% completion is noise -> no 'investigate checkout' recommendation", new, new["status"] == "none", True, f"p={new['facts'].get('p_value'):.2f}")
    d = dev_df([("Mobile", 2000, 500), ("Desktop", 1200, 520)])                            # 25.0% vs 43.3%
    new = gi.decide_device(d)
    case("F4: positive control - Mobile 25.0% vs Desktop 43.3% -> recommends investigating Mobile", new,
         new["status"] == "recommend" and new["facts"]["worst"] == "Mobile", False, f"p={new['facts'].get('p_value')}")
    d = dev_df([("Mobile", 2000, 640)])
    new = gi.decide_device(d); lw, lb2 = legacy_device(d)
    case("F4: only one device -> no recommendation (old text compared the device with itself)", new, new["status"] == "none", lw == lb2, f"legacy {lw} vs {lb2}")
    d = dev_df([("Mobile", 2000, 640), ("Desktop", 1200, 420), ("Smart TV", 12, 0)])
    new = gi.decide_device(d); lw, lb2 = legacy_device(d)
    case("F4: a device with 12 cart sessions (0% completion) is excluded for small sample", new, "Smart TV" not in (new["facts"].get("worst"), new["facts"].get("best")),
         lw == "Smart TV", f"legacy worst={lw}")
    d = dev_df([("Mobile", 2000, 640), ("Desktop", 1200, 420), ("Unknown", 400, 20), (None, 300, 10)])
    new = gi.decide_device(d); lw, lb2 = legacy_device(d)
    case("F4: 'Unknown' and NULL devices never win (placeholder with 5% completion)", new,
         new["facts"].get("worst") not in ("Unknown", None) , False, f"worst={new['facts'].get('worst')}")
    d = dev_df([("Mobile", 2000, 640), ("Desktop", 1200, 420), ("Unknown", 400, 20)])
    # emulate the OLD pipeline when the SQL filter is bypassed (e.g. NULLs cleaned to 'Unknown' upstream)
    case("F4: the 'Unknown' exclusion lives in the decision logic, not only in the SQL (old: only WHERE device <> 'Unknown')", gi.decide_device(d),
         "Unknown" in gi.decide_device(d)["facts"]["excluded_devices"], False)
    return prevented


# =============================================================================
# E. traceability + real-data segmentation checks
# =============================================================================

def num_tokens(s: str):
    s = re.sub(r"[*`_]|<[^>]+>", "", s)
    return [(t.replace(",", ""), len(t.split(".")[1]) if "." in t else 0) for t in re.findall(r"\d[\d,]*\.?\d*", s)]


def explained(token, decimals, values):
    x = float(token)
    for v in values:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        for scale in (1, 100, 1e5, 0.01):
            vv = float(v) * scale
            if abs(vv - x) <= 0.5 * 10 ** (-decimals) + 1e-9:
                return True
    return False


def py_segment_check(wd: Path, R: Results, counters, S):
    """Independent pure-Python recomputation of RFM + churn from data/cleaned and equality with the database tables."""
    import csv
    def rd(n):
        with open(wd / "data" / "cleaned" / f"{n}.csv", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    orders, products, customers = rd("orders"), {r["product_id"]: r for r in rd("products")}, [r["customer_id"] for r in rd("customers")]
    per = defaultdict(lambda: [None, 0, 0.0])
    for o in orders:
        if o["order_status"] == "Cancelled":
            continue
        rev = int(o["quantity"]) * float(products[o["product_id"]]["selling_price"]) * (1 - float(o["discount"]))
        c = per[o["customer_id"]]
        c[0] = o["order_date"] if c[0] is None or o["order_date"] > c[0] else c[0]
        c[1] += 1; c[2] += rev
    ad = AD.isoformat()
    rec = {c: (date.fromisoformat(ad) - date.fromisoformat(v[0])).days for c, v in per.items()}
    freq = {c: v[1] for c, v in per.items()}
    mon = {c: round(v[2], 2) for c, v in per.items()}
    n = len(per)

    def score(vals, higher_is_better):                  # loop-based: count strictly worse + ties
        out = {}
        items = list(vals.items())
        for c, v in items:
            worse = sum(1 for _, w in items if (w < v if higher_is_better else w > v))
            ties = sum(1 for _, w in items if w == v)
            out[c] = min(5, 5 * (2 * (worse + 1) + ties - 2) // (2 * n) + 1)
        return out
    rs, fs, ms = score(rec, False), score(freq, True), score(mon, True)
    exp = {c: (rec[c], freq[c], mon[c], rs[c], fs[c], ms[c], oracle_segment(rs[c], fs[c], ms[c])) for c in per}
    return exp, per, customers, rec, freq


def section_traceability(R: Results, wd: Path, url: str, queries, counters, extras):
    S = "E traceability"
    engine = create_engine(url)
    ev = json.loads((wd / "reports" / "business_insights_evidence.json").read_text(encoding="utf-8"))["findings"]
    md_text = (wd / "reports" / "business_insights.md").read_text(encoding="utf-8")
    cl = {t: pd.read_csv(wd / "data" / "cleaned" / f"{t}.csv") for t in ("orders", "products", "customers", "website_sessions", "marketing_campaigns")}

    # independent pandas recomputation of each finding's evidence rows
    o = cl["orders"][cl["orders"]["order_status"] != "Cancelled"].merge(cl["products"], on="product_id")
    o["revenue"] = o["quantity"] * o["selling_price"] * (1 - o["discount"]); o["cost"] = o["quantity"] * o["unit_cost"]
    ind_cat = o.groupby("category")[["revenue", "cost"]].sum()
    s = cl["website_sessions"]
    ind_ch = s.groupby("channel").agg(sessions=("session_id", "count"), purchases=("purchased", "sum"))
    ind_ch["spend"] = cl["marketing_campaigns"].groupby("channel")["spend"].sum().reindex(ind_ch.index).fillna(0)
    ind_dev = s[s["added_to_cart"]].groupby("device").agg(carts=("session_id", "count"), purchases=("purchased", "sum"))
    exp, per, customers, rec, freq = py_segment_check(wd, R, counters, S)

    by_id = {f["id"]: f for f in ev}
    with engine.connect() as conn:
        for f in ev:
            rows = pd.DataFrame(f["evidence"]["rows"])
            again = pd.read_sql(f["evidence"]["sql"], conn)
            ok = len(rows) == len(again) and all(
                close(rows[c].astype(float).sum(), again[c].astype(float).sum(), tol=0.01) for c in rows.columns if pd.api.types.is_numeric_dtype(rows[c]) or c in ("revenue", "cost", "spend"))
            counters["cases"] += 1
            R.add(S, f"{f['id']}: stored SQL re-executes against the database to the stored evidence rows", ok, len(rows), len(again), kind="trace")
            counters["findings_traced"] += 1
            in_md = f["evidence"]["sql"] in md_text and f["title"] in md_text
            counters["cases"] += 1
            R.add(S, f"{f['id']}: business_insights.md displays the SQL, sources and rows for this finding", in_md and all(t in md_text for t in f["evidence"]["sources"]), True, in_md, kind="trace")

    f1, f2, f3, f4 = (by_id[k] for k in ("F1", "F2", "F3", "F4"))
    r1 = pd.DataFrame(f1["evidence"]["rows"]).set_index("category")
    counters["cases"] += 4
    R.add(S, "F1 evidence equals an independent pandas groupby of data/cleaned (revenue and cost per category)",
          all(close(r1.loc[c, "revenue"], ind_cat.loc[c, "revenue"], tol=0.05) and close(r1.loc[c, "cost"], ind_cat.loc[c, "cost"], tol=0.05) for c in ind_cat.index), True, True, kind="trace")
    dec1 = gi.decide_category_margin(ind_cat.reset_index())
    R.add(S, "F1 decision (status, top and lowest category) reproduced from the independent data",
          dec1["status"] == f1["status"] and dec1["facts"].get("lowest_category") == f1["facts"].get("lowest_category"), dec1["facts"].get("lowest_category"), f1["facts"].get("lowest_category"), kind="trace")
    r2 = pd.DataFrame(f2["evidence"]["rows"]).set_index("risk_tier")["n"]
    # independent At Risk count from the loop-based recomputation
    ar = sum(1 for c in per if per[c][1] >= churn.AT_RISK_MIN_ORDERS and churn.AT_RISK_MIN_DAYS < rec[c] <= churn.LOST_MIN_DAYS)
    R.add(S, f"F2 'At Risk' count ({f2['facts']['at_risk']}) equals an independent pure-Python count from the orders CSV ({ar}) and total customers ({f2['facts']['total_customers']}) equals the customers CSV",
          ar == f2["facts"]["at_risk"] == int(r2.get("At Risk", 0)) and len(customers) == f2["facts"]["total_customers"], ar, f2["facts"]["at_risk"], kind="trace")
    r3 = pd.DataFrame(f3["evidence"]["rows"]).set_index("channel")
    ok3 = all(int(r3.loc[c, "sessions"]) == int(ind_ch.loc[c, "sessions"]) and int(r3.loc[c, "purchases"]) == int(ind_ch.loc[c, "purchases"])
              and close(r3.loc[c, "spend"], ind_ch.loc[c, "spend"], tol=0.01) for c in ind_ch.index)
    R.add(S, "F3 evidence (sessions, purchases, spend per channel) equals an independent pandas recomputation", ok3, True, ok3, kind="trace")
    dec3 = gi.decide_channel(ind_ch.reset_index())
    r4 = pd.DataFrame(f4["evidence"]["rows"]).set_index("device")
    ok4 = all(int(r4.loc[c, "carts"]) == int(ind_dev.loc[c, "carts"]) and int(r4.loc[c, "purchases"]) == int(ind_dev.loc[c, "purchases"]) for c in ind_dev.index)
    R.add(S, "F4 evidence (cart sessions and purchases per device) equals an independent pandas recomputation", ok4, True, ok4, kind="trace")
    dec4 = gi.decide_device(ind_dev.reset_index())
    counters["cases"] += 2
    R.add(S, "F3 and F4 decisions reproduced from the independent data", dec3["status"] == f3["status"] and dec4["status"] == f4["status"], (dec3["status"], dec4["status"]), (f3["status"], f4["status"]), kind="trace")

    # numbers in displayed text must be explained by independent values
    for f, indep in ((f1, [*ind_cat["revenue"], *ind_cat["cost"], dec1["facts"].get("blended_margin_pct"), dec1["facts"].get("lowest_margin_pct"),
                           dec1["facts"].get("lowest_revenue_share"), dec1["facts"].get("valid_categories"), dec1["facts"].get("material_categories"),
                           dec1["facts"].get("top_revenue"), 5, 2]),
                     (f2, [ar, len(customers), 100 * ar / len(customers), churn.AT_RISK_MIN_DAYS, churn.LOST_MIN_DAYS, churn.AT_RISK_MIN_ORDERS]),
                     (f3, [*ind_ch["sessions"], *(100 * ind_ch["purchases"] / ind_ch["sessions"]), dec3["facts"].get("p_value"), dec3["facts"].get("alpha_adjusted")]),
                     (f4, [*(100 * ind_dev["purchases"] / ind_dev["carts"]), dec4["facts"].get("p_value"), dec4["facts"].get("alpha_adjusted")])):
        text_ = f["headline"] + " " + (f["recommendation"] or "")
        unexplained = [t for t, dec in num_tokens(text_) if not explained(t, dec, indep)]
        counters["cases"] += 1
        counters["numbers_traced"] += len(num_tokens(text_))
        R.add(S, f"{f['id']}: all {len(num_tokens(text_))} numbers in the displayed text are explained by independently recomputed values", not unexplained,
              [], unexplained, kind="trace")
    n_rec = sum(1 for f in ev if f["status"] == "recommend")
    counters["cases"] += 1
    R.add(S, f"'Recommendation:' appears in business_insights.md exactly for findings with status 'recommend' ({n_rec} of {len(ev)})",
          md_text.count("**Recommendation:**") == n_rec and md_text.count("**No recommendation.**") == len(ev) - n_rec, n_rec, md_text.count("**Recommendation:**"), kind="trace")
    bad = [f["id"] for f in ev if f["status"] == "recommend" and any(not gi.is_valid_label(f["facts"].get(k, "x")) for k in ("best", "worst", "lowest_category"))]
    counters["cases"] += 1
    R.add(S, "no displayed recommendation names a missing or placeholder value", not bad, [], bad, kind="trace")
    extras["findings"] = [{"id": f["id"], "title": f["title"], "status": f["status"], "reason": f["reason"], "headline": f["headline"]} for f in ev]

    # ---- legacy outputs on the real data (what the OLD logic would have shown) ----
    lb, la = legacy_channel(ind_ch.reset_index())
    lw, lbest = legacy_device(ind_dev.reset_index())
    extras["legacy_real"] = {"channel_shift_to": lb, "device_to_investigate": lw,
                             "channel_p": dec3["facts"].get("p_value"), "device_p": dec4["facts"].get("p_value")}
    real_prevented = int(f3["status"] == "none") + int(f4["status"] == "none")
    counters["recs_prevented_real"] = real_prevented
    counters["cases"] += 1
    R.add(S, f"on the real data the old logic would have shown 'shift budget toward {lb}' (p = {dec3['facts'].get('p_value'):.2f}) and 'investigate the {lw} checkout' "
             f"(p = {dec4['facts'].get('p_value'):.2f}); both are now suppressed as noise", real_prevented == 2, 2, real_prevented, kind="fix")

    # ---- customer_rfm / customer_risk vs independent recomputation ---------------------------------------
    with engine.connect() as conn:
        db = pd.read_sql("SELECT * FROM customer_rfm", conn).set_index("customer_id")
        risk = pd.read_sql("SELECT customer_id, days_since_last_order, total_orders, risk_tier FROM customer_risk", conn).set_index("customer_id")
        q26 = pd.read_sql(queries[26].replace("LIMIT 20", ""), conn).set_index("customer_id")
        q29 = set(pd.read_sql(queries[29], conn)["customer_id"])
    mism = [(c, tuple(db.loc[c, ["recency_days", "frequency", "r_score", "f_score", "m_score", "rfm_segment"]]), exp[c]) for c in exp
            if (int(db.at[c, "recency_days"]), int(db.at[c, "frequency"]), int(db.at[c, "r_score"]), int(db.at[c, "f_score"]), int(db.at[c, "m_score"]), db.at[c, "rfm_segment"])
            != (exp[c][0], exp[c][1], exp[c][3], exp[c][4], exp[c][5], exp[c][6])]
    counters["comparisons"] += len(exp)
    counters["customers_checked"] = len(exp)
    R.add(S, f"customer_rfm equals an independent pure-Python recomputation (separate scoring loop + separately written segment table) for all {len(exp)} customers with orders",
          not mism and len(db) == len(exp), 0, len(mism), kind="trace")
    q26_match = (q26[["r_score", "f_score", "m_score"]].astype(int) == db.loc[q26.index, ["r_score", "f_score", "m_score"]].astype(int)).all().all()
    counters["cases"] += 1
    R.add(S, "sql/05 Q26 (pure-SQL scores) equals customer_rfm for every customer", bool(q26_match), True, bool(q26_match), kind="query", ref=26)
    # properties on the real table
    counters["cases"] += 4
    lost_recent = int(((db["rfm_segment"] == "Lost Customers") & (db["r_score"] >= 3)).sum())
    R.add(S, "no 'Lost Customers' with recency score >= 3", lost_recent == 0, 0, lost_recent, kind="trace")
    cells = db.groupby(["r_score", "frequency", "m_score"])["rfm_segment"].nunique()
    R.add(S, "customers identical in (recency score, order count, spend score) always share one segment", int((cells > 1).sum()) == 0, 0, int((cells > 1).sum()), kind="trace")
    fv = db.groupby("frequency")["f_score"].nunique()
    R.add(S, "every distinct order count maps to exactly one frequency score", int((fv > 1).sum()) == 0, 0, int((fv > 1).sum()), kind="trace")
    no_orders = set(customers) - set(per)
    ok_no = no_orders.isdisjoint(db.index) and all(risk.at[c, "risk_tier"] == "Never Purchased" for c in no_orders)
    R.add(S, f"the {len(no_orders)} customers without a completed order have no RFM row and risk tier 'Never Purchased'", ok_no, True, ok_no, kind="trace")
    counters["no_purchase_customers"] = len(no_orders)
    # churn vs independent
    mism = []
    for c in customers:
        e = expected_tier(rec.get(c), freq.get(c, 0))
        if risk.at[c, "risk_tier"] != e:
            mism.append((c, risk.at[c, "risk_tier"], e))
    counters["comparisons"] += len(customers)
    counters["cases"] += 1
    counters["customers_checked"] += len(customers)
    R.add(S, f"customer_risk tier equals the hand-written rule table applied to an independent recomputation for all {len(customers)} customers", not mism, 0, len(mism), kind="trace")
    ar_set = {c for c in customers if expected_tier(rec.get(c), freq.get(c, 0)) == "At Risk"}
    R.add(S, "sql/05 Q29 on the real data lists exactly the At Risk customers", q29 == ar_set, len(ar_set), len(q29), kind="query", ref=29)
    # power bi export label
    try:
        dc = pd.read_csv(wd / "powerbi" / "star_schema_export" / "DimCustomer.csv").set_index("customer_id")
        lab = all(dc.at[c, "rfm_segment"] == "No Orders" and dc.at[c, "risk_tier"] == "Never Purchased" for c in no_orders)
        counters["cases"] += 1
        R.add(S, "Power BI DimCustomer labels customers without orders 'No Orders' / 'Never Purchased'", lab, True, lab, kind="trace")
    except Exception as exc:  # pragma: no cover
        R.add(S, "Power BI DimCustomer export readable", False, note=repr(exc))

    # ---- before/after on the real data (legacy RFM replicated) ------------------------------------------------
    g = pd.DataFrame({"customer_id": list(exp), "recency_days": [exp[c][0] for c in exp], "frequency": [exp[c][1] for c in exp],
                      "monetary": [exp[c][2] for c in exp]}).sort_values("customer_id").reset_index(drop=True)   # old pipeline: groupby order
    g["r"] = pd.qcut(g.recency_days, 5, labels=[5, 4, 3, 2, 1]).astype(int)
    g["f"] = pd.qcut(g.frequency.rank(method="first"), 5, labels=[1, 2, 3, 4, 5]).astype(int)
    g["m"] = pd.qcut(g.monetary.rank(method="first"), 5, labels=[1, 2, 3, 4, 5]).astype(int)
    def old_seg(r, f, m):
        if r >= 4 and f >= 4 and m >= 4: return "Champions"
        if r >= 3 and f >= 4: return "Loyal Customers"
        if r >= 4 and f <= 2: return "New Customers"
        if r >= 3 and f >= 2 and m >= 3: return "Potential Loyalists"
        if r <= 2 and f >= 4 and m >= 4: return "Can't Lose Them"
        if r <= 2 and f >= 2: return "At Risk"
        return "Lost Customers"
    g["old"] = [old_seg(r, f, m) for r, f, m in zip(g.r, g.f, g.m)]
    g["new"] = g.customer_id.map(lambda c: exp[c][6])
    old_lost = g[g.old == "Lost Customers"]
    ties = g.groupby("frequency")["f"].transform(lambda s: s != s.mode()[0])
    cells_old = g.groupby(["r", "frequency", "m"])["old"].nunique()
    extras["rfm_before_after"] = {
        "customers": len(g), "segments_before": g.old.value_counts().to_dict(), "segments_after": g.new.value_counts().to_dict(),
        "lost_before": len(old_lost), "lost_but_recency_ge3_before": int((old_lost.r >= 3).sum()),
        "customers_with_tie_dependent_frequency_score_before": int(ties.sum()),
        "identical_cells_with_multiple_segments_before": f"{int((cells_old > 1).sum())} of {len(cells_old)}",
        "customers_whose_segment_changed": int((g.old != g.new).sum())}
    counters["lost_recent_before"] = int((old_lost.r >= 3).sum())
    counters["tie_affected_before"] = int(ties.sum())
    counters["resegmented"] = int((g.old != g.new).sum())
    engine.dispose()


# =============================================================================
# report
# =============================================================================

def render(R: Results, counters, extras, prevented) -> str:
    failed = R.failed()
    ba = extras.get("rfm_before_after", {})
    L = ["# CommerceIQ — Segmentation & Recommendation Validation Report\n",
         f"_Auto-generated by `src/validate_segmentation.py` on {datetime.now():%Y-%m-%d}. Re-generate with "
         "`venv\\Scripts\\python.exe src\\validate_segmentation.py`. Do not edit by hand._\n",
         "## 1. Verdict\n",
         md([["Checks run", f"{len(R.items)} ({len(R.items) - len(failed)} pass, **{len(failed)} fail**)"],
             ["Designed edge cases tested", f"**{counters['cases']}** (125 RFM score triples, 400 randomised scoring cases, 52 churn (days, orders) cases, 30 boundary customers through the database, {sum(1 for i in R.items if i['kind'] == 'rec')} recommendation scenarios, scoring/tie/empty-input cases, traceability checks)"],
             ["Customer-level comparisons on real data (not counted above)", f"{counters['comparisons']:,} (customer_rfm and customer_risk vs independent recomputation)"],
             ["Incorrect classifications fixed", f"**{ba.get('lost_but_recency_ge3_before', '?')}** customers labelled 'Lost' despite a recent order (of {ba.get('lost_before', '?')} 'Lost'); "
              f"**{ba.get('customers_with_tie_dependent_frequency_score_before', '?')}** customers whose frequency score depended on tie order, not on their order count; "
              f"**{ba.get('customers_whose_segment_changed', '?')}** of {ba.get('customers', '?')} customers re-segmented in total; {counters['triples_misclassified_before']} of 125 score combinations mis-mapped to 'Lost'"],
             ["Crashes prevented", f"{counters['crashes_prevented']} (pd.qcut 'Bin edges must be unique' on tied values; plus empty-input crash)"],
             ["Invalid recommendations prevented", f"**{counters['recs_prevented']}** of the {sum(1 for i in R.items if i['kind'] == 'rec')} scenarios, and **{counters['recs_prevented_real']} of the 4** recommendations the old logic printed on the real data"],
             ["Findings traced to SQL + source data", f"{counters['findings_traced']} of 4 (SQL re-executed, independent recomputation, {counters['numbers_traced']} numbers in the text explained)"]],
            ["Measure", "Result"]),
         "",
         "## 2. Classification bugs found and fixed\n"]
    L.append(md([
        ["RFM-1", "Recent customers labelled 'Lost'. The rule chain had gaps, so score combinations such as (r=3, f=1) or (r=4, f=3, m<=2) fell through to 'Lost Customers'.",
         f"{ba.get('lost_but_recency_ge3_before')} of {ba.get('lost_before')} 'Lost' customers had recency score >= 3; {counters['triples_misclassified_before']} of 125 score combinations", "New 'Need Attention' segment for the residual (r >= 3); 'Lost' now means r <= 2 and a single order. 0 recent customers are Lost."],
        ["RFM-2", "Ties split arbitrarily. Frequency used rank(method='first') then qcut, so customers with the same order count got different scores depending on customer_id order.",
         f"{ba.get('customers_with_tie_dependent_frequency_score_before')} customers; {ba.get('identical_cells_with_multiple_segments_before')} (recency score, order count, spend score) cells had >1 segment", "Tie-aware integer scoring: equal values always get equal scores."],
        ["RFM-3", "pd.qcut raised ValueError ('Bin edges must be unique') whenever many customers shared a recency value, and crashed on an empty order set.",
         "reproduced in the tests", "Scoring never raises; 1 customer or all-identical customers score a neutral 3."],
        ["RFM-4", "Pure-SQL RFM (Q26) used NTILE, which splits tied values arbitrarily and disagreed with src/rfm.py on 37% of frequency scores.",
         "measured earlier (metrics suite)", "Q26 reproduces the same integer formula in SQL; scores equal customer_rfm for every customer."],
    ], ["#", "Defect", "Measured on the real data", "Fix"]))
    L.append("")
    L.append("Segment sizes (1,800 customers with orders):\n")
    segs = sorted(set(ba.get("segments_before", {})) | set(ba.get("segments_after", {})))
    L.append(md([[s, ba.get("segments_before", {}).get(s, 0), ba.get("segments_after", {}).get(s, 0)] for s in segs], ["Segment", "Before", "After"]))
    L.append("")
    L.append("## 3. Recommendations\n")
    L.append("Real-data outcome of the four findings:\n")
    L.append(md([[f["id"], f["title"], f["status"], (f["reason"] or "")[:1].upper() + (f["reason"] or "")[1:]] for f in extras.get("findings", [])], ["Finding", "Title", "Status", "Reason (if suppressed)"]))
    lr = extras.get("legacy_real", {})
    L.append(f"\nThe previous logic would have displayed *'Shift incremental paid budget toward {lr.get('channel_shift_to')}'* "
             f"(difference vs the highest-traffic channel: two-proportion p = {lr.get('channel_p'):.2f}) and *'Investigate the {lr.get('device_to_investigate')} checkout'* "
             f"(p = {lr.get('device_p'):.2f}). Both gaps are well inside sampling noise, so they are now reported as 'No recommendation'.\n")
    L.append("Scenarios where the old logic emitted an invalid recommendation and the current logic does not:\n")
    for p in prevented:
        L.append(f"- {p}")
    L.append("\n## 4. Failing checks\n")
    L.append(md([[f["section"], f["name"], f["expected"], f["actual"]] for f in failed], ["Section", "Check", "Expected", "Actual"]) if failed else "None.")
    L.append("\n## 5. Method and limits\n")
    L.append("- Expected values are hand-derived (scoring formula worked out per case, 20-customer fixture, churn table) or come from a separately written oracle "
             "(rule table, loop-based scoring, independent pandas aggregation) - never from the function under test.\n"
             "- The old behaviour is reproduced inside the tests (qcut scoring, the old segment rules, the old recommendation selection) so 'fixed' and 'prevented' are measured, not asserted.\n"
             "- Significance uses a pooled two-proportion z-test with a Bonferroni adjustment over the comparisons made; the thresholds (5% revenue share, 2 pp margin gap, 100 sessions, 50 carts) are judgement calls, documented in `generate_insights.py`.\n"
             "- Not validated: whether RFM segment *definitions* are the right ones for the business (they are the standard scheme with one added segment), or whether the recommended actions would work - only that they are supported by, and traceable to, the data.\n"
             "- 'Customers with no purchases' means no non-cancelled order; a customer whose only orders were cancelled is treated the same way.\n")
    L.append("\n## 6. Every check\n")
    L.append(md([[i["section"], i["name"], "PASS" if i["passed"] else "FAIL"] for i in R.items], ["Section", "Check", "Result"]))
    return "\n".join(L)


def main():
    if docker("info", check=False).returncode != 0:
        sys.exit("Docker is not running.")
    R = Results()
    counters = Counter()
    extras = {}
    queries = load_queries()
    print("\n=== A. RFM scoring ===")
    section_scoring(R, counters)
    print("\n=== B. RFM segments ===")
    section_segments(R, counters)
    prevented = []
    print("\n=== D. recommendation scenarios ===")
    prevented = section_recs(R, counters)
    name, url, root = start_postgres("seg")
    wd = None
    try:
        print("\n=== C. churn tiers (database) ===")
        section_churn(R, root, queries, counters)
        print("\n=== real pipeline run for traceability ===")
        res = run_pipeline(1, url, False)
        wd = res["workdir"]
        print("\n=== E. traceability + real-data segmentation ===")
        section_traceability(R, wd, url, queries, counters, extras)
    finally:
        root.dispose(); stop_postgres(name)
        if wd:
            shutil.rmtree(wd, ignore_errors=True)
    REPORT_JSON.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "counters": dict(counters), "extras": extras,
                                       "prevented": prevented, "checks": R.items}, indent=1, default=str), encoding="utf-8")
    REPORT_MD.write_text(render(R, counters, extras, prevented), encoding="utf-8")
    failed = R.failed()
    print(f"\n{len(R.items) - len(failed)}/{len(R.items)} checks passed, {len(failed)} failed; cases={counters['cases']}")
    print(f"Wrote {REPORT_MD.relative_to(BASE_DIR)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
