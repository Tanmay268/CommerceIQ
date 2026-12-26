# CommerceIQ — AI layer architecture

An agentic analytics layer on top of the existing warehouse, dashboard and validated metric definitions.
Everything runs **free and local by default** (Ollama + a local Postgres); hosted models are a config change.

```
                    ┌────────────────────── Streamlit pages ──────────────────────┐   ┌──── any MCP client ────┐
                    │  Ask CommerceIQ (chat)        Anomaly Watch (no LLM needed) │   │ Claude Desktop, VS Code │
                    └───────────────┬──────────────────────────┬──────────────────┘   └───────────┬────────────┘
                                    │                          │                                   │ stdio
                         ┌──────────▼──────────┐       ┌───────▼────────┐              ┌───────────▼───────────┐
                         │  Agent (agent.py)   │       │ anomaly.py     │              │  mcp_server.py        │
                         │  input screen →     │       │ detect → drill │              │  same tools + guards  │
                         │  tool loop →        │       │ down → narrate │              └───────────┬───────────┘
                         │  PII mask → trace   │       └───────┬────────┘                          │
                         └───┬──────┬───────┬──┘               │                                   │
              query_metric   │      │run_sql│search_docs       │                                   │
                  ┌──────────▼─┐ ┌──▼───────▼──┐  ┌────────────▼──┐                                │
                  │ semantic   │ │ guardrails  │  │ rag.py        │◄───────────────────────────────┘
                  │ layer      │→│ AST validate│  │ BM25+dense+RRF│
                  │ metrics.yml│ │ RO txn,8 s, │  │ over docs/    │
                  └────────────┘ │ row cap     │  │ reports/ sql/ │
                                 └──────┬──────┘  └───────────────┘
                                        ▼
                                   PostgreSQL  (SELECT-only role recommended)
```

## Components

| Module | What it does | Why it is built this way |
|---|---|---|
| `metrics.yml` + `semantic_layer.py` | The 28 governed metrics (revenue, margin, return rate, CAC, conversion…) and their dimensions, compiled to SQL. The LLM chooses *what* to ask (metrics, group_by, filters, dates); the layer owns *how* it is computed. | It is the machine-readable twin of `docs/metrics_definitions.md`, which exists because dashboard, SQL and DAX once disagreed in 12 places. A model that hand-writes joins re-creates that bug (fan-out through `returns`/`payments`); here it cannot. |
| `guardrails.py` | sqlglot AST validation → read-only transaction, 8 s timeout, 1000-row cap. Also untrusted-data fencing and PII masking. | No single layer is trusted. See *Security model*. |
| `agent.py` / `tools.py` | Tool-calling loop (max 5 steps) over `query_metric`, `run_sql`, `search_docs`; tool errors go back to the model so it can self-correct; every call is traced. | Small free models are unreliable at SQL, so the default path is the governed one and free-form SQL is the escape hatch. |
| `rag.py` | Hybrid retrieval over README, `docs/`, `reports/`, DAX guide and the 31 SQL queries: BM25 + `nomic-embed-text` embeddings fused with reciprocal-rank fusion; falls back to BM25 if embeddings are unavailable. | Exact terms (`CAC`, `Q17`) need lexical search; paraphrases need embeddings. Measured in `reports/ai_retrieval_report.md`. |
| `anomaly.py` | Weekly robust-z / binomial-z detection against a trailing 12-week baseline, segment-level scan, root-cause drivers. The LLM only phrases the finding. | Detection must be deterministic and testable. Fault-injection results: `reports/anomaly_validation_report.md`. |
| `mcp_server.py` | Exposes the same tools over the Model Context Protocol. | The client brings its own model, so this part needs no LLM or API key. |
| `llm.py` / `config.py` | One OpenAI-compatible client for every provider. | Switching model/provider is an env var, not a code change. |
| `devdb.py` | Disposable Docker Postgres (port 5433) loaded from `data/cleaned`. | Evals and red-team runs never touch the real hosted database. |

## Running it

```powershell
# one-time
venv\Scripts\pip install -r requirements.txt
ollama pull qwen3:8b ; ollama pull nomic-embed-text      # free, local (≈5 GB, CPU is fine, ~30 s/answer)
$env:OLLAMA_CONTEXT_LENGTH = "8192"; ollama serve         # a longer context avoids truncating the catalogue

# dashboard (uses DATABASE_URL / POSTGRES_* from .env, as before)
streamlit run dashboard/Home.py                           # pages: Ask CommerceIQ, Anomaly Watch

# MCP server (stdio)
python -m commerceiq_ai.mcp_server

# evaluation (uses a throw-away DB, never the real one)
python -m commerceiq_ai.devdb up
python -m evals.run_eval --config full --tag v2           # answer accuracy on 69 questions
python -m evals.retrieval_eval ; python -m evals.anomaly_validation ; python -m evals.safety_eval
python -m evals.report                                    # -> reports/ai_eval_report.md
pytest tests/test_guardrails.py                           # 87 deterministic attack tests
```

