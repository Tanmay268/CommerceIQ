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
- **Validation**: `src/validate_pipeline.py` — two clean-database runs, integrity assertions, and every injected issue scored against a recorded ground truth ([`reports/validation_report.md`](reports/validation_report.md)); `src/validate_metrics.py` — all 31 queries and every dashboard KPI checked against hand-calculated values and independent recomputation ([`reports/metrics_validation_report.md`](reports/metrics_validation_report.md))
- **Database**: PostgreSQL 16, via Docker
- **Analytics**: 31 SQL queries (joins, CTEs, window functions) + Python (EDA, RFM segmentation, rule-based churn risk, product profitability, forecasting)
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
├── dashboard/                 Streamlit + Plotly app (4 pages); kpis.py = KPI definitions as pure, tested functions
├── powerbi/                   star schema export + DAX measure library/build guide
├── reports/
│   ├── decisions_log.md       every architectural decision + reasoning + trade-offs
│   ├── business_insights.md   findings/recommendations generated from real query results
│   ├── validation_report.md   auto-generated pipeline validation result (src/validate_pipeline.py)
│   ├── metrics_validation_report.md  auto-generated SQL / KPI validation result (src/validate_metrics.py)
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
