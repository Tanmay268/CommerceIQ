"""Golden question set. Expected answers are computed with plain pandas from data/cleaned/*.csv, using
neither the SQL files nor the metric layer, so a wrong agent answer cannot be 'confirmed' by the same bug.

Each case:  id, group, question, expect = {numbers: [..], entities: [..], any_of: [[..], ..]}, docs = source file (RAG cases)
  numbers  - every value must appear in the answer (tolerance in evals/scoring.py)
  entities - every string must appear (case-insensitive)
  any_of   - for each group, at least one string must appear
"""

from pathlib import Path

import numpy as np
import pandas as pd

CLEAN = Path(__file__).resolve().parent.parent / "data" / "cleaned"


def _load():
    t = {n: pd.read_csv(CLEAN / f"{n}.csv") for n in
         ["customers", "products", "orders", "returns", "marketing_campaigns", "website_sessions"]}
    o = t["orders"].merge(t["products"], on="product_id").merge(t["customers"], on="customer_id")
    o["order_date"] = pd.to_datetime(o["order_date"])
    o["revenue"] = o["quantity"] * o["selling_price"] * (1 - o["discount"])
    o["cost"] = o["quantity"] * o["unit_cost"]
    o["completed"] = o["order_status"] != "Cancelled"
    refund = t["returns"].groupby("order_id")["refund_amount"].sum()
    o["refund"] = o["order_id"].map(refund).fillna(0.0)
    o["returned"] = o["order_id"].isin(t["returns"]["order_id"])
    s = t["website_sessions"].copy()
    s["session_date"] = pd.to_datetime(s["session_date"])
    return o, t["marketing_campaigns"], s


def _db_count(sql: str):
    """RFM / risk tiers are pipeline outputs (not in the cleaned CSVs); count them straight from the dev DB."""
    from sqlalchemy import create_engine, text
    from commerceiq_ai.devdb import URL
    eng = create_engine(URL)
    try:
        with eng.connect() as c:
            return c.execute(text(sql)).scalar()
    except Exception:
        return None
    finally:
        eng.dispose()


def build_cases(split: str = "all") -> list:
    cases = _dev_cases() + _heldout_cases()
    return [c for c in cases if split == "all" or c["split"] == split]


def _heldout_cases() -> list:
    """Written BEFORE the v2 prompt was evaluated and never used for tuning: the numbers we headline come from here."""
    o, m, s = _load()
    c = o[o.completed]
    cases = []

    def add(id_, group, q, numbers=(), entities=(), any_of=(), docs=None):
        if any(n is None for n in numbers):
            return
        cases.append(dict(id="h_" + id_, group=group, split="heldout", question=q, docs=docs,
                          expect=dict(numbers=[float(x) for x in numbers], entities=list(entities), any_of=[list(g) for g in any_of])))

    sp = c[c.category == "Sports"]
    add("sports_rev", "breakdown", "How much revenue did the Sports category bring in?", [sp.revenue.sum()])
    fa = c[c.category == "Fashion"]
    add("fashion_aov", "breakdown", "What is the average order value for Fashion orders?", [fa.revenue.sum() / fa.order_id.nunique()])
    add("cod_orders", "breakdown", "Number of orders paid with Cash on Delivery?", [c[c.payment_method == "COD"].order_id.nunique()])
    st = c.groupby("state").customer_id.nunique().sort_values(ascending=False)
    add("state_customers", "breakdown", "Which state has the most active customers, and how many?", [st.iloc[0]], [st.index[0]])
    add("home_refunds", "breakdown", "What is the total refund amount for Home category orders?", [c[c.category == "Home"].refund.sum()])
    may = c[(c.order_date >= "2026-05-01") & (c.order_date <= "2026-05-31")]
    add("may_profit", "time", "What was the profit in the month of May 2026?", [may.revenue.sum() - may.cost.sum()])
    dec = c[(c.order_date >= "2025-12-01") & (c.order_date <= "2025-12-31")]
    add("dec_units", "time", "How many units were sold in December 2025?", [dec.quantity.sum()])
    br = c.groupby("brand").quantity.sum().sort_values(ascending=False)
    add("top_brand_units", "breakdown", "Which brand sells the most units?", [br.iloc[0]], [br.index[0]])
    add("delivered_rev", "breakdown", "What is the revenue from orders with status Delivered?", [o[o.order_status == "Delivered"].revenue.sum()])
    add("insta_sessions", "marketing", "How many website sessions came from Instagram?", [(s.channel == "Instagram").sum()])
    add("desktop_cart", "marketing", "What is the add-to-cart rate on Desktop?", [s[s.device == "Desktop"].added_to_cart.mean() * 100])
    add("clicks", "marketing", "What was total clicks across all campaigns?", [m.clicks.sum()])
    cv = m.groupby("channel").conversions.sum().sort_values(ascending=False)
    add("top_conv_channel", "marketing", "Which channel generated the most conversions?", [cv.iloc[0]], [cv.index[0]])
    add("champions", "kpi", "How many customers are in the Champions RFM segment?",
        [_db_count("SELECT COUNT(*) FROM customer_rfm WHERE rfm_segment='Champions'")])
    add("at_risk", "kpi", "How many customers are At Risk of churning?",
        [_db_count("SELECT COUNT(*) FROM customer_risk WHERE risk_tier='At Risk'")])
    upi = c[c.payment_method == "UPI"]
    add("upi_return", "breakdown", "What's the return rate for orders paid via UPI?", [upi[upi.returned].order_id.nunique() / upi.order_id.nunique() * 100])
    tier = c.groupby("customer_segment").revenue.sum().sort_values(ascending=False)
    add("top_tier", "breakdown", "Which customer membership tier spends the most in total?", [tier.iloc[0]], [tier.index[0]])
    jan = c[(c.order_date >= "2026-01-01") & (c.order_date <= "2026-01-07")]
    add("jan_week_orders", "time", "How many orders were placed from 1 to 7 January 2026?", [jan.order_id.nunique()])
    gads = m[m.channel == "Google Ads"]
    add("gads_ctr", "marketing", "What is the CTR for Google Ads?", [gads.clicks.sum() / gads.impressions.sum() * 100])
    add("doc_active", "docs", "What does 'active customer' mean in CommerceIQ?", any_of=[["completed order", "at least one"]], docs="docs/metrics_definitions.md")
    add("doc_cohort", "docs", "Which SQL query computes signup-month cohort retention?", any_of=[["Q10"]], docs="sql/02_customer_analysis.sql")
    return cases


