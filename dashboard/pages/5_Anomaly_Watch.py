import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="CommerceIQ — Anomaly Watch", layout="wide")  # must precede any other st call

from ai_common import ROOT  # noqa: E402,F401  (also puts the repo root on sys.path and loads secrets)
from commerceiq_ai import anomaly  # noqa: E402
from commerceiq_ai.config import database_url  # noqa: E402
st.title("Anomaly Watch")
st.caption("Weekly orders, revenue, return rate, traffic and conversion are scanned against a trailing 12-week baseline; each alert is traced "
           "to the segment that moved. Detection is statistical (no LLM), tuned to stay quiet, and fault-injection tested — see reports/anomaly_validation_report.md.")

c1, c2 = st.columns(2)
z = c1.slider("Sensitivity (|z| threshold for the whole business)", 2.5, 5.0, anomaly.Z_THRESHOLD, 0.5,
              help="Lower = more alerts and more false alarms. 3.5 gave zero false alerts on this dataset.")
narrate = c2.checkbox("Write the explanation with the LLM", value=False, help="Statistics find and explain the anomaly; the LLM only rephrases it.")


@st.cache_data(ttl=600, show_spinner="Scanning weekly series…")
def scan(z_threshold: float):
    return [f.as_dict() | {"summary": f.summary()} for f in anomaly.run_watch(database_url(), z_threshold)]


@st.cache_data(ttl=600)
def weekly(metric: str):
    w = next(x for x in anomaly.WATCHES if x.metric == metric)
    cols = [w.num, w.den] if w.kind == "rate" else [w.metric]
    s = anomaly._series(database_url(), w.base, cols)
    if w.kind == "rate":
        s = (s[w.num] / s[w.den].replace(0, float("nan")) * 100).rename(metric).to_frame()
    return s.reset_index().rename(columns={"index": "week"})


findings = scan(z)
if not findings:
    st.success("No anomalies detected: every watched metric is within its normal weekly range.")
else:
    st.warning(f"{len(findings)} anomal{'y' if len(findings) == 1 else 'ies'} detected")
for f in findings:
    with st.container(border=True):
        st.markdown(f"**{f['label']} — week of {f['week']}** · severity **{f['severity']}** · {'▲' if f['direction'] == 'up' else '▼'} {abs(f['change_pct']):.0f}% vs baseline")
        text = f["summary"]
        if narrate:
            from commerceiq_ai.llm import LLM
            fo = anomaly.Finding(**{k: v for k, v in f.items() if k in anomaly.Finding.__dataclass_fields__ and k != "drivers"})
            fo.drivers = [anomaly.Driver(**d) for d in f["drivers"]]
            text = anomaly.narrate(fo, LLM())
        st.write(text)
        if f["drivers"]:
            st.dataframe(pd.DataFrame(f["drivers"]).rename(columns={"z": "segment z", "share_of_change_pct": "% of change"}), use_container_width=True, hide_index=True)
        s = weekly(f["metric"])
        fig = px.line(s, x=s.columns[0], y=f["metric"], markers=True, title=f"{f['label']} (weekly)")
        fig.add_vline(x=pd.Timestamp(f["week"]).timestamp() * 1000, line_dash="dash", line_color="red")
        st.plotly_chart(fig, use_container_width=True)
