# CommerceIQ — Decisions Log

Living record of every architectural decision made while building this project, the reasoning behind it, and the trade-offs considered. Entries are appended chronologically as the build progresses.

---

## 2026-08-21 — Project kickoff & scoping

**Source of truth**: a spec PDF ("E-commerce Business Intelligence & Customer Analytics Platform") describing a portfolio project analyzing e-commerce sales/customers/products/marketing via SQL + Python + Power BI, with an emphasis on *why* metrics moved, not just charting *what* happened.

Before writing any code, the environment was audited and 8 scoping questions were put to the user rather than assumed. Findings and decisions:

### Environment audit
- Python 3.13.7 + pip 25.2 present.
- PostgreSQL not installed: no `psql` on PATH, no Postgres Windows service running.
- Docker CLI 28.3.2 present but the daemon was not running (Docker Desktop installed but stopped).
- Power BI Desktop **not installed**. It is also a closed, binary/proprietary GUI format with no CLI or API — meaning even if installed, Claude Code cannot author or test a `.pbix` file programmatically. This is a hard capability limit, not a preference.
- git 2.55.0 present; working directory was empty and not yet a repo.

### Decision: Data source — fully synthetic
**Choice**: Generate a synthetic dataset from scratch with a seeded Python generator.
**Why**: No real dataset was provided or exists. The PDF's own examples (₹ currency, Chennai/Tamil Nadu, specific KPI numbers) are templates, not real data, so a generator is the only path to an end-to-end working system.
**Trade-off accepted**: Insights and "business recommendations" are illustrative, not real business findings — but they are still computed from the actual generated numbers (via SQL/Python queries), not hand-written, so the *mechanism* is real even though the underlying facts are synthetic.

### Decision: Database — PostgreSQL via Docker
**Choice**: Run Postgres 16 in a Docker container (`docker-compose.yml`), rather than SQLite/DuckDB or a native Postgres install.
**Why**: The user explicitly chose this to match the PDF's spec exactly, over the zero-setup alternatives (SQLite, DuckDB) that were offered as easier options given Postgres wasn't already installed.
**Trade-off accepted**: This introduces a runtime dependency — Docker Desktop must be running for the database layer to work. Docker Desktop was launched in the background immediately after this decision so it has time to boot before it's needed in the pipeline (step 4 of the build).

### Decision: Dashboard — both a working web app and a Power BI asset bundle
**Choice**: Build a fully working, self-tested Streamlit + Plotly dashboard as the primary deliverable, **and** export a Power BI–ready star schema plus a complete DAX measure library and build guide as a bonus.
**Why**: Power BI Desktop isn't installed and its file format can't be produced or verified by Claude Code at all — building *only* a Power BI deliverable would mean shipping something never actually run or tested. The web app is real, working, and independently verifiable (I can start it and check it serves data). The Power BI assets still deliver full portfolio/resume value (`.pbix` is standard for BI analyst roles) — the user assembles it visually using the provided guide.
**Trade-off accepted**: The user has to do the final Power BI assembly step by hand; I cannot verify the finished `.pbix` looks correct.

### Decision: Data scale — small demo
**Choice**: ~2,000 customers, ~5,000 orders, ~150 products, ~15,000 website sessions, 1 year of history — rather than the PDF's example scale (~80,000 orders, ~30,000 customers, 2 years).
**Why**: User chose the faster-to-generate/query/iterate option. At this scale every SQL query, notebook, and dashboard load runs quickly, which matters because the entire pipeline gets re-run multiple times during development and verification.
**Trade-off accepted**: Numbers shown in the final dashboard will be smaller/less "impressive" than the PDF's mockup figures — this is cosmetic and doesn't affect what skills are demonstrated.

### Decision: Git strategy — milestone commits
**Choice**: `git init` now, with a commit at the end of each major build stage (schema, cleaning, SQL, RFM/churn, forecasting, dashboard, Power BI export, insights/docs).
**Why**: Produces a reviewable, portfolio-style commit history showing the build progression, which the user can point to as evidence of process, not just a final-state dump.

