"""
Runs real queries against the loaded database and writes reports/business_insights.md in the
PDF's Finding/Recommendation format, plus reports/business_insights_evidence.json.

Every number comes from the actual (synthetic) dataset via SQL/pandas - nothing is hand-written -
and every finding carries its EVIDENCE: the exact SQL that was run, the rows it returned, and the
decision rule applied, so a reader can trace any displayed claim back to its source.

A recommendation is only issued when its evidence supports it. Each finding is a pure decision
function over a small DataFrame (so it can be tested without a database) that may instead return
"No recommendation" with the reason. Guards (see src/validate_segmentation.py for the tests):
  * categories / channels / devices that are missing or placeholders ('Unknown', NULL, ...) never win;
  * a channel only qualifies for a budget shift if it actually carries paid spend (data-driven, not a
    hard-coded 'Organic' name check) and has enough sessions;
  * "X converts better than Y" is only recommended if a two-proportion z-test (Bonferroni-adjusted)
    says the difference is not noise;
  * a "lowest margin" category must be materially below the blended margin and a material share of revenue.
Run this last, after every other module.
"""

import json
import math
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import text

import churn
from db import get_engine

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_FILE = BASE_DIR / "reports" / "business_insights.md"
EVIDENCE_FILE = BASE_DIR / "reports" / "business_insights_evidence.json"

# ---- decision parameters (documented, testable) --------------------------------------------------
INVALID_LABELS = {"", "unknown", "other", "n/a", "na", "none", "null", "nan", "unattributed", "(no channel)"}
MIN_CATEGORIES = 3          # need at least this many valid categories to call one "lowest"
MIN_REVENUE_SHARE = 0.05    # a category must be >= 5% of revenue to be worth a recommendation
MIN_MARGIN_GAP_PP = 2.0     # ... and at least 2 percentage points below the blended margin
MIN_SESSIONS = 100          # minimum sessions for a channel to be compared
MIN_CARTS = 50              # minimum cart sessions for a device to be compared
ALPHA = 0.05                # family-wise significance level (Bonferroni-divided over the comparisons made)

# ---- SQL (the exact text executed AND recorded as evidence) ----------------------------------------
SQL_CATEGORY = """SELECT p.category,
       SUM(o.quantity * p.selling_price * (1 - o.discount)) AS revenue,
       SUM(o.quantity * p.unit_cost) AS cost
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.order_status <> 'Cancelled'
GROUP BY p.category
ORDER BY revenue DESC"""
SQL_RISK = "SELECT risk_tier, COUNT(*) AS n FROM customer_risk GROUP BY risk_tier ORDER BY risk_tier"
SQL_CHANNEL = """WITH s AS (
    SELECT channel, COUNT(*) AS sessions, SUM(CASE WHEN purchased THEN 1 ELSE 0 END) AS purchases
    FROM website_sessions GROUP BY channel
), m AS (
    SELECT channel, SUM(spend) AS spend FROM marketing_campaigns GROUP BY channel
)
SELECT s.channel, s.sessions, s.purchases, COALESCE(m.spend, 0) AS spend
FROM s LEFT JOIN m ON m.channel = s.channel
ORDER BY s.sessions DESC"""
SQL_DEVICE = """SELECT device, COUNT(*) AS carts, SUM(CASE WHEN purchased THEN 1 ELSE 0 END) AS purchases
FROM website_sessions
WHERE added_to_cart
GROUP BY device
ORDER BY carts DESC"""


# ---- helpers -----------------------------------------------------------------------------------
def is_valid_label(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x)) and str(x).strip().lower() not in INVALID_LABELS