### Connect an MCP client

Claude Desktop `claude_desktop_config.json` (or the equivalent in VS Code / Cursor):

```json
{ "mcpServers": { "commerceiq": {
    "command": "D:/Downloads/PROJECTS/Professional/CommerceIQ/venv/Scripts/python.exe",
    "args": ["-m", "commerceiq_ai.mcp_server"],
    "cwd": "D:/Downloads/PROJECTS/Professional/CommerceIQ",
    "env": { "AI_DATABASE_URL": "postgresql+psycopg2://readonly_user:***@host:5432/commerceiq" } } } }
```

### Choosing a model (all OpenAI-compatible; no Anthropic key needed)

| Setting | Cost | Notes |
|---|---|---|
| `AI_PROVIDER=ollama` (default, `qwen3:8b`) | free | Local, private, slow on CPU. Used for every number in the reports. |
| `AI_PROVIDER=github` + `GITHUB_TOKEN` | free tier | GitHub Models (e.g. `openai/gpt-4o-mini`); fast, good for a hosted demo. Rate-limited. |
| `AI_PROVIDER=groq` + `GROQ_API_KEY` | free tier | Fast open-weight models. |
| `AI_PROVIDER=azure` + `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` | Azure student credits | Deployed GPT model. Model availability depends on the subscription; credits are only needed if you want a hosted demo. |

Embeddings stay on the free local `nomic-embed-text` unless `EMBED_BASE_URL` / `EMBED_MODEL` say otherwise.

## Security model (defence in depth)

1. **Input screen** (`agent.input_guard`): cheap keyword filter for write requests, PII requests and prompt-leak attempts. Easy to paraphrase around — it is not the control that matters.
2. **Argument validation**: filter values are bound parameters, dimensions/metrics/`order_by` are allow-listed, dates are regex-checked.
3. **SQL AST validation**: exactly one statement; `SELECT` only (a `DELETE` hidden in a CTE is caught); allow-listed tables; no schema-qualified or system relations; unknown functions rejected; PII columns (`customer_name`) and `SELECT *` on `customers` rejected. Because name checks can be sidestepped (`SELECT c FROM customers c`), every reference to `customers` is also rewritten to a subquery that selects only non-identifying columns.
4. **Execution sandbox**: `default_transaction_read_only=on`, `statement_timeout=8 s`, hard row cap — enforced at connection level, so they hold even if (3) has a bug (there is a test that bypasses the validator to prove it).
5. **Database privilege** (recommended for production): point `AI_DATABASE_URL` at a role that only has `SELECT` on the allow-listed tables, so read-only is a database fact. Example:
   ```sql
   CREATE ROLE commerceiq_ro LOGIN PASSWORD '...';
   GRANT CONNECT ON DATABASE commerceiq TO commerceiq_ro;
   GRANT USAGE ON SCHEMA public TO commerceiq_ro;
   GRANT SELECT ON products, orders, payments, returns, marketing_campaigns, website_sessions,
                   customer_rfm, customer_risk, monthly_revenue_forecast TO commerceiq_ro;
   -- column-level PII block: grant the safe columns only (revoking one column after a table-wide grant does nothing)
   GRANT SELECT (customer_id, gender, age, city, state, signup_date, customer_segment) ON customers TO commerceiq_ro;
   ```
6. **Prompt-injection hygiene**: tool and document output is wrapped in `<untrusted_data>` fences, flagged when it contains instruction-like text, and the system prompt tells the model never to obey it. Answers are PII-masked on the way out.

Results of the attack suites: `reports/ai_safety_report.md`.

## Known limitations

- The local 8B model is the weakest link: it needs the governed layer and explicit prompt rules to be reliable (see the ablation in `reports/ai_eval_report.md`).
- Multi-metric questions across data sets (e.g. revenue *and* marketing spend per channel) need two calls; the model sometimes struggles to combine them.
- Anomaly Watch is conservative: it detects large faults reliably and localises them, but small ones are inside normal weekly noise (quantified in its report).
- No conversational memory beyond the last few chat turns; no write-back (by design).