### Decision: Decisions documentation format — Markdown only
**Choice**: This file (`reports/decisions_log.md`), plain Markdown, no binary PDF export.
**Why**: The user explicitly chose Markdown-only over generating an actual `.pdf` file. Markdown is git-diffable (each append shows as a clean diff) and requires no extra library (e.g. fpdf2/reportlab) to maintain live throughout the build.

### Decision: Forecasting — included as an opt-in module
**Choice**: Build `src/forecasting.py` + a forecasting notebook (moving average + exponential smoothing on monthly revenue).
**Why**: The PDF explicitly frames forecasting as optional/advanced and *not* the foundation of the project — it recommends adding it only once the core system works. The user opted in anyway. To honor the PDF's own caution, forecasting is kept as an isolated module that depends on the core pipeline's output but that the core pipeline does not depend on — if forecasting were skipped or broken, everything else still stands alone.

### Decision: Python environment — venv + requirements.txt
**Choice**: Standard library `venv` and a pinned `requirements.txt`, over Poetry.
**Why**: `venv` ships with the already-installed Python 3.13; Poetry would be an extra tool to install first for no benefit at this project's size.

### Decision: Repository structure
**Choice**: A flat, purpose-named top-level layout (`data/`, `src/`, `sql/`, `notebooks/`, `dashboard/`, `powerbi/`, `reports/`) rather than nesting everything under a single `ecommerce-business-analytics/` folder as the PDF's example tree shows.
**Why**: The working directory (`CommerceIQ`) already *is* the project root, so an extra nested folder would be redundant. Naming otherwise follows the PDF's suggested structure closely (SQL files numbered by analysis domain, notebooks numbered by pipeline stage, etc.).

---

*(Further entries are appended below as each build stage completes, in particular: exact row counts and every data-quality issue found/fixed during cleaning, why each SQL technique was chosen where it was, model choices in forecasting, and any deviations from this initial plan.)*

---

## 2026-08-21 — `reports/business_insights.md`: two corrections made during generation

`src/generate_insights.py` runs real queries and writes Finding/Recommendation pairs — no numbers are
hand-written — but the first draft output surfaced two things worth catching before calling it done:

1. **Channel recommendation nonsensical for unpaid traffic.** The first version picked whichever channel
   had the single highest session-conversion rate and recommended "shift budget toward it" — which broke
   when that channel was **Organic** (zero marketing spend; there's no budget to shift *toward* free
   traffic). Fixed by splitting the comparison: the budget-shift recommendation now only considers
   paid/owned channels, with Organic shown separately for context.
2. **Data-cleaning artifact leaking into a "finding."** The device-checkout-completion finding was
   initially won by `device = 'Unknown'` — the placeholder `clean_data.py` fills in for the ~1% of
   sessions where the raw device value was missing (see the cleaning report below). Reporting a data-
   quality placeholder as if it were a real device segment would be misleading, so that finding now
   explicitly excludes `Unknown` and compares only real device values.

Also worth being honest about: the corrected device finding ended up with a very small gap (32.0% vs.
32.4%) — the synthetic generator has no deliberate device-driven checkout effect built in, so this
particular finding is closer to noise than signal. It's left in because the pipeline is meant to
demonstrate the *mechanism* (real query → real number → written finding) on a portfolio-scale synthetic
dataset, not to claim a discovered business truth — that caveat applies to every finding in this file,
consistent with the trade-off accepted in the very first decision above.

---

## 2026-08-21 — Project complete: end-to-end verification summary

All 10 build-sequence milestones from the plan are done, each as its own git commit. Final verification
status:

- **Data generation**: 7 CSVs, seeded/reproducible (seed=42), deliberately messy.
- **Cleaning**: every injected issue fixed and logged above with before/after row counts.
- **Database**: Postgres 16 in Docker, schema applied, all 7 tables loaded with row counts verified equal
  to the cleaned CSVs (`load_to_db.py`'s built-in assertion).
- **SQL**: all 31 queries across 5 files execute successfully against the live DB (`run_sql_files.py`).
- **Python analytics**: RFM (1,800 customers scored, 7 segments), rule-based churn/risk (2,000 customers,
  5 tiers), product profitability, forecasting (Holt linear trend, partial-month bug found and fixed
  mid-build — see the forecasting entry above) — all 5 notebooks executed headless with zero exceptions.
- **Dashboard**: Streamlit + Plotly, 4 pages, verified via HTTP smoke test (200 OK on all page routes plus
  `/_stcore/health`, clean server log) — not a visual browser check, since no browser tool was available in
  this environment; the user should still open it and look before considering it fully verified end-to-end.
- **Power BI**: star schema exported + full DAX/build guide written, but **not** independently verified —
  Power BI Desktop isn't installed and `.pbix` can't be produced or tested by Claude Code at all. This is
  the one deliverable in the repo that hasn't been run, only authored against the documented schema.
- **Business insights**: generated from real query results, two issues caught and fixed during generation
  (see above).

**Known limitations, stated plainly:**
- All data is synthetic; findings are illustrative of the *mechanism*, not real business discoveries.
- Marketing ROAS/CAC use a documented proxy attribution model (conversions × overall AOV), because orders
  carry no channel/campaign_id in this schema.
- The Power BI deliverable is guide + data only, not a verified `.pbix`.
- Running the project requires Docker Desktop to be running (Postgres dependency, chosen deliberately over
  zero-setup alternatives to match the source spec exactly).

---

## 2026-08-21 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

## 2026-08-21 — Forecasting module: excluding partial months

While building `src/forecasting.py` (optional module, RFM/churn/SQL do not depend on it), the first Holt
linear-trend forecast came out oddly high (₹6.9-7.2M vs. a ₹5.5M moving-average baseline). Root cause: the
1-year history window (`TODAY - 365 days` to `TODAY`) starts and ends mid-month, so both the first bucketed
month (2025-08, ~11 days of data) and the last (2026-08, ~21 days of data) are partial months with
artificially low revenue — the trend model was reacting to two fake dips at each end of the series.

**Fix**: `get_monthly_revenue()` now drops both the first and last monthly bucket when they correspond to
the known partial-month boundaries, before fitting. Re-run result: forecast (₹5.72-5.74M) now sits close to
the moving-average baseline (₹5.85M), which is the expected sanity-check relationship for a low-trend series
— confirms the fix, not just a difference.

**Also observed**: `ExponentialSmoothing` raised a `ConvergenceWarning` on this ~11-point series even after
the fix — expected at this sample size (the optimizer's tolerance isn't reliably reachable with so few
points) and the resulting parameters were still stable/sane, so the warning is caught and suppressed locally
in `forecast_holt()` rather than treated as an error or silenced globally.

---

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized inconsistent state casing/spelling (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized category text: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 5007

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-09-29 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized inconsistent state casing/spelling (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized category text: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 5007

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-09-29 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized inconsistent state casing/spelling (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized category text: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 5007

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-09-30 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized inconsistent state casing/spelling (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized category text: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 5007

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-09-30 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized inconsistent state casing/spelling (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized category text: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 5007

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-10-16 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized 78 inconsistent state casing/spelling values (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized 11 category values: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Removed 20 duplicate payment rows (same order_id paid twice, left over from duplicated orders)
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 4987

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-10-16 — Pipeline validation against a recorded ground truth

Added `src/validate_pipeline.py` (run: `venv\Scripts\python.exe src\validate_pipeline.py`, needs Docker). It runs `run_all.py` twice, each time in an isolated copy against a brand-new `postgres:16` container, so the database is genuinely empty and neither the repo nor the Neon database in `.env` is touched. Full results: [`reports/validation_report.md`](validation_report.md).

### Decision: record the pre-corruption data
`generate_data.py` now also writes `data/ground_truth/` (each table before corruption + a manifest of every cell changed). Pure bookkeeping, no extra random draws — the raw CSVs are byte-identical to before. The cleaning code never reads it.

### Result
- **Reproducibility:** two clean-database runs gave identical row counts, per-table row checksums, per-column aggregates and 31 output files.
- **Integrity:** primary keys, foreign keys, date validity and quantity/price/discount/age ranges all pass (209 of 213 checks; 0 errors; 4 warnings below).
- **Injected vs detected vs resolved:** 418 issues actually injected (the generator's own summary claimed 441 — state casing 78 not 100, category casing 11 not 12, because some injector variants are no-ops); 418 detected; 185 restored to the exact true value; 220 neutralised (`'Unknown'` / median age, true value unrecoverable); 13 dropped by design and logged; 0 unresolved, 0 damaged.
- **No silent damage:** 0 of 201,111 valid cells compared against the truth were altered; 0 legitimate records lost without a logged reason. The 13 dropped rows are real orders (0.26% of 5,000) whose date or foreign key was corrupted.
- The figures previously quoted in docs — 15 duplicate customer rows and 6 age outliers — are correct. The 6 outliers are *imputed with the median (33)*, not repaired, and all six have the same value (0).

### Defects found and fixed
- **Duplicate payments:** each duplicated order also produced a second payment with a different `payment_id`, so `drop_duplicates()` missed them (cleaned `payments` = 5,007 rows for 4,987 orders). Latent — no query, page or notebook reads `payments` — but any `SUM(amount)` would have double-counted 20 orders. `clean_data.py` now keeps the first payment per order (4,987 rows; the cleaning report logs "Removed 20 duplicate payment rows"). Only `data/cleaned/payments.csv` changed.
- **Export row order:** `DimCustomer.csv` / `DimChannel.csv` differed between runs (no `ORDER BY`), added.
- **Uncounted fixes:** the cleaning report now states how many state and category values it normalised.

### Known and left as-is
- 11 payments and 7 returns are dated after the dataset's "today" (the generator's date lag isn't capped). Reported as warnings; capping would change the committed dataset.
- Each `random.choice([...])` in the generator is evaluated once, so the 6 age outliers all equal 0 and the 5 invalid order dates are all the same empty string.
- The Neon database behind the deployed dashboard was not touched; it still holds the 20 extra payment rows until `run_all.py` is next pointed at it.

---

## 2026-10-16 — Data cleaning (automated report from `src/clean_data.py`)
Cleaning CommerceIQ raw data...

### customers
- Raw row count: 2015
- Removed 15 exact duplicate rows
- Normalized 78 inconsistent state casing/spelling values (e.g. 'TAMILNADU' -> 'Tamil Nadu')
- Filled 20 missing city values with 'Unknown'
- Treated 6 impossible age values as missing; imputed all 46 missing ages (incl. those outliers) with the median age (33)
- Cleaned row count: 2000

### products
- Raw row count: 150
- Removed 0 exact duplicate rows
- Standardized 11 category values: 15 distinct raw spellings -> 6 canonical categories
- Filled 4 missing brand values with 'Unknown'
- Cleaned row count: 150

### orders
- Raw row count: 5020
- Removed 20 exact duplicate rows
- Fixed 8 negative quantity values (took absolute value)
- Dropped 5 rows with invalid/unparseable order_date
- Dropped 4 rows with an order customer_id not present in customers
- Dropped 4 rows with an order product_id not present in products
- Cleaned row count: 4987

### payments
- Raw row count: 5020
- Dropped 13 rows referencing an order_id no longer present after order cleaning
- Removed 20 duplicate payment rows (same order_id paid twice, left over from duplicated orders)
- Recomputed 50 missing amount values from order price x qty x (1-discount); dropped 0 rows that still couldn't be recomputed
- Cleaned row count: 4987

### returns
- Raw row count: 298
- Dropped 1 rows referencing an order_id no longer present after order cleaning
- Fixed 3 negative refund_amount values (took absolute value)
- Cleaned row count: 297

### marketing_campaigns
- Raw row count: 24
- No injected issues; parsed dates and passed through unchanged
- Cleaned row count: 24

### website_sessions
- Raw row count: 15000
- Filled 150 missing device values with 'Unknown'
- Dropped 0 rows with a non-null customer_id not present in customers (null customer_id = anonymous session, kept as valid)
- Cleaned row count: 15000

All cleaned tables written to data/cleaned/.

---

## 2026-10-16 — SQL and business-metric validation

Added `src/validate_metrics.py` (needs Docker; writes [`reports/metrics_validation_report.md`](metrics_validation_report.md)). `src/run_sql_files.py` only proves the 31 queries *execute* — this checks the answers.

### Method
- **Hand-calculated fixture** (`src/metrics_fixture.py`): 13 orders / 6 customers / 4 products / 4 campaigns / 13 sessions with every expected number worked out by hand (arithmetic in the comments). Built to contain cancelled orders, an order with two return rows and one with two payments (join fan-out), a customer with no orders, an order dated before signup, month-boundary dates, zero spend / impressions / conversions / revenue, and a NULL channel. All 31 queries and every KPI function are asserted against it, plus a metamorphic test: adding extra return / payment rows to already-returned orders must not change any query result or revenue / rate KPI.
- **Three-way reconciliation on the generated data:** each dashboard KPI (`dashboard/kpis.py`) vs a separately written SQL query vs a plain-Python recomputation from `data/cleaned/*.csv`, over 5 sales and 4 marketing filter scenarios.
- **Invariants for every query**, cross-checks against `src/rfm.py` / `src/churn.py`, a pandas replication of the Power BI DAX, and a headless render of all four Streamlit pages.
- To make the dashboard testable its KPI formulas moved into `dashboard/kpis.py`; SQL loaders and filters into `dashboard/queries.py`.

### Result
First run: **41 of 217 checks failed** (4 were errors in the harness, corrected; 37 traced to 12 real discrepancies). After the fixes: **218 of 218 pass**; 88 real-data KPI reconciliations agree three ways; all 31 queries match their hand-calculated result and their invariants.

### Discrepancies found and fixed (12)
1. Return rate counted return rows, not returned orders (dashboard, Q17, DAX). Latent on the data (≤ 1 return per order).
2. Q17 used all orders (incl. cancelled) as denominator, unlike the dashboard.
3. Q29 "At Risk" = 298 customers vs 211 in `customer_risk` — it included customers `churn.py` classes as Lost.
4. Funnel not nested: Product View 14,740 vs 14,770 (30 cart sessions with one page view).
5. Q26 pure-SQL RFM: frequency score agreed with `src/rfm.py` for only 63% of customers (non-deterministic ties); now 100%.
6. Q10 / Q31 omitted zero-activity cohort cells (latent on the data).
7. Q18 compared across gaps in sales (latent in the top 15).
8. NULL channel counted as Paid in Q24 and dropped from the dashboard channel table (latent: no NULL channels).
9. CAC / ROAS / CTR / margin / CLV shown as 0, NaN or inf when undefined; SQL gave NULL. Now `n/a`.
10. Partial first / last months (last month −22.9% MoM) unflagged; `is_partial_month` added to Q2 / Q30 and a chart caption.
11. "Revenue" is gross of returns: ₹4.70M (6.58%) of ₹71.43M was refunded. Added Returned Orders, Refunds and Net Revenue tiles.
12. Power BI DAX disagreed with the dashboard (revenue ₹76.21M vs ₹71.43M, orders 4,987 vs 4,678, CLV 38,106 vs 39,686, repeat rate 70.15% vs 74.11%, return rate 5.96% vs 6.35%). Rewritten; `FactReturns` added to the star-schema export; the export queries now have `ORDER BY`.

### Known and left as-is
- **30.1% of orders (1,503 of 4,987) are dated before their customer's `signup_date`** — the generator draws them independently. Cohort retention ignores pre-signup-month activity.
- Revenue includes Pending (8.0%) and Shipped (10.4%) orders; profit excludes shipping, refunds and fees; campaigns overlapping a date filter are counted in full; device `Unknown` is shown as a segment in Q25.
- Power BI measures verified only by replicating the DAX in pandas.
- Metric definitions are now in [`docs/metrics_definitions.md`](../docs/metrics_definitions.md).

---

## 2026-10-16 — Forecast accuracy backtest

Added `src/backtest_forecast.py` (no database needed; writes [`reports/forecast_backtest.md`](forecast_backtest.md)). The earlier check — the Holt forecast "landed near" the 3-month moving average — was a sanity check, not proof of accuracy.

### Method
Rolling-origin, expanding window: for each origin the model is fitted on earlier months only and forecasts the next 1–3 months, which are compared with actuals. Methods: naive, 3-month moving average, drift, historical mean, and Holt exactly as production fits it. Metrics: MAE, WAPE (headline), bias; MAPE shown because no month is zero. `forecasting.trim_partial_months()` was extracted so the backtest and production exclude partial months with the same code.

### Result (preliminary: 11 usable months, 5 origins, 12 forecast points per method)
| Method | MAE (INR) | WAPE |
|---|---|---|
| Drift | 207,840 | 3.6% |
| Historical mean | 249,989 | 4.3% |
| Naive | 259,055 | 4.5% |
| 3-month moving average | 432,952 | 7.5% |
| Holt (production) | 476,117 | 8.3% |

Holt beat none of the baselines (WAPE ~10% above the moving average, ~2.3× the best). Same direction with minimum training windows of 5 and 7 months. No error reduction to report. Checks passing: partial first/last months excluded; no future leakage (scaling all later months ×1000 changes no forecast); series matches the independent Power BI export. Leaving the partial first month in training doubles Holt's error (WAPE 16.0% vs 8.3%).

### Caveats / not done
- 12 forecast points, overlapping in time: descriptive, not statistically significant. No seasonal model could be tested (needs ≥ 2 years).
- Probable cause (hypothesis): the generator has no trend, so Holt extrapolates noise.
- Production model not changed; the forecast is documented as indicative.

---

## 2026-10-17 — Performance benchmark (indexes, dashboard, concurrency)

Added `src/benchmark_performance.py` (+ `benchmark_data.py`, `benchmark_report.py`); report: [`reports/performance_benchmark.md`](performance_benchmark.md). `psutil` added to requirements. The Executive page's chart aggregates moved into `kpis.executive_charts()` so the benchmark runs exactly the page's computation.

### Method
Throw-away Postgres 16 containers at 1× (real data), 10× and 50× (250k orders / 750k sessions; synthetic, same schema, seeded). Per scale: `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` of 13 queries under three index configurations (PK only / the schema's 8 indexes / + 3 candidates), 7 warm runs after a discarded warm-up, plan inspected for the index actually used, "faster" only if > 10% and the min–max ranges don't overlap; AppTest cold/warm/filter-change timings with process RSS; and 1 / 4 / 16 simulated concurrent sessions for 10 s each (p50 / p95 / p99, throughput, errors, app and `docker stats` CPU/memory), for the shipped in-memory design and for the SQL-side experiment on branch `experiment/sql-side-filters` (commit 7dcfe02: `dashboard/sql_backend.py`, `Home_sql.py`, Executive page only). Each memory-sensitive measurement ran in its own subprocess.

### Results
- **Correctness first:** SQL-side == in-memory on 25 filter scenarios × 3 scales, 0 mismatches. 0 errors in all 18 concurrency runs.
- **Indexes:** 4 of 13 queries faster at every scale (selective lookups; 50×: customer's orders 24.2 → 0.1 ms, one month 32 → 16 ms, one week of sessions 35.7 → 11.2 ms → 3.1 ms with a covering index, one order's payments 25.8 → 0.1 ms); 9 unchanged, including the dashboard's loader query and every aggregate (Q1 601 → 583 ms at 50×). Schema indexes: 30 MB of 213 MB, 2.9 s to build.
- **In-memory design:** Executive cold load 1.13 / 3.62 / 17.08 s, warm rerun 0.10 / 0.57 / 2.30 s, filter change 0.23 / 0.50 / 1.88 s, memory +41 / 198 / 906 MB (cached frames 8 / 83 / 417 MB). Throughput flat in sessions (100 → 78 ops/s from 1 to 16 sessions at 1×; 3.8 → 3.5 at 50×).
- **SQL-side:** cold 0.82 / 1.09 / 2.61 s, filter change 0.09 / 0.23 / 0.43 s, app memory +25 MB at every scale; 16 sessions: p95 107 / 543 / 3,057 ms and 217 / 84 / 13.8 ops/s vs in-memory 588 / 1,419 / 6,670 ms and 78 / 18 / 3.5 ops/s. But one session: in-memory faster at every scale (100 / 20 / 3.8 vs 48 / 13 / 2.8 ops/s), and the database used ≈ 2.3 / 9.9 / 10.9 cores at 16 sessions.

### Decision
Keep the in-memory design and the schema indexes for this dataset; do not merge the experiment. SQL-side wins on throughput/p95 from 4 closed-loop sessions at every scale, but with realistic think time (~10 s) the in-memory design's capacity is roughly 780 / 180 / 35 users at 1× / 10× / 50× (an estimate), so the switch is worth making around 10×–50× data or a few dozen simultaneous users. Candidate indexes not added (1 of 3 helped one query).

### Caveats
One laptop (1.9–2.8 GB RAM free, other applications open), warm caches only, simulated in-process sessions, uniform synthetic data, one page ported. The in-memory baseline is untuned and the SQL-side version re-scans `orders` six times per interaction; neither optimisation was measured.

---

## 2026-10-17 — Segmentation and recommendation validation

Added `src/validate_segmentation.py` (Docker; writes [`reports/segmentation_validation_report.md`](segmentation_validation_report.md)). 92 checks, 836 designed edge cases, plus 3,800 customer-level comparisons against an independent recomputation, all passing after the fixes. Mutation test: with five defects re-introduced the validator fails 31 checks and reproduces the original real-data measurements.

### Found and fixed
- **RFM rule gaps:** score combinations not matched by any rule fell through to "Lost Customers". 174 of 408 "Lost" customers had a recency score ≥ 3 (13 of 125 combinations). Added a **Need Attention** segment (r ≥ 3 residual); "Lost" = r ≤ 2 and one order. RFM now has **8 segments**.
- **Ties:** frequency used `rank(method='first')`, so equal order counts got different scores (516 customers; 41 of 136 identical-score cells had > 1 segment). `pd.qcut` raised "Bin edges must be unique" on shared values and crashed on empty input. Replaced by tie-aware integer scoring `min(5, 5·(2·rank_min + ties − 2) // (2N) + 1)`; also reproduced in SQL (Q26), now identical to `customer_rfm` for all customers. 406 of 1,800 customers changed segment (At Risk 403 → 316, Lost 408 → 310, New 184 → 90, Need Attention 0 → 201, Loyal 293 → 335, Champions 272 → 290).
- **Recommendations:** the old logic printed "shift budget toward Email" (8.38% vs 8.29%, p = 0.90) and "investigate Desktop checkout" (32.0% vs 32.4%, p = 0.91): both now "No recommendation". Added guards: placeholder/NULL values never win; channels must carry spend and ≥ 100 sessions (replacing a hard-coded 'Organic' name check); devices ≥ 50 cart sessions; categories ≥ 5% of revenue and ≥ 2 pp below blended margin; rate differences need a Bonferroni-adjusted two-proportion z-test; no self-comparison. 18 of 27 scenarios would have produced an invalid recommendation under the old logic.
- **Traceability:** each finding now records source tables, exact SQL, returned rows and decision rule (`reports/business_insights.md` + `business_insights_evidence.json`); the validator re-executes the SQL and reproduces the evidence from `data/cleaned` with independent pandas.
- **Churn tiers:** no defect (52 boundary combinations, 30 boundary customers through the database, Q29 agreement). Thresholds became named constants in `churn.py`.

### Side effects / caveats
- `reports/business_insights.md`, `powerbi/star_schema_export/DimCustomer.csv` regenerated. Notebook 02's saved outputs still show the old segmentation (not re-executed; needs the DB).
- Frequency scores now have gaps (no customer scores 2: 520 customers share exactly 2 orders) — the honest result of ties.
- Thresholds are judgement calls. Segment definitions and the real-world effect of the recommended actions are not validated.
