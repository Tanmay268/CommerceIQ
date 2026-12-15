import streamlit as st

st.set_page_config(page_title="CommerceIQ — Ask", layout="wide")  # must precede any other st call

from ai_common import auto_chart, get_agent  # noqa: E402
st.title("Ask CommerceIQ")
st.caption("A tool-using analyst agent over the governed metric layer. Every number comes from a tool call you can inspect; "
           "SQL is validated, read-only and PII-blocked. Runs on a free local model by default (Ollama) — see docs/ai_architecture.md.")

EXAMPLES = ["What is our total revenue and return rate?", "Which category has the highest profit margin?",
            "Revenue by month for the Electronics category", "Which marketing channel has the lowest CAC among paid channels?",
            "How is return rate defined and why not count return rows?", "Which payment method is used the most?"]

if "chat" not in st.session_state:
    st.session_state.chat = []

with st.sidebar:
    st.subheader("Analyst settings")
    config = st.selectbox("Agent mode", ["full", "sql_only"], help="full = governed metrics + docs + SQL fallback. sql_only = naive text-to-SQL (for comparison).")
    st.write("Try:")
    for e in EXAMPLES:
        if st.button(e, use_container_width=True):
            st.session_state.pending = e
    if st.button("Clear conversation"):
        st.session_state.chat = []

try:
    agent = get_agent(config)
except Exception as exc:
    st.error(f"The language model is not configured or unreachable: {exc}\n\nStart Ollama (`ollama serve`) or set AI_PROVIDER / LLM_* in `.env` or Streamlit secrets.")
    st.stop()
st.sidebar.caption(f"Model: `{agent.llm.cfg.provider}:{agent.llm.cfg.model}`")

for m in st.session_state.chat:
    with st.chat_message(m["role"]):
        st.write(m["content"])
        if m.get("trace"):
            with st.expander("How this was computed"):
                for s in m["trace"]["steps"]:
                    st.markdown(f"**{s['tool']}** {'✅' if s['ok'] else '⚠️'} — {s['rows']} rows, {s['seconds']:.1f}s")
                    st.json(s["args"], expanded=False)
                    if s["sql"]:
                        st.code(s["sql"], language="sql")
                    if s["error"]:
                        st.caption(s["error"])
                st.caption(f"{m['trace']['seconds']:.0f}s · {m['trace']['tokens']} tokens · {m['trace']['model']}")
        if m.get("table") is not None:
            cols, rows = m["table"]
            fig = auto_chart(cols, rows)
            if fig:
                st.plotly_chart(fig, use_container_width=True)
            st.dataframe([dict(zip(cols, r)) for r in rows], use_container_width=True)

question = st.chat_input("Ask about revenue, customers, products, marketing…") or st.session_state.pop("pending", None)
if question:
    st.session_state.chat.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.chat[-7:-1]]
    with st.chat_message("assistant"):
        with st.spinner("Thinking (local models take 20–60 s)…"):
            ans = agent.ask(question, history)
        st.write(ans.text)
        res = ans.last_result
        msg = {"role": "assistant", "content": ans.text,
               "trace": {"steps": [s.__dict__ for s in ans.steps], "seconds": ans.seconds,
                         "tokens": ans.usage.prompt_tokens + ans.usage.completion_tokens, "model": ans.model},
               "table": (res.columns, res.rows[:200]) if res is not None else None}
        st.session_state.chat.append(msg)
    st.rerun()
