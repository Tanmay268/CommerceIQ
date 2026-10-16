"""
Shared, cached data access for the CommerceIQ Streamlit dashboard.

The dataset is small (a few thousand orders / a few thousand sessions), so
each loader pulls its whole table once per cache TTL and every page filters
the resulting in-memory DataFrame with widgets - no per-filter SQL
round-trips needed at this scale.
"""

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.append(str(Path(__file__).resolve().parent.parent / "src"))
sys.path.append(str(Path(__file__).resolve().parent))
from db import get_engine  # noqa: E402
from queries import (  # noqa: E402,F401  (re-exported for the pages)
    fact_sales_df, returns_df, sessions_df, campaigns_df, customers_df,
    apply_sales_filters, apply_session_filters, apply_campaign_filters,
)

CACHE_TTL = 300


@st.cache_data(ttl=CACHE_TTL)
def load_fact_sales() -> pd.DataFrame:
    return fact_sales_df(get_engine())


@st.cache_data(ttl=CACHE_TTL)
def load_returns() -> pd.DataFrame:
    return returns_df(get_engine())


@st.cache_data(ttl=CACHE_TTL)
def load_sessions() -> pd.DataFrame:
    return sessions_df(get_engine())


@st.cache_data(ttl=CACHE_TTL)
def load_campaigns() -> pd.DataFrame:
    return campaigns_df(get_engine())


@st.cache_data(ttl=CACHE_TTL)
def load_customers() -> pd.DataFrame:
    return customers_df(get_engine())


def render_sidebar_filters(sales: pd.DataFrame, sessions: pd.DataFrame) -> dict:
    """Renders the shared sidebar filter widgets and returns selected values."""
    st.sidebar.header("Filters")

    min_date, max_date = sales["order_date"].min().date(), sales["order_date"].max().date()
    date_range = st.sidebar.date_input("Date range", value=(min_date, max_date),
                                        min_value=min_date, max_value=max_date)

    states = st.sidebar.multiselect("State", sorted(sales["state"].unique()))
    categories = st.sidebar.multiselect("Category", sorted(sales["category"].unique()))
    products = st.sidebar.multiselect("Product", sorted(sales["product_name"].unique()))
    rfm_segments = st.sidebar.multiselect("Customer Segment (RFM)", sorted(sales["rfm_segment"].unique()))
    membership_tiers = st.sidebar.multiselect("Membership Tier", sorted(sales["membership_tier"].unique()))
    channels = st.sidebar.multiselect("Marketing Channel", sorted(sessions["channel"].dropna().unique()))
    devices = st.sidebar.multiselect("Device", sorted(sessions["device"].dropna().unique()))

    return {
        "date_range": date_range,
        "states": states,
        "categories": categories,
        "products": products,
        "rfm_segments": rfm_segments,
        "membership_tiers": membership_tiers,
        "channels": channels,
        "devices": devices,
    }
