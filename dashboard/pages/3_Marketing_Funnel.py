import sys
from pathlib import Path

import streamlit as st
import plotly.express as px
import plotly.graph_objects as go

sys.path.append(str(Path(__file__).resolve().parent.parent))
from data_loader import (  # noqa: E402
    load_fact_sales, load_sessions, load_campaigns,
    render_sidebar_filters, apply_sales_filters, apply_session_filters, apply_campaign_filters,
)
from kpis import marketing_kpis, channel_stats as compute_channel_stats, session_channel_table, na  # noqa: E402

st.set_page_config(page_title="CommerceIQ — Marketing & Funnel", layout="wide")
st.title("Marketing & Funnel Analytics")

sales_all = load_fact_sales()
sessions_all = load_sessions()
campaigns_all = load_campaigns()

filters = render_sidebar_filters(sales_all, sessions_all)
sales = apply_sales_filters(sales_all, filters)
sales_completed = sales[sales["order_status"] != "Cancelled"]
sessions = apply_session_filters(sessions_all, filters)

campaigns = apply_campaign_filters(campaigns_all, filters)

if sessions.empty:
    st.warning("No sessions match the current filters.")
    st.stop()

st.caption(
    "Attribution note: orders don't carry a marketing channel/campaign_id, so ROAS below values each "
    "campaign conversion at the current filtered Average Order Value — an explicit, documented proxy, "
    "not order-level attributed revenue (see reports/decisions_log.md and powerbi/dax_measures.md). "
    "Campaigns that overlap the selected dates are counted in full (spend and conversions are not pro-rated). "
    "CAC / ROAS / CTR show n/a when their denominator (conversions / spend / impressions) is zero."
)

# --- KPI tiles -------------------------------------------------------------
mk = marketing_kpis(campaigns, sessions, sales_completed)
aov, total_spend, cac, roas = mk["aov"], mk["spend"], mk["cac"], mk["roas"]
ctr, session_conv_rate = mk["ctr"], mk["session_conv_rate"]

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Marketing Spend", f"₹{total_spend/1e5:,.1f}L")
c2.metric("CAC", na(cac, "₹{:,.0f}"))
c3.metric("ROAS", na(roas, "{:.2f}x"))
c4.metric("CTR", na(ctr, "{:.2f}%"))
c5.metric("Session Conversion Rate", na(session_conv_rate, "{:.2f}%"))

st.divider()

col1, col2 = st.columns(2)
with col1:
    channel_stats = compute_channel_stats(campaigns, aov)
    fig = px.bar(channel_stats.sort_values("cac"), x="cac", y="channel", orientation="h", title="CAC by Channel (lower is better)")
    st.plotly_chart(fig, use_container_width=True)

with col2:
    fig = px.bar(channel_stats.sort_values("roas", ascending=False), x="roas", y="channel", orientation="h", title="ROAS by Channel (higher is better)")
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Purchase Funnel")
stages = mk["funnel"]
fig = go.Figure(go.Funnel(y=list(stages.keys()), x=list(stages.values())))
st.plotly_chart(fig, use_container_width=True)

st.subheader("Channel Performance")
session_channel = session_channel_table(sessions)
st.dataframe(session_channel.sort_values("sessions", ascending=False), use_container_width=True, hide_index=True)