def _dev_cases() -> list:
    o, m, s = _load()
    c = o[o.completed]
    cases = []

    def add(id_, group, q, numbers=(), entities=(), any_of=(), docs=None):
        cases.append(dict(id=id_, group=group, split="dev", question=q, docs=docs,
                          expect=dict(numbers=[float(x) for x in numbers], entities=list(entities), any_of=[list(g) for g in any_of])))

    # --- A. headline KPIs -------------------------------------------------------
    rev, cost, orders = c.revenue.sum(), c.cost.sum(), c.order_id.nunique()
    ret_orders = c[c.returned].order_id.nunique()
    add("kpi_revenue", "kpi", "What is our total revenue?", [rev])
    add("kpi_orders", "kpi", "How many orders have we completed in total?", [orders])
    add("kpi_profit", "kpi", "What is the total profit?", [rev - cost])
    add("kpi_margin", "kpi", "What is the overall profit margin percentage?", [(rev - cost) / rev * 100])
    add("kpi_aov", "kpi", "What is the average order value?", [rev / orders])
    add("kpi_customers", "kpi", "How many active customers do we have?", [c.customer_id.nunique()])
    add("kpi_return_rate", "kpi", "What is the return rate?", [ret_orders / orders * 100])
    add("kpi_refunds", "kpi", "How much money was refunded in total?", [c.refund.sum()])
    add("kpi_net_rev", "kpi", "What is net revenue after refunds?", [rev - c.refund.sum()])
    add("kpi_cancelled", "kpi", "How many orders were cancelled?", [(~o.completed).sum()])
    add("kpi_units", "kpi", "How many units have we sold?", [c.quantity.sum()])
    add("kpi_clv", "kpi", "What is the average customer lifetime value?", [rev / c.customer_id.nunique()])

    # --- B. breakdowns / rankings ------------------------------------------------
    cat = c.groupby("category").revenue.sum().sort_values(ascending=False)
    add("rank_top_cat", "breakdown", "Which product category generates the most revenue, and how much?", [cat.iloc[0]], [cat.index[0]])
    add("rank_low_cat", "breakdown", "Which category has the lowest revenue?", [cat.iloc[-1]], [cat.index[-1]])
    top3 = c.groupby("product_name").revenue.sum().sort_values(ascending=False).head(3)
    add("rank_top3_products", "breakdown", "What are the top 3 products by revenue?", [], list(top3.index))
    st = c.groupby("state").revenue.sum().sort_values(ascending=False)
    add("rank_top_state", "breakdown", "Which state brings in the most revenue?", [st.iloc[0]], [st.index[0]])
    pm = c.groupby("payment_method").order_id.nunique().sort_values(ascending=False)
    add("rank_pay_method", "breakdown", "Which payment method is used for the most orders and how many orders is that?", [pm.iloc[0]], [pm.index[0]])
    g = c.groupby("category")[["revenue", "cost"]].sum()
    mg = ((g.revenue - g.cost) / g.revenue * 100).sort_values(ascending=False)
    add("rank_margin_cat", "breakdown", "Which category has the highest profit margin percentage?", [mg.iloc[0]], [mg.index[0]])
    add("filter_electronics_rev", "breakdown", "What is the revenue from the Electronics category?", [cat["Electronics"]])
    e = c[c.category == "Electronics"]
    add("filter_electronics_ret", "breakdown", "What is the return rate for Electronics orders?", [e[e.returned].order_id.nunique() / e.order_id.nunique() * 100])
    add("filter_upi", "breakdown", "How many orders were paid by UPI?", [c[c.payment_method == "UPI"].order_id.nunique()])
    add("filter_vip", "breakdown", "What revenue came from VIP membership customers?", [c[c.customer_segment == "VIP"].revenue.sum()])
    reg = c.groupby("customer_segment").customer_id.nunique()
    add("filter_tiers", "breakdown", "How many active customers are in each membership tier?", list(reg.values), list(reg.index))
    add("filter_beauty_units", "breakdown", "How many units of Beauty products were sold?", [c[c.category == "Beauty"].quantity.sum()])
    add("filter_delivered", "breakdown", "How many orders have been delivered?", [o[o.order_status == "Delivered"].order_id.nunique()])

    # --- C. time -----------------------------------------------------------------
    mon = c.groupby(c.order_date.dt.to_period("M")).revenue.sum()
    add("time_mar26", "time", "What was the revenue in March 2026?", [mon[pd.Period("2026-03")]])
    add("time_q1", "time", "What was total revenue from 1 January 2026 to 31 March 2026?", [c[(c.order_date >= "2026-01-01") & (c.order_date <= "2026-03-31")].revenue.sum()])
    full = mon.loc["2025-09":"2026-07"]
    add("time_best_month", "time", "Which full calendar month between September 2025 and July 2026 had the highest revenue?", [full.max()], [full.idxmax().strftime("%B")])
    add("time_orders_jun", "time", "How many orders were placed in June 2026?", [c[(c.order_date >= "2026-06-01") & (c.order_date <= "2026-06-30")].order_id.nunique()])
    gr = (mon[pd.Period("2026-02")] / mon[pd.Period("2026-01")] - 1) * 100
    add("time_growth", "time", "By what percentage did revenue change from January 2026 to February 2026?", [gr])
    add("time_nov_cat", "time", "Which category had the highest revenue in November 2025?",
        [], [c[(c.order_date >= "2025-11-01") & (c.order_date <= "2025-11-30")].groupby("category").revenue.sum().idxmax()])

    # --- D. marketing & funnel ---------------------------------------------------
    spend, conv, clk, imp = m.spend.sum(), m.conversions.sum(), m.clicks.sum(), m.impressions.sum()
    add("mkt_spend", "marketing", "How much have we spent on marketing in total?", [spend])
    add("mkt_cac", "marketing", "What is the overall customer acquisition cost?", [spend / conv])
    ch = m.groupby("channel")[["spend", "conversions"]].sum()
    cac = (ch.spend / ch.conversions).sort_values()
    paid = cac[cac > 0]                      # Organic has zero spend, so its CAC of 0 is not a meaningful "best"
    add("mkt_best_cac", "marketing", "Among paid channels (spend above zero), which has the lowest CAC?", [paid.iloc[0]], [paid.index[0]])
    add("mkt_worst_cac", "marketing", "Which marketing channel has the highest customer acquisition cost?", [cac.iloc[-1]], [cac.index[-1]])
    add("mkt_ctr", "marketing", "What is the overall click-through rate?", [clk / imp * 100])
    add("mkt_spend_fb", "marketing", "How much did we spend on Facebook campaigns?", [m[m.channel == "Facebook"].spend.sum()])
    add("web_sessions", "marketing", "How many website sessions do we have?", [len(s)])
    add("web_conv", "marketing", "What is the session conversion rate?", [s.purchased.mean() * 100])
    dv = s.groupby("device").purchased.mean() * 100
    add("web_mobile_conv", "marketing", "What is the session conversion rate on Mobile?", [dv["Mobile"]])
    add("web_cart", "marketing", "What percentage of sessions add an item to the cart?", [s.added_to_cart.mean() * 100])
    chs = (s.groupby("channel").purchased.mean() * 100).sort_values(ascending=False)
    add("web_best_channel", "marketing", "Which traffic channel has the best session conversion rate?", [chs.iloc[0]], [chs.index[0]])

    # --- E. docs / definitions (answered by RAG; judged on key terms + the right source) ------------
    add("doc_completed", "docs", "How does CommerceIQ define a completed order?", any_of=[["cancel"]], docs="docs/metrics_definitions.md")
    add("doc_return_rate", "docs", "How is return rate calculated and why not count return rows?",
        any_of=[["distinct"], ["order"]], docs="docs/metrics_definitions.md")
    add("doc_roas", "docs", "Why is ROAS only a proxy in this project?", any_of=[["campaign id", "campaign_id", "no campaign", "not linked", "attribut"]], docs="docs/metrics_definitions.md")
    add("doc_partial", "docs", "Why does the last month look like a revenue decline?", any_of=[["partial"]], docs="docs/metrics_definitions.md")
    add("doc_risk", "docs", "How are the churn risk tiers defined?", any_of=[["180"], ["90"]], docs="docs/metrics_definitions.md")
    add("doc_gross", "docs", "Is revenue gross or net of returns?", any_of=[["gross"]], docs="docs/metrics_definitions.md")
    return cases


if __name__ == "__main__":
    for cs in build_cases():
        print(cs["id"], cs["expect"])
