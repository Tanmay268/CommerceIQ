"""
Dashboard KPI definitions as pure functions over DataFrames (no Streamlit).

The pages call these, and src/validate_metrics.py imports the same functions to
reconcile them against independent SQL, a hand-calculated fixture and a plain-Python
recomputation - so what is tested is exactly what the dashboard runs.

Conventions (written up in docs/metrics_definitions.md):
  * "completed" orders = every order whose status is not 'Cancelled'. All sales KPIs use them.
  * Revenue is GROSS of returns (returned orders are still counted); Net revenue subtracts refunds.
  * Return rate = DISTINCT returned orders / completed orders (an order with several return rows counts once).
  * A ratio whose denominator is zero is undefined and returned as None (shown as "n/a"), never as 0.
"""

import math

import numpy as np
import pandas as pd


def is_missing(v) -> bool:
    return v is None or (isinstance(v, (float, np.floating)) and (math.isnan(v) or math.isinf(v)))


def na(v, fmt: str) -> str:
    """Format a KPI for display; undefined values show as 'n/a' instead of a misleading 0."""
    return "n/a" if is_missing(v) else fmt.format(v)


def _div(n, d):
    return None if not d else n / d


def executive_kpis(sales_completed: pd.DataFrame, returns_all: pd.DataFrame) -> dict:
    revenue = sales_completed["revenue"].sum()
    profit = sales_completed["profit"].sum()
    orders = sales_completed["order_id"].nunique()
    customers = sales_completed["customer_id"].nunique()
    aov = revenue / orders if orders else 0
    in_view = returns_all[returns_all["order_id"].isin(sales_completed["order_id"])]
    returned_orders = in_view["order_id"].nunique()          # distinct orders, not return rows
    refunds = float(in_view["refund_amount"].sum())
    return_rate = returned_orders / orders * 100 if orders else 0
    return {"revenue": revenue, "profit": profit, "orders": orders, "customers": customers,
            "aov": aov, "return_rate": return_rate, "returned_orders": returned_orders,
            "refunds": refunds, "net_revenue": revenue - refunds}


def executive_charts(sales_completed: pd.DataFrame) -> dict:
    """The four aggregates behind the Executive page charts."""
    monthly = (
        sales_completed.assign(month=sales_completed["order_date"].dt.to_period("M").dt.to_timestamp())
        .groupby("month", as_index=False)["revenue"].sum()
    )
    by_category = sales_completed.groupby("category", as_index=False)["revenue"].sum().sort_values("revenue", ascending=False)
    top_products = (
        sales_completed.groupby("product_name", as_index=False)["revenue"].sum()
        .sort_values("revenue", ascending=False).head(10)
    )
    by_state = (
        sales_completed.groupby("state", as_index=False)["revenue"].sum()
        .sort_values("revenue", ascending=False).head(10)
    )
    return {"monthly": monthly, "by_category": by_category, "top_products": top_products, "by_state": by_state}


def customer_kpis(sales_completed: pd.DataFrame, customers_all: pd.DataFrame) -> dict:
    filtered_customer_ids = set(sales_completed["customer_id"].unique())
    customers = customers_all[customers_all["customer_id"].isin(filtered_customer_ids)]
    total_customers = len(customers)
    order_counts = sales_completed.groupby("customer_id")["order_id"].nunique()
    repeat_customers = int((order_counts > 1).sum())
    repeat_rate = repeat_customers / total_customers * 100 if total_customers else 0
    clv = sales_completed.groupby("customer_id")["revenue"].sum().mean() if total_customers else None
    return {"customers": total_customers, "repeat_customers": repeat_customers,
            "repeat_rate": repeat_rate, "clv": clv}


def product_stats(sales_completed: pd.DataFrame, returns_all: pd.DataFrame) -> pd.DataFrame:
    stats = sales_completed.groupby(
        ["product_id", "product_name", "category"], as_index=False
    ).agg(units_sold=("quantity", "sum"), revenue=("revenue", "sum"), profit=("profit", "sum"))
    revenue = stats["revenue"].replace(0, np.nan)             # zero revenue -> margin undefined (NaN), not inf
    stats["margin_pct"] = (stats["profit"] / revenue * 100).round(1)

    order_counts = sales_completed.groupby("product_id")["order_id"].nunique()
    return_counts = (
        returns_all[returns_all["order_id"].isin(sales_completed["order_id"])]
        .groupby("product_id")["order_id"].nunique()          # distinct returned orders
    )
    stats["orders"] = stats["product_id"].map(order_counts)
    stats["return_rate_pct"] = (
        stats["product_id"].map(return_counts).fillna(0) / stats["orders"] * 100
    ).round(1)
    return stats


def product_kpis(stats: pd.DataFrame) -> dict:
    revenue, profit = stats["revenue"].sum(), stats["profit"].sum()
    return {"revenue": revenue, "profit": profit,
            "blended_margin": _div(profit, revenue) * 100 if revenue else None,
            "units_sold": int(stats["units_sold"].sum())}


def marketing_kpis(campaigns: pd.DataFrame, sessions: pd.DataFrame, sales_completed: pd.DataFrame) -> dict:
    orders = sales_completed["order_id"].nunique()
    aov = sales_completed["revenue"].sum() / orders if orders else None          # per order, not per row
    total_spend = campaigns["spend"].sum()
    total_conversions = campaigns["conversions"].sum()
    total_clicks = campaigns["clicks"].sum()
    total_impressions = campaigns["impressions"].sum()
    n_sessions = len(sessions)
    # nested funnel: carting implies having viewed a product, even if only one page was logged
    viewed = (sessions["pages_viewed"] > 1) | sessions["added_to_cart"]
    funnel = {
        "Visitors": n_sessions,
        "Product View": int(viewed.sum()),
        "Add to Cart": int(sessions["added_to_cart"].sum()),
        "Purchase": int(sessions["purchased"].sum()),
    }
    return {
        "spend": total_spend, "conversions": total_conversions, "aov": aov,
        "cac": _div(total_spend, total_conversions),
        "roas": (total_conversions * aov / total_spend) if (total_spend and aov is not None) else None,
        "ctr": _div(total_clicks, total_impressions) * 100 if total_impressions else None,
        "session_conv_rate": sessions["purchased"].sum() / n_sessions * 100 if n_sessions else None,
        "funnel": funnel,
    }


def channel_stats(campaigns: pd.DataFrame, aov) -> pd.DataFrame:
    stats = campaigns.groupby("channel", as_index=False).agg(spend=("spend", "sum"), conversions=("conversions", "sum"))
    conv = stats["conversions"].replace(0, np.nan)
    spend = stats["spend"].replace(0, np.nan)
    stats["cac"] = (stats["spend"] / conv).round(2)
    stats["roas"] = ((stats["conversions"] * (aov if aov is not None else np.nan)) / spend).round(2)
    return stats


def session_channel_table(sessions: pd.DataFrame) -> pd.DataFrame:
    table = sessions.groupby("channel", as_index=False, dropna=False).agg(
        sessions=("session_id", "count"),
        purchases=("purchased", "sum"),
    )
    table["channel"] = table["channel"].fillna("(no channel)")   # keep NULL-channel sessions visible
    table["conversion_rate_pct"] = (table["purchases"] / table["sessions"] * 100).round(2)
    return table