def two_prop_p(x1: int, n1: int, x2: int, n2: int):
    """Two-sided p-value of a pooled two-proportion z-test; None if the normal approximation is unreliable."""
    if min(n1, n2) < 30 or min(x1, n1 - x1, x2, n2 - x2) < 5:
        return None
    pooled = (x1 + x2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return 1.0
    z = (x1 / n1 - x2 / n2) / se
    return math.erfc(abs(z) / math.sqrt(2))


def result(status, headline, recommendation=None, reason=None, facts=None):
    return {"status": status, "headline": headline, "recommendation": recommendation, "reason": reason, "facts": facts or {}}


# ---- decision functions (pure: DataFrame in, decision out) ---------------------------------------------
def decide_category_margin(df: pd.DataFrame) -> dict:
    """df: category, revenue, cost."""
    valid = df[df["category"].map(is_valid_label) & (df["revenue"] > 0)].copy()
    excluded = sorted(set(df["category"].astype(str)) - set(valid["category"].astype(str)))
    facts = {"excluded_categories": excluded, "valid_categories": int(len(valid))}
    if len(valid) < MIN_CATEGORIES:
        return result("none", "Not enough valid product categories to compare margins.", reason=f"only {len(valid)} valid categories (need {MIN_CATEGORIES})", facts=facts)
    total_rev, total_cost = float(valid["revenue"].sum()), float(valid["cost"].sum())
    blended = 100 * (total_rev - total_cost) / total_rev
    valid["margin_pct"] = 100 * (valid["revenue"] - valid["cost"]) / valid["revenue"]
    valid["share"] = valid["revenue"] / total_rev
    top = valid.loc[valid["revenue"].idxmax()]
    material = valid[valid["share"] >= MIN_REVENUE_SHARE]      # a tiny category must not hide or win the comparison
    facts["material_categories"] = int(len(material))
    low = material.loc[material["margin_pct"].idxmin()]
    share, gap = float(low["share"]), blended - float(low["margin_pct"])
    facts.update(top_category=top["category"], top_revenue=float(top["revenue"]), lowest_category=low["category"],
                 lowest_margin_pct=float(low["margin_pct"]), blended_margin_pct=blended, lowest_revenue_share=share, gap_pp=gap)
    if gap < MIN_MARGIN_GAP_PP:
        return result("none", f"**{top['category']}** generates the highest revenue (₹{top['revenue']:,.0f}); no category has a materially low margin "
                              f"(lowest: {low['category']} at {low['margin_pct']:.1f}% vs {blended:.1f}% blended).",
                      reason=f"{low['category']} is only {gap:.1f} pp below the blended margin (needs {MIN_MARGIN_GAP_PP:.0f} pp)", facts=facts)
    if low["category"] == top["category"]:
        head = (f"**{top['category']}** generates the highest revenue (₹{top['revenue']:,.0f}) and also has the lowest margin of the "
                f"{len(material)} categories with at least {MIN_REVENUE_SHARE:.0%} of revenue ({low['margin_pct']:.1f}% vs {blended:.1f}% blended).")
    else:
        head = (f"**{top['category']}** generates the highest revenue (₹{top['revenue']:,.0f}), but **{low['category']}** has the lowest margin of the "
                f"{len(material)} categories with at least {MIN_REVENUE_SHARE:.0%} of revenue ({low['margin_pct']:.1f}% vs {blended:.1f}% blended; "
                f"{share:.1%} of revenue).")
    return result("recommend", head, f"Review discounting depth and supplier cost for {low['category']} before scaling its marketing spend further.", facts=facts)


def decide_at_risk(df: pd.DataFrame) -> dict:
    """df: risk_tier, n."""
    total = int(df["n"].sum())
    at_risk = int(df.loc[df["risk_tier"] == "At Risk", "n"].sum())
    facts = {"total_customers": total, "at_risk": at_risk}
    if total == 0:
        return result("none", "No customers in the risk table.", reason="empty customer_risk table", facts=facts)
    if at_risk == 0:
        return result("none", "No customers currently meet the At Risk rule.", reason="0 At Risk customers", facts=facts)
    pct = at_risk / total * 100
    facts["pct"] = pct
    rule = (f"more than {churn.AT_RISK_MIN_DAYS} and up to {churn.LOST_MIN_DAYS} days since their last order, "
            f"{churn.AT_RISK_MIN_ORDERS}+ completed orders")
    return result("recommend",
                  f"**{pct:.1f}%** of customers ({at_risk:,} of {total:,}) are classified **At Risk** ({rule}) — high-value customers going quiet.",
                  "Launch a targeted win-back campaign (e.g. discount code + personalized email) aimed specifically at the At Risk segment "
                  f"before they lapse to Lost (over {churn.LOST_MIN_DAYS} days).", facts=facts)


def decide_channel(df: pd.DataFrame) -> dict:
    """df: channel, sessions, purchases, spend. Budget can only move between channels that carry spend."""
    d = df.copy()
    d["rate"] = d["purchases"] / d["sessions"]
    d["valid"] = d["channel"].map(is_valid_label)
    d["eligible"] = d["valid"] & (d["spend"] > 0) & (d["sessions"] >= MIN_SESSIONS)
    elig = d[d["eligible"]].sort_values("sessions", ascending=False)
    unpaid = d[d["valid"] & ~(d["spend"] > 0)]
    facts = {"eligible_channels": list(elig["channel"]), "excluded_channels": [str(c) for c in d.loc[~d["eligible"], "channel"]],
             "alpha": ALPHA}
    if len(elig) < 2:
        return result("none", "Fewer than two paid/owned channels have enough sessions to compare.",
                      reason=f"{len(elig)} eligible channel(s) (needs spend > 0 and >= {MIN_SESSIONS} sessions)", facts=facts)
    anchor = elig.iloc[0]                                               # highest-traffic eligible channel
    best = elig.loc[elig["rate"].idxmax()]
    organic_note = ""
    if len(unpaid):
        u = unpaid.sort_values("sessions", ascending=False).iloc[0]
        organic_note = f" For context, **{u['channel']}** (no spend, so not a budget target) converts at {u['rate'] * 100:.2f}%."
    facts.update(best=best["channel"], best_rate=float(best["rate"]), best_sessions=int(best["sessions"]),
                 anchor=anchor["channel"], anchor_rate=float(anchor["rate"]), anchor_sessions=int(anchor["sessions"]))
    if best["channel"] == anchor["channel"]:
        return result("none", f"**{anchor['channel']}** is both the highest-traffic and the highest-converting paid/owned channel "
                              f"({anchor['rate'] * 100:.2f}%).{organic_note}", reason="the best channel already has the most traffic; no shift to suggest", facts=facts)
    m = len(elig) - 1                                                    # comparisons against the anchor
    p = two_prop_p(int(best["purchases"]), int(best["sessions"]), int(anchor["purchases"]), int(anchor["sessions"]))
    alpha_adj = ALPHA / m
    facts.update(p_value=p, alpha_adjusted=alpha_adj, comparisons=m)
    summary = (f"Among paid/owned channels, **{best['channel']}** converts at {best['rate'] * 100:.2f}% ({int(best['sessions']):,} sessions) vs "
               f"**{anchor['channel']}** at {anchor['rate'] * 100:.2f}% ({int(anchor['sessions']):,} sessions, the highest traffic).")
    if p is None or p >= alpha_adj:
        pv = "n/a" if p is None else f"{p:.2f}"
        return result("none", summary + f" The difference is not statistically significant (p = {pv}, threshold {alpha_adj:.3f}).{organic_note}",
                      reason=f"difference between {best['channel']} and {anchor['channel']} is within noise", facts=facts)
    return result("recommend", summary + f" The difference is statistically significant (two-proportion z-test p = {p:.3f}, Bonferroni-adjusted threshold {alpha_adj:.3f})."
                  + organic_note,
                  f"Shift incremental paid budget toward {best['channel']} — it converts better per session than the highest-traffic paid channel "
                  "(confirm against CAC / ROAS before moving money).", facts=facts)


def decide_device(df: pd.DataFrame) -> dict:
    """df: device, carts, purchases (sessions that added to cart)."""
    d = df.copy()
    d["rate"] = d["purchases"] / d["carts"]
    d["eligible"] = d["device"].map(is_valid_label) & (d["carts"] >= MIN_CARTS)
    elig = d[d["eligible"]]
    facts = {"excluded_devices": [str(x) for x in d.loc[~d["eligible"], "device"]], "alpha": ALPHA}
    if len(elig) < 2:
        return result("none", "Fewer than two known devices have enough cart sessions to compare.",
                      reason=f"{len(elig)} eligible device(s) (needs a known device and >= {MIN_CARTS} cart sessions)", facts=facts)
    worst = elig.loc[elig["rate"].idxmin()]
    best = elig.loc[elig["rate"].idxmax()]
    k = len(elig)
    m = k * (k - 1) // 2
    p = two_prop_p(int(worst["purchases"]), int(worst["carts"]), int(best["purchases"]), int(best["carts"]))
    alpha_adj = ALPHA / m
    facts.update(worst=worst["device"], worst_rate=float(worst["rate"]), best=best["device"], best_rate=float(best["rate"]),
                 p_value=p, alpha_adjusted=alpha_adj, comparisons=m)
    summary = (f"**{worst['device']}** has the lowest cart-to-purchase completion rate ({worst['rate'] * 100:.1f}%) vs **{best['device']}** at "
               f"{best['rate'] * 100:.1f}%.")
    if p is None or p >= alpha_adj:
        pv = "n/a" if p is None else f"{p:.2f}"
        return result("none", summary + f" The difference is not statistically significant (p = {pv}, threshold {alpha_adj:.3f}).",
                      reason=f"completion-rate gap between {worst['device']} and {best['device']} is within noise", facts=facts)
    return result("recommend", summary + f" The gap is statistically significant (p = {p:.3f}, adjusted threshold {alpha_adj:.3f}).",
                  f"Investigate the {worst['device']} checkout experience (form length, payment options, page load) for friction points.", facts=facts)


# ---- assembling findings with evidence -------------------------------------------------------------------
FINDINGS = [
    ("F1", "Category revenue vs. margin", SQL_CATEGORY, ["orders", "products"], decide_category_margin,
     f"candidates = valid categories with >= {MIN_REVENUE_SHARE:.0%} of revenue; the lowest-margin one must be >= {MIN_MARGIN_GAP_PP:.0f} pp below the blended margin; missing/placeholder categories excluded"),
    ("F2", "Retention risk", SQL_RISK, ["customer_risk"], decide_at_risk,
     f"At Risk = more than {churn.AT_RISK_MIN_DAYS} and up to {churn.LOST_MIN_DAYS} days since last completed order with >= {churn.AT_RISK_MIN_ORDERS} orders (src/churn.py)"),
    ("F3", "Channel efficiency vs. volume", SQL_CHANNEL, ["website_sessions", "marketing_campaigns"], decide_channel,
     f"eligible = known channel with spend > 0 and >= {MIN_SESSIONS} sessions; recommend only if best vs highest-traffic differ by a two-proportion z-test at Bonferroni-adjusted alpha {ALPHA}"),
    ("F4", "Checkout completion by device", SQL_DEVICE, ["website_sessions"], decide_device,
     f"eligible = known device (not NULL/'Unknown') with >= {MIN_CARTS} cart sessions; recommend only if worst vs best differ by a z-test at Bonferroni-adjusted alpha {ALPHA}"),
]


def build_findings(conn) -> list:
    out = []
    for fid, title, sql, tables, decide, rule in FINDINGS:
        df = pd.read_sql(sql, conn)
        for c in df.columns:                      # Decimal -> float so decisions and JSON are simple
            if df[c].dtype == object and c not in ("category", "risk_tier", "channel", "device"):
                df[c] = df[c].astype(float)
        d = decide(df)
        d.update(id=fid, title=title,
                 evidence={"sources": tables, "sql": sql, "rule": rule,
                           "rows": json.loads(df.to_json(orient="records"))})
        out.append(d)
    return out


def md_table(rows: list) -> str:
    if not rows:
        return "_(no rows)_"
    cols = list(rows[0].keys())
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows:
        lines.append("| " + " | ".join("" if r[c] is None else (f"{r[c]:,.2f}" if isinstance(r[c], float) else str(r[c])) for c in cols) + " |")
    return "\n".join(lines)


def render(findings: list) -> str:
    header = (
        "# CommerceIQ — Business Insights & Recommendations\n\n"
        f"_Generated {datetime.now():%Y-%m-%d} by `src/generate_insights.py` directly from the "
        "loaded database — every figure below is computed from the actual dataset, not written "
        "by hand. Each finding lists its evidence (source tables, the exact SQL, the rows returned and the decision rule); "
        "a recommendation appears only when the evidence supports it._\n\n---\n\n"
    )
    parts = []
    for i, f in enumerate(findings, 1):
        e = f["evidence"]
        body = f"## Finding {i} — {f['title']}\n\n{f['headline']}\n\n"
        if f["status"] == "recommend":
            body += f"**Recommendation:** {f['recommendation']}\n"
        else:
            body += f"**No recommendation.** {f['reason'].capitalize()}.\n"
        body += (f"\n<details><summary>Evidence ({f['id']}): {', '.join(e['sources'])}</summary>\n\n"
                 f"**Decision rule:** {e['rule']}\n\n```sql\n{e['sql']}\n```\n\n{md_table(e['rows'])}\n\n</details>\n")
        parts.append(body)
    return header + "\n---\n\n".join(parts)


def main():
    engine = get_engine()
    with engine.connect() as conn:
        findings = build_findings(conn)
    OUT_FILE.write_text(render(findings), encoding="utf-8")
    EVIDENCE_FILE.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "findings": findings},
                                        indent=1, default=str), encoding="utf-8")
    print(f"Business insights written to {OUT_FILE}")
    for f in findings:
        print(f"  {f['id']}: {f['status']}" + ("" if f["status"] == "recommend" else f" - {f['reason']}"))


if __name__ == "__main__":
    main()
