"""
RFM (Recency / Frequency / Monetary) customer segmentation.

Reads orders + customers from Postgres, computes RFM metrics per customer, scores each
dimension 1-5, maps the score combination to a business segment (Champions, Loyal Customers,
Potential Loyalists, New Customers, Need Attention, At Risk, Can't Lose Them, Lost Customers),
and writes the result to the customer_rfm table.

Scoring is TIE-AWARE and exact (integer arithmetic): a customer's score depends only on how
their value ranks, so customers with the same value always get the same score, and the
function never fails on duplicate quantile boundaries. (The earlier version used pd.qcut:
it raised "Bin edges must be unique" when many customers shared a value, and for frequency
it broke ties by customer order, so two customers with identical order counts could land in
different segments.) The same formula is reproduced in SQL in sql/05 Q26.

    score = min(5, floor(5 * (2*rank_min + ties - 2) / (2*N)) + 1)

rank_min = 1-based rank of the first member of the tie group (ascending "goodness"), ties =
size of the group, N = number of customers. This is the quintile of the group's mid-rank. A
single customer, or customers who are all identical, score 3 (no basis to discriminate).
"""

from datetime import date

import pandas as pd
from sqlalchemy import text

from db import get_engine

ANALYSIS_DATE = date(2026, 8, 21)  # "today" for the synthetic dataset

SEGMENTS = ["Champions", "Loyal Customers", "Potential Loyalists", "New Customers", "Need Attention",
            "At Risk", "Can't Lose Them", "Lost Customers"]
COLUMNS = ["customer_id", "recency_days", "frequency", "monetary", "r_score", "f_score", "m_score", "rfm_segment"]


def quintile_scores(values: pd.Series, higher_is_better: bool = True) -> pd.Series:
    """Tie-aware 1-5 score; 5 = best. See module docstring for the formula."""
    n = len(values)
    if n == 0:
        return pd.Series([], index=values.index, dtype=int)
    goodness = values if higher_is_better else -values
    rank_min = goodness.rank(method="min").astype(int)
    ties = goodness.map(goodness.value_counts()).astype(int)
    score = (5 * (2 * rank_min + ties - 2)) // (2 * n) + 1
    return score.clip(upper=5).astype(int)


def segment_customer(row) -> str:
    r, f, m = row["r_score"], row["f_score"], row["m_score"]
    if r >= 4 and f >= 4 and m >= 4:
        return "Champions"
    if r >= 3 and f >= 4:
        return "Loyal Customers"
    if r >= 4 and f <= 2:
        return "New Customers"
    if r >= 3 and f >= 2 and m >= 3:
        return "Potential Loyalists"
    if r <= 2 and f >= 4 and m >= 4:
        return "Can't Lose Them"
    if r <= 2 and f >= 2:
        return "At Risk"
    if r >= 3:
        # recent-ish customers the rules above don't place (e.g. r=3 with a single order, or r>=4 with
        # 3 orders but low spend). They used to fall through to "Lost Customers" - wrong for a customer
        # who ordered recently.
        return "Need Attention"
    return "Lost Customers"


def build_rfm(orders: pd.DataFrame, analysis_date: date = ANALYSIS_DATE) -> pd.DataFrame:
    """orders: customer_id, order_date, revenue (completed orders only). Pure function, no database."""
    if orders.empty:
        return pd.DataFrame(columns=COLUMNS)
    orders = orders.copy()
    orders["order_date"] = pd.to_datetime(orders["order_date"])
    orders["revenue"] = orders["revenue"].astype(float)
    grouped = orders.groupby("customer_id").agg(
        last_order_date=("order_date", "max"),
        frequency=("order_date", "count"),
        monetary=("revenue", "sum"),
    ).reset_index()
    grouped["monetary"] = grouped["monetary"].round(2)
    grouped["recency_days"] = (pd.Timestamp(analysis_date) - grouped["last_order_date"]).dt.days

    grouped["r_score"] = quintile_scores(grouped["recency_days"], higher_is_better=False)   # fewer days = better
    grouped["f_score"] = quintile_scores(grouped["frequency"])
    grouped["m_score"] = quintile_scores(grouped["monetary"])
    grouped["rfm_segment"] = grouped.apply(segment_customer, axis=1)
    return grouped[COLUMNS]


def compute_rfm(engine) -> pd.DataFrame:
    orders = pd.read_sql(
        """
        SELECT customer_id, order_date, quantity, discount,
               quantity * (SELECT selling_price FROM products p WHERE p.product_id = o.product_id) * (1 - discount) AS revenue
        FROM orders o
        WHERE order_status <> 'Cancelled'
        """,
        engine,
    )
    return build_rfm(orders)


def main():
    engine = get_engine()
    rfm = compute_rfm(engine)

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM customer_rfm"))
    rfm.to_sql("customer_rfm", engine, if_exists="append", index=False)

    print(f"customer_rfm populated for {len(rfm)} customers.")
    print("\nSegment distribution:")
    print(rfm["rfm_segment"].value_counts())


if __name__ == "__main__":
    main()
