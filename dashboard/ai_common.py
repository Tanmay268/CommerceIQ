"""Shared plumbing for the AI pages: path setup, secrets -> env, cached agent, chart helper."""

import os
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Streamlit Cloud has no .env: let st.secrets supply provider / model / keys (same names as the env vars).
for _k in ("AI_PROVIDER", "LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY", "GITHUB_TOKEN", "GROQ_API_KEY", "AZURE_OPENAI_ENDPOINT",
           "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "AI_DATABASE_URL", "EMBED_BASE_URL", "EMBED_MODEL"):
    try:
        if _k in st.secrets and _k not in os.environ:
            os.environ[_k] = str(st.secrets[_k])
    except Exception:
        pass


@st.cache_resource(show_spinner="Loading the analyst (index + metric catalogue)...")
def get_agent(config: str = "full"):
    from commerceiq_ai.agent import Agent
    from commerceiq_ai.llm import LLM
    from commerceiq_ai.rag import DocIndex
    llm = LLM()
    return Agent(llm, docs=DocIndex(llm), config=config)


def auto_chart(columns: list, rows: list):
    """Bar for category breakdowns, line for time series; None if the shape doesn't suit a chart."""
    if len(rows) < 2 or len(columns) < 2:
        return None
    df = pd.DataFrame(rows, columns=columns)
    num = [c for c in columns[1:] if pd.api.types.is_numeric_dtype(df[c])]
    if not num:
        return None
    first = columns[0]
    if first in ("month", "week", "date", "start_month") or "date" in first:
        df[first] = pd.to_datetime(df[first], errors="coerce")
        return px.line(df, x=first, y=num[0], markers=True)
    return px.bar(df.head(15), x=num[0], y=first, orientation="h").update_layout(yaxis={"categoryorder": "total ascending"})
