"""
Plain (non-Streamlit) data access + filtering for the dashboard.

Everything here takes an engine/connection or a DataFrame and returns a DataFrame,
so it can be imported and tested without a running Streamlit app. `data_loader.py`
wraps these in `st.cache_data` and adds the sidebar widgets.
"""

import pandas as pd


def fact_sales_df(engine) -> pd.DataFrame:
    df = pd.read_sql(
        """
        SELECT
            o.order_id, o.order_date, o.quantity, o.discount, o.shipping_cost,
            o.payment_method, o.order_status,
            p.product_id, p.product_name, p.category, p.subcategory, p.brand,
            p.unit_cost, p.selling_price,
            c.customer_id, c.customer_name, c.gender, c.age, c.city, c.state,
            c.customer_segment AS membership_tier,
            COALESCE(r.rfm_segment, 'No Orders') AS rfm_segment,
            COALESCE(k.risk_tier, 'Never Purchased') AS risk_tier,
            (o.quantity * p.selling_price * (1 - o.discount)) AS revenue,
            (o.quantity * p.unit_cost) AS cost
        FROM orders o
        JOIN products p ON p.product_id = o.product_id
        JOIN customers c ON c.customer_id = o.customer_id
        LEFT JOIN customer_rfm r ON r.customer_id = c.customer_id
        LEFT JOIN customer_risk k ON k.customer_id = c.customer_id
        """,
        engine,
    )
    df["order_date"] = pd.to_datetime(df["order_date"])
    for col in ("revenue", "cost", "selling_price", "unit_cost", "discount", "shipping_cost"):
        df[col] = df[col].astype(float)  # Postgres NUMERIC arrives as Decimal
    df["profit"] = df["revenue"] - df["cost"]
    return df


def returns_df(engine) -> pd.DataFrame:
    df = pd.read_sql(
        """
        SELECT r.return_id, r.order_id, r.return_date, r.return_reason, r.refund_amount,
               o.product_id, o.customer_id
        FROM returns r
        JOIN orders o ON o.order_id = r.order_id
        """,
        engine,
    )
    df["return_date"] = pd.to_datetime(df["return_date"])
    df["refund_amount"] = df["refund_amount"].astype(float)
    return df


def sessions_df(engine) -> pd.DataFrame:
    df = pd.read_sql("SELECT * FROM website_sessions", engine)
    df["session_date"] = pd.to_datetime(df["session_date"])
    return df


def campaigns_df(engine) -> pd.DataFrame:
    df = pd.read_sql("SELECT * FROM marketing_campaigns", engine)
    df["start_date"] = pd.to_datetime(df["start_date"])
    df["end_date"] = pd.to_datetime(df["end_date"])
    for col in ("spend",):
        df[col] = df[col].astype(float)
    return df


def customers_df(engine) -> pd.DataFrame:
    df = pd.read_sql(
        """
        SELECT c.*, COALESCE(r.rfm_segment, 'No Orders') AS rfm_segment,
               COALESCE(k.risk_tier, 'Never Purchased') AS risk_tier
        FROM customers c
        LEFT JOIN customer_rfm r ON r.customer_id = c.customer_id
        LEFT JOIN customer_risk k ON k.customer_id = c.customer_id
        """,
        engine,
    )
    df["signup_date"] = pd.to_datetime(df["signup_date"])
    return df


def apply_sales_filters(sales: pd.DataFrame, filters: dict) -> pd.DataFrame:
    df = sales
    if len(filters["date_range"]) == 2:
        start, end = filters["date_range"]
        df = df[(df["order_date"].dt.date >= start) & (df["order_date"].dt.date <= end)]
    if filters["states"]:
        df = df[df["state"].isin(filters["states"])]
    if filters["categories"]:
        df = df[df["category"].isin(filters["categories"])]
    if filters["products"]:
        df = df[df["product_name"].isin(filters["products"])]
    if filters["rfm_segments"]:
        df = df[df["rfm_segment"].isin(filters["rfm_segments"])]
    if filters["membership_tiers"]:
        df = df[df["membership_tier"].isin(filters["membership_tiers"])]
    return df


def apply_session_filters(sessions: pd.DataFrame, filters: dict) -> pd.DataFrame:
    df = sessions
    if len(filters["date_range"]) == 2:
        start, end = filters["date_range"]
        df = df[(df["session_date"].dt.date >= start) & (df["session_date"].dt.date <= end)]
    if filters["channels"]:
        df = df[df["channel"].isin(filters["channels"])]
    if filters["devices"]:
        df = df[df["device"].isin(filters["devices"])]
    return df


def apply_campaign_filters(campaigns: pd.DataFrame, filters: dict) -> pd.DataFrame:
    """A campaign is in view if its run overlaps the date range (inclusive); its full spend and
    conversions are then counted - there is no pro-rating of partially overlapping campaigns."""
    df = campaigns
    if len(filters["date_range"]) == 2:
        start, end = filters["date_range"]
        df = df[(df["start_date"].dt.date <= end) & (df["end_date"].dt.date >= start)]
    if filters["channels"]:
        df = df[df["channel"].isin(filters["channels"])]
    return df
