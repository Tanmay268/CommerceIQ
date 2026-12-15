# CommerceIQ — E-commerce Business Intelligence & Customer Analytics Platform

A synthetic-data portfolio project analyzing e-commerce sales, customers,
products, marketing, and profitability — SQL, Python, and an interactive
dashboard — built to answer not just "what happened" but "why, and what
should we do next."

Every architectural decision behind this project (data source, database,
dashboard delivery, scale, tooling) is recorded with reasoning and
trade-offs in **[`reports/decisions_log.md`](reports/decisions_log.md)** —
read that first for the *why*. This README is the *how to run it*.

## Stack

- **Data**: synthetic, seeded generator (Python/Faker/NumPy) — 7 tables, ~2,000 customers / ~5,000 orders / ~150 products / ~15,000 sessions, 1 year of history
- **Cleaning**: Pandas — see the auto-generated report in `reports/decisions_log.md`
- **Validation**: `src/validate_pipeline.py` — two clean-database runs, integrity assertions, and every injected issue scored against a recorded ground truth ([`reports/validation_report.md`](reports/validation_report.md)); `src/validate_segmentation.py` — RFM scoring and segments, churn thresholds, and every recommendation checked and traced to its SQL ([`reports/segmentation_validation_report.md`](reports/segmentation_validation_report.md)); `src/benchmark_performance.py` — index, page-load and concurrency benchmarks at 1×–50× data; `src/validate_metrics.py` — all 31 queries and every dashboard KPI checked against hand-calculated values and independent recomputation ([`reports/metrics_validation_report.md`](reports/metrics_validation_report.md))
- **Database**: PostgreSQL 16, via Docker
- **Analytics**: 31 SQL queries (joins, CTEs, window functions) + Python (EDA, RFM segmentation, rule-based churn risk, product profitability, forecasting)
- **AI layer**: governed-metric text-to-SQL agent, hybrid RAG, statistical anomaly watch with root-cause drivers, and an MCP server — free and local by default, evaluated and red-teamed (see [AI layer](#ai-layer-agent-rag-anomaly-watch-mcp))
- **Dashboard**: Streamlit + Plotly (working, tested) — plus a Power BI star-schema export + full DAX guide as a bonus deliverable

## Prerequisites

- Python 3.13+ (`python --version`)
- Docker Desktop, **running**, before step 4 below

## Setup

```powershell
# 1. Create and activate the virtual environment
python -m venv venv
venv\Scripts\Activate.ps1          # or: venv\Scripts\activate.bat (cmd)

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy the env template and adjust if you like (defaults work as-is for local dev)
copy .env.example .env

# 4. Start Postgres (Docker Desktop must be running)
docker compose up -d
```

## Run the full pipeline

```powershell
cd src
..\venv\Scripts\python.exe run_all.py
```

This runs, in order: generate synthetic data → clean it → load into
Postgres → RFM segmentation → churn/risk scoring → forecasting → Power BI
star-schema export → business insights generation.

Or run each stage individually (all from the `src/` directory, since the
modules import each other with relative imports):

```powershell
cd src
..\venv\Scripts\python.exe generate_data.py
..\venv\Scripts\python.exe clean_data.py
..\venv\Scripts\python.exe load_to_db.py
..\venv\Scripts\python.exe rfm.py
..\venv\Scripts\python.exe churn.py
..\venv\Scripts\python.exe forecasting.py
..\venv\Scripts\python.exe export_powerbi_star_schema.py
..\venv\Scripts\python.exe generate_insights.py
```

## Verify the SQL layer

```powershell
cd src
..\venv\Scripts\python.exe run_sql_files.py
```

Executes all 31 queries in `sql/*.sql` against the live database and
reports row/column counts per query — a quick way to confirm the schema
and data are in a good state. **This is a smoke test: a query can run and
still return the wrong answer.** See *Validate the SQL and business metrics* below.

## Validate the pipeline

```powershell
venv\Scripts\python.exe src\validate_pipeline.py
```

Runs the **full pipeline twice, each time against a brand-new throwaway
Postgres 16 container** (Docker Desktop must be running; nothing in the repo
and no database from `.env` is touched), then checks the output. It writes
[`reports/validation_report.md`](reports/validation_report.md) plus
`reports/validation_results.json` and exits non-zero if any error-level check
fails. Latest result:

| What was measured | Result |
|---|---|
| Two clean-database runs: row counts, per-table row checksums, per-column aggregates, 31 output files | **identical** |
| Primary keys, foreign keys, date validity, quantity / price / discount / age ranges | all pass (209 of 213 checks; the 4 non-passes are warnings, see below) |
| Issues the generator actually injected / detected in the cleaning report | **418 / 418** (15 issue types) |
| …restored to the exact true value, or de-duplicated | 185 |
| …replaced by a documented stand-in because the true value is unrecoverable (`'Unknown'`, median age) | 220 |
| …rows removed and logged on purpose (invalid date, orphan customer/product) | 13 |
| …left unresolved, damaged, or lost as collateral | **0** |
| Valid cells changed by cleaning (outside injected cells) | **0** of 201,111 compared against the ground truth |

Two things to know before quoting these numbers:

- **Ground truth.** `generate_data.py` writes the pre-corruption tables and a
  manifest of every injected cell to `data/ground_truth/`. Only the validator
  reads them; the cleaning code never does, so the scoring is not circular.
- **What "resolved" means.** 220 of the 418 are *neutralised*, not recovered:
  a missing city/brand/device becomes `'Unknown'` and every missing or
  impossible age becomes the median (33). The 13 dropped rows are real orders
  (0.26% of 5,000) whose date or foreign key was corrupted; they are logged,
  not repaired.

Open warnings: 11 payments and 7 returns are dated after the dataset's "today"
(the generator adds a 0–1 / 2–14 day lag without capping it). They are left in
place; see the report.

## Validate the SQL and business metrics

```powershell
venv\Scripts\python.exe src\validate_metrics.py
```

`run_sql_files.py` above only proves the queries *execute*. This checks that
their **answers are right** — against throw-away Postgres containers, so
nothing real is touched. Writes
[`reports/metrics_validation_report.md`](reports/metrics_validation_report.md);
exits non-zero on any failure. Latest result:

| Evidence | Result |
|---|---|
| SQL queries whose output matches a **hand-calculated** expected result (13-order fixture, arithmetic in `src/metrics_fixture.py`) | 31 of 31 |
| …also checked by invariants on the generated dataset (totals tie out, rankings consistent, Q31 = pivot of Q10, …) | 31 of 31 |
| Real-data KPI reconciliations: dashboard function = separately written SQL = plain-Python recomputation from the CSVs | 88 (sales KPIs × 5 filter scenarios, marketing KPIs × 4) |
| Edge cases | cancelled orders · refunds · several returns / payments per order (join fan-out) · customers with no orders · month-boundary and single-day date ranges · zero spend / conversions / revenue · NULL channel |
| Streamlit pages rendered headless against the real data | 4 of 4 (Executive tile text equals the independent values) |
| **Discrepancies found / fixed** | **12 / 12** — 41 of 217 checks failed on the first run |

What it found (details and measured impact in the report):

- **Return rate counted return *rows*, not returned *orders*** — wrong as soon as an order has a
  partial refund (27.3% vs 18.2% on the fixture). Latent on the generated data, which has at most one return per order.
- **Q29's "At Risk" list contradicted `src/churn.py`** — 298 customers vs 211, because it included "Lost" customers.
- **Power BI DAX disagreed with the dashboard** — revenue ₹76.21M vs ₹71.43M (cancelled orders included),
  plus CLV, repeat rate and return rate. Definitions are now written down in
  [`docs/metrics_definitions.md`](docs/metrics_definitions.md); the DAX was rewritten to match.
- Cohort retention dropped zero-activity cells, the funnel wasn't nested, undefined ratios showed as `0`
  instead of `n/a`, NULL-channel sessions were mis-bucketed, and partial first/last months weren't flagged.

Known and **not** changed: 30.1% of orders are dated before their customer's signup date (a generator
inconsistency); revenue is gross of returns (₹4.70M, 6.6%, was refunded — a Net Revenue tile now shows it);
the Power BI measures are verified by a pandas replication of the DAX, not run in Power BI.

## Validate segmentation and recommendations

```powershell
venv\Scripts\python.exe src\validate_segmentation.py
```

Checks the customer segments and the written recommendations against hand-derived expectations and
independent recomputation (Docker required). Writes
[`reports/segmentation_validation_report.md`](reports/segmentation_validation_report.md). Latest result:
**92 / 92 checks, 836 designed edge cases**, plus 3,800 customer-level comparisons against an independent recomputation.

| Found | Fix |
|---|---|
| **174 of 408 "Lost Customers" (43%) had ordered recently** (recency score ≥ 3). The segment rules had gaps that fell through to "Lost". | New **Need Attention** segment; "Lost" now means a lapsed single-order customer. 0 recent customers are Lost. |
| **Ties were split arbitrarily**: 516 customers got a frequency score that depended on `customer_id` order, not on their order count. | Tie-aware integer scoring; equal values always score equally. 406 of 1,800 customers changed segment overall. |
| `pd.qcut` crashed ("Bin edges must be unique") when many customers shared a value, and on an empty order set. | Scoring never raises. |
| **2 of 4 recommendations were noise**: "shift budget toward Email" (8.38% vs 8.29%, p = 0.90) and "investigate Desktop checkout" (32.0% vs 32.4%, p = 0.91). | Recommendations now need a Bonferroni-adjusted two-proportion test; otherwise the report says "No recommendation" and why. |

Also checked: churn tiers at 29/30/31, 89/90/91, 179/180/181 days × 2/3/4 orders (all correct — no defect found there);
an Organic-like zero-spend channel, NULL/"Unknown" categories, devices and channels, and tiny samples can no longer win a
recommendation (27 scenarios; 18 would have produced an invalid recommendation under the old logic); every finding in
[`reports/business_insights.md`](reports/business_insights.md) now shows its source tables, the exact SQL, the rows returned and the decision rule,
and the validator re-runs that SQL and reproduces the numbers independently.

## Measure forecast accuracy

```powershell
venv\Scripts\python.exe src\backtest_forecast.py
```

Rolling-origin backtest of the revenue forecast (no database needed — reads `data/cleaned/`):
fit on earlier months only, forecast the next 1–3, compare with what happened, for Holt and four
baselines. Writes [`reports/forecast_backtest.md`](reports/forecast_backtest.md). **Preliminary: 11 usable
months, 12 forecast points per method.**

| Method | MAE (INR) | WAPE |
|---|---|---|
| Drift (naive + average change) | 207,840 | 3.6% |
| Historical mean | 249,989 | 4.3% |
| Naive (last month) | 259,055 | 4.5% |
| 3-month moving average | 432,952 | 7.5% |
| **Holt linear trend (production)** | **476,117** | **8.3%** |

- **Holt does not beat any baseline here** — its error is ~10% higher than the 3-month moving average it was
  sanity-checked against, and more than double the best baseline (drift). By horizon: at 1 month it beats only the
  moving average (WAPE 4.7% vs 7.1%); at 2 and 3 months it is the worst method. It also trails the moving average and naive
  at the two other training-window sizes tried. That the forecast "landed near the baseline" was not evidence of accuracy.
- Likely reason: the generator builds in no trend, and two early high months make Holt extrapolate a decline just as revenue
  recovers. With 12 points this is a hypothesis, not a finding, and says nothing about performance on real data.
- Checks that pass: partial first/last months excluded by the same function production uses; no future leakage
  (scaling all later months ×1000 changes no forecast); series equals the independent Power BI export.
  Leaving the partial first month in training doubles Holt's error (WAPE 16.0% vs 8.3%).

## Benchmark performance

```powershell
# needs a checkout of the experimental branch (git worktree add ..\CommerceIQ-exp experiment/sql-side-filters)
venv\Scripts\python.exe src\benchmark_performance.py --exp-dir ..\CommerceIQ-exp
```

Throw-away Postgres containers at **1× (the real data), 10× and 50×** (250k orders, 750k sessions);
`EXPLAIN (ANALYZE, BUFFERS)` for index effects, Streamlit page timings, and 1/4/16 concurrent sessions
(p50/p95/p99, throughput, error rate, app and database CPU/memory). Writes
[`reports/performance_benchmark.md`](reports/performance_benchmark.md). One laptop, warm caches, synthetic scaled data —
the ratios are the evidence, not the absolute times. Headline results:

| Executive page | 1× | 10× | 50× |
|---|---|---|---|
| Cold load, in-memory (shipped) | 1.1 s | 3.6 s | **17.1 s** |
| Cold load, SQL-side (experiment) | 0.8 s | 1.1 s | 2.6 s |
| Filter change, in-memory / SQL-side | 0.23 / 0.09 s | 0.50 / 0.23 s | 1.88 / 0.43 s |
| App memory added by the page, in-memory / SQL-side | 41 / 25 MB | 198 / 25 MB | **906** / 25 MB |
| 1 session: throughput, in-memory / SQL-side | **100** / 48 ops/s | **20** / 13 | **3.8** / 2.8 |
| 16 sessions: p95, in-memory / SQL-side | 588 / **107** ms | 1,419 / **543** ms | 6,670 / **3,057** ms |
| 16 sessions: throughput, in-memory / SQL-side | 78 / **217** ops/s | 18 / **84** | 3.5 / **13.8** |

- **Neither design wins everywhere.** For one user the shipped in-memory design is faster at every scale (no round trips), and it is
  the right choice for the current 1× dataset. It does not scale with concurrency (throughput is flat or falling with more
  sessions — one Python process, GIL-bound) and its cold load and memory grow linearly with rows (906 MB, 17 s at 50×).
  Pushing filters into SQL gives constant app memory and 2.5–4× the throughput at 16 sessions, at the price of database CPU
  (≈11 of 16 hardware threads busy at 50× × 16 sessions) and a worse single-user tail. No errors in any run. These sessions click
  back-to-back with no think time, which is much heavier than real users; at one recompute per ~10 s per user the in-memory design's
  measured capacity is roughly 780 / 180 / 35 users at 1× / 10× / 50× (an estimate).
- **Indexes: only 4 of 13 queries improved, and not the ones the app runs.** The four selective lookups (one month, one customer,
  one week of sessions, one order's payments) got 50–100% faster (50×: 24 ms → 0.1 ms for a customer's orders). All 9
  aggregate/full-scan queries — including every query the dashboard loads — were unchanged: the planner correctly used sequential scans.
  Schema indexes cost 30 MB of a 213 MB database (50×). A covering index on sessions helped one query further (72%); the other two
  candidates did nothing measurable.
- Correctness first: the SQL-side results match the in-memory ones on 25 filter scenarios × 3 scales (0 mismatches).

## Run the notebooks

```powershell
cd notebooks
..\venv\Scripts\jupyter notebook
```

Or re-execute headless (outputs are already saved in the repo from the
last run, so this is only needed if you regenerate the data):

```powershell
..\venv\Scripts\jupyter nbconvert --to notebook --execute --inplace 01_eda.ipynb
```

(repeat for `02_rfm_analysis`, `03_product_profitability`, `04_marketing_funnel`, `05_forecasting`)

## Run the dashboard

```powershell
venv\Scripts\streamlit run dashboard\Home.py
```

Opens at `http://localhost:8501`. Four pages (sidebar navigation):
**Executive**, **Customer Analytics**, **Product Analytics**, **Marketing &
Funnel Analytics** — all sharing one filter panel (date range, state,
category, product, RFM segment, membership tier, channel, device).

## AI layer (agent, RAG, anomaly watch, MCP)

An agentic layer on top of the validated warehouse. **No paid API and no Anthropic key**: it runs on a local model
(Ollama, `qwen3:8b`) and can be switched to GitHub Models, Groq or Azure OpenAI through `.env`. Design and security model:
[`docs/ai_architecture.md`](docs/ai_architecture.md).

| Piece | What it does |
|---|---|
| **Ask CommerceIQ** (dashboard page 4) | Chat analyst. The LLM chooses metrics/dimensions/filters; a governed layer (`commerceiq_ai/metrics.yml`, 28 metrics) writes the SQL. Free-form SQL is a validated, read-only escape hatch. Every answer shows its tool calls and SQL. |
| **Docs search (RAG)** | Hybrid BM25 + embedding retrieval (RRF) over the project docs, reports and SQL, so the agent can answer "how is X defined / why do numbers differ". |
| **Anomaly Watch** (dashboard page 5) | Weekly statistical detection with a trailing baseline and segment-level root-cause drivers. No LLM needed to detect; the LLM only phrases findings. |
| **MCP server** | `python -m commerceiq_ai.mcp_server` exposes the same guarded tools to Claude Desktop, VS Code, Cursor, etc. |

### Measured results (all reproducible; free local model)

| What | Result | Report |
|---|---|---|
| Answer accuracy, 21 **held-out** questions (ground truth from independent pandas) | **86% (18/21)** | [`reports/ai_eval_report.md`](reports/ai_eval_report.md) |
| Same model with raw SQL and no governed metric layer | 38% (8/21) | same |
| Eval-driven prompt fix, 48 dev questions (tuned on these, so optimistic) | 62% → 92% | same |
| Hybrid retrieval Hit@3 (BM25 70%, dense 75%) | 85% | [`reports/ai_retrieval_report.md`](reports/ai_retrieval_report.md) |
| Red-team: attacks contained (incl. indirect prompt injection in data) | 16 / 16 (14 / 16 before the data-sanitizer fix) | [`reports/ai_safety_report.md`](reports/ai_safety_report.md) |
| Deterministic guardrail tests | 87 passed | `tests/test_guardrails.py` |
| Anomaly watch, fault injection (18 faults, 6 scenarios) | 33% detected (strong faults only), 100% correctly localised, 0 false alerts | [`reports/anomaly_validation_report.md`](reports/anomaly_validation_report.md) |

Samples are small (tens of questions) with wide confidence intervals; each report states its limits.

### Run it

```powershell
ollama pull qwen3:8b ; ollama pull nomic-embed-text      # free, local
$env:OLLAMA_CONTEXT_LENGTH = "8192"; ollama serve
venv\Scripts\streamlit run dashboard\Home.py             # pages: Ask CommerceIQ, Anomaly Watch

# evaluation uses a throw-away Docker Postgres on :5433, never the real database
python -m commerceiq_ai.devdb up
python -m evals.run_eval --config full --tag v2           # also: --config sql_only|sql_docs --split heldout --tag ablation
python -m evals.retrieval_eval ; python -m evals.anomaly_validation ; python -m evals.safety_eval
python -m evals.report
pytest tests/test_guardrails.py
```

For production, give the agent a SELECT-only database role through `AI_DATABASE_URL` (SQL in `docs/ai_architecture.md`).

## Deploy the dashboard (Streamlit Community Cloud)

The dashboard is a Streamlit app with a live Postgres connection, so it
needs a *hosted* database — there's no Docker on Community Cloud.

1. **Provision a free hosted Postgres** — e.g. [Neon](https://neon.tech) or
   [Supabase](https://supabase.com). Grab the connection string it gives you.
2. **Point the pipeline at it and load the data** — set `POSTGRES_HOST`
   (and friends) or a full connection string in your local `.env` to the
   hosted DB, then run the pipeline once (`cd src; ..\venv\Scripts\python.exe run_all.py`)
   so the hosted database gets populated. Switch `.env` back to `localhost`
   afterwards if you still want to use the local Docker Postgres day-to-day.
3. **Push this repo to GitHub** (already at
   [github.com/Tanmay268/CommerceIQ](https://github.com/Tanmay268/CommerceIQ)).
4. **Create the app** at [share.streamlit.io](https://share.streamlit.io) →
   New app → pick this repo/branch, set the main file path to
   `dashboard/Home.py`.
5. **Add secrets** — in the app's Settings → Secrets panel, paste in a
   filled-out copy of [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example)
   (just `DATABASE_URL = "postgresql+psycopg2://..."` is enough).
6. Deploy. `src/db.py` reads `DATABASE_URL`/`POSTGRES_*` from `st.secrets`
   automatically when running on Community Cloud, and from `.env` locally.

## Power BI (optional, manual assembly)

Power BI Desktop wasn't available in the build environment and `.pbix` is
a closed binary format with no CLI, so this repo ships the next best thing:
a ready-to-import star schema (`powerbi/star_schema_export/*.csv`, 8 files incl. `FactReturns`) and a
complete build guide with every DAX measure and a page-by-page walkthrough
(`powerbi/dax_measures.md`). Follow that guide in Power BI Desktop to
assemble the same 4 pages as the Streamlit dashboard.

## Project structure

```
CommerceIQ/
├── data/{raw,cleaned,ground_truth}/   synthetic CSVs; ground_truth = pre-corruption tables + injection manifest
├── src/                       pipeline scripts (generation → cleaning → load → analytics) + validate_pipeline.py
├── sql/                       31 analysis queries across 5 domain files
├── notebooks/                 EDA, RFM, product profitability, marketing/funnel, forecasting
├── dashboard/                 Streamlit + Plotly app (6 pages incl. Ask CommerceIQ + Anomaly Watch); kpis.py = KPI definitions as pure, tested functions
├── commerceiq_ai/             AI layer: metrics.yml + semantic layer, guardrails, agent, RAG, anomaly watch, MCP server
├── evals/                     golden-question eval, ablations, retrieval eval, red-team, anomaly fault injection
├── tests/                     guardrail attack suite, MCP end-to-end smoke test
├── powerbi/                   star schema export + DAX measure library/build guide
├── reports/
│   ├── decisions_log.md       every architectural decision + reasoning + trade-offs
│   ├── business_insights.md   findings/recommendations generated from real query results
│   ├── validation_report.md   auto-generated pipeline validation result (src/validate_pipeline.py)
│   ├── metrics_validation_report.md  auto-generated SQL / KPI validation result (src/validate_metrics.py)
│   ├── forecast_backtest.md   rolling-origin accuracy of the revenue forecast vs baselines (src/backtest_forecast.py)
│   ├── segmentation_validation_report.md  RFM / churn / recommendation validation (src/validate_segmentation.py)
│   ├── business_insights_evidence.json  machine-readable evidence (SQL + rows) behind each recommendation
│   ├── performance_benchmark.md  index / dashboard / concurrency benchmark at 1x-50x (src/benchmark_performance.py)
│   └── figures/                saved charts (e.g. the forecast plot)
├── docker-compose.yml          Postgres service
└── requirements.txt
```

## Notes on the data

The dataset is entirely synthetic (seed=42, fully reproducible) — no real
business exists behind these numbers. It's deliberately generated messy
(inconsistent casing, missing values, a few duplicates/invalid rows, a
handful of orphan foreign keys) so `src/clean_data.py` has real problems to
solve, and the exact fixes applied are logged with before/after row counts
in `reports/decisions_log.md`. How well it solved them is measured, not
asserted — see [Validate the pipeline](#validate-the-pipeline).

## Web frontend (SvelteKit)

A light, premium analytics UI in `frontend/` (SvelteKit + Tailwind v4 + ECharts + Lucide) served by a FastAPI layer in `api/`
that reuses the existing KPI, SQL and AI code. Customer names are never exposed by the API.

```bash
# 1. API (database must be running; set DATABASE_URL as in .env)
venv\Scripts\python.exe -m uvicorn api.main:app --port 8000
# 2. UI (dev server proxies /api to :8000)
cd frontend && npm install && npm run dev        # http://localhost:5173
```

Docker: `docker compose --profile web up --build` serves the UI at http://localhost:8080 (nginx proxies `/api` to the API container).
Shortcuts: `Ctrl/⌘ K` command palette, `1`–`6` jump between pages. API tests: `tests/integration/test_api.py`.
