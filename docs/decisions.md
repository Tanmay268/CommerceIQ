# CommerceIQ — Decisions

This is a curated, organized explanation of **every meaningful choice** made
while building CommerceIQ, and *why* it was made that way. Each entry
follows the same shape: **Decision → Why → Alternatives considered →
Trade-off accepted.**

This file is the readable, grouped-by-topic version. The full raw,
chronological, timestamped build log (including the exact data-cleaning
reports with row counts) lives in
[`reports/decisions_log.md`](reports/decisions_log.md) — read that if you
want the blow-by-blow history. Read *this* file if you want to understand
the reasoning quickly, e.g. before an interview or a code review.

---

## 1. Data & scope decisions

### 1.1 Use fully synthetic data
**Decision:** Generate an entire fake-but-realistic e-commerce dataset with
a seeded Python script, rather than use a real dataset.

**Why:** No real dataset was available. Building a working, end-to-end
system (schema → cleaning → SQL → dashboard) requires *some* data to flow
through it, and a generator was the only path that didn't depend on
finding/licensing a suitable public dataset.

**Alternatives considered:** Using a public Kaggle e-commerce dataset.
Rejected because public datasets rarely match the exact schema/scenario
needed (Indian e-commerce context, specific KPI columns, deliberately
messy data for a cleaning step to fix) — shaping one dataset from scratch
was more controllable.

**Trade-off accepted:** Every "business insight" in this project is
illustrative of *how* the analysis is done, not a real discovered business
truth. This is stated plainly everywhere insights are shown, rather than
implied to be real findings.

---

### 1.2 Small data scale (~2,000 customers, ~5,000 orders)
**Decision:** Generate roughly 2,000 customers, 150 products, 5,000
orders, and 15,000 website sessions over 1 year — a small, fast-to-iterate
scale, not a "look how big this is" scale.

**Why:** At this size, every SQL query, notebook cell, and dashboard page
load runs in well under a second, which matters because the whole pipeline
gets re-run repeatedly during development, and the dashboard needs to feel
snappy in a portfolio demo.

**Alternatives considered:** A much larger dataset (~30,000 customers,
~80,000 orders) to look more "production-scale."

**Trade-off accepted:** The final numbers shown (revenue totals, etc.) look
smaller/less impressive than a big-company dashboard. This is purely
cosmetic — it doesn't change which skills the project demonstrates (SQL
joins/window functions, pandas segmentation logic, dashboard design all
work identically at any scale).

---

### 1.3 Deliberately inject messy data
**Decision:** `generate_data.py` intentionally creates duplicate rows,
inconsistent text casing, missing values, invalid dates, negative numbers,
and orphan foreign keys — then `clean_data.py` has to find and fix all of
them.

**Why:** Real e-commerce exports are never clean. A project that only ever
sees perfect data can't demonstrate real data-cleaning skill. Injecting
known, deliberate issues means the cleaning step can be verified against a
known-correct answer.

**Trade-off accepted:** None significant — this only adds value, since the
"messiness" is fully controlled and doesn't risk the pipeline breaking in
unpredictable ways.

**Caveat found later (see 1.4):** the *nominal* counts the generator prints
overstate what it actually corrupts, and a few injectors always pick the same
value, so the injected problems are less varied than they look.

---

### 1.4 Validate the pipeline against a recorded ground truth
**Decision:** `generate_data.py` now also writes `data/ground_truth/` (every
table as it looked *before* corruption, plus a manifest listing each cell it
changed). `src/validate_pipeline.py` runs the whole pipeline twice from an
empty, throwaway Postgres container and scores the result against that truth.

**Why:** "I injected 15 duplicates and the cleaner removed 15" is a claim, not
evidence — it says nothing about whether cleaning damaged valid data, dropped
real records, or behaves the same twice. The ground truth makes each of those
measurable. The recording is pure bookkeeping (no extra random draws), so the
raw CSVs stayed byte-identical.

**What it found** (all fixed except where noted):
- **Duplicate payments.** The generator creates one payment per *order row*, so
  each of the 20 duplicated orders also got a second payment with the same
  `order_id`. `drop_duplicates()` could not see them (different `payment_id`),
  so the cleaned `payments` had 5,007 rows for 4,987 orders. No current query,
  dashboard page or Power BI table reads `payments`, so no reported number was
  wrong — but any future `SUM(amount)` would have double-counted 20 orders.
  Fixed in `clean_data.py` (keep the first payment per order); now 4,987.
- **Non-deterministic export.** Two runs from an empty database produced
  identical tables but different `DimCustomer.csv` / `DimChannel.csv`, because
  the export queries had no `ORDER BY`. Added.
- **The report didn't count two fixes.** State-casing and category-casing
  fixes were logged without a number. They are counted now (78 and 11).
- **Nominal ≠ actual.** The generator's summary says ~100 state values and 12
  categories are corrupted; only 78 and 11 actually changed (some injector
  variants return the original value). Real total: 418 injected, not 441.
- **Low variety (not changed).** Each `random.choice([...])` is evaluated once,
  so all 6 age outliers are `0` and all 5 bad order dates are the same empty
  string. The cleaner is therefore tested against less variety than the docs
  suggest.
- **Future-dated events (not changed).** 11 payments and 7 returns are dated
  after the dataset's "today" because the lag isn't capped. Left as-is because
  capping would change the committed dataset; reported as warnings.

**What it showed about the cleaning:** all 418 injected issues were detected
(418/418); 185 were restored to the exact true value, 220 were replaced by a
documented stand-in (`'Unknown'` / median age, true value unrecoverable), 13
were dropped on purpose; none were left unresolved or damaged, and 0 of
201,111 valid cells compared against the truth were altered. The 13 dropped
rows are legitimate orders (0.26% of 5,000) whose date/FK was corrupted.

**Alternatives considered:** asserting only the generator's printed counts
(circular — it can't catch the payments bug); validating against the Neon
database (would drop the tables behind the live dashboard); a mocked or
SQLite database (wouldn't exercise the real schema, FKs or loader).

**Trade-off accepted:** the validator needs Docker and takes about a minute
for two runs, so it lives outside `run_all.py`. The ground truth is only as
good as the generator's own bookkeeping — a corruption it fails to record is
invisible to the validator; the "cells outside injected cells must equal the
truth" check limits, but doesn't eliminate, that risk.

---

## 2. Database & infrastructure decisions

### 2.1 PostgreSQL via Docker (not SQLite/DuckDB, not a native install)
**Decision:** Run Postgres 16 inside a Docker container via
`docker-compose.yml`.

**Why:** Postgres is what most real-world analytics/BI roles actually use
in production, and demonstrating comfort with a real client-server
relational database (not a local file-based DB) has more portfolio value.
Docker was chosen over a native Postgres install because it's disposable,
reproducible, and doesn't touch the host machine's global state.

**Alternatives considered:** SQLite or DuckDB — genuinely easier (zero
setup, no daemon to run), and were explicitly offered as options. Rejected
in favor of matching the target skill set exactly.

**Trade-off accepted:** Docker Desktop must be running before the pipeline
or dashboard can connect to the database — a real runtime dependency that
SQLite/DuckDB wouldn't have had.

---

### 2.2 One shared `db.py` connection helper
**Decision:** All database access — pipeline scripts and the dashboard —
goes through a single `get_engine()` / `get_database_url()` helper in
`src/db.py`.

**Why:** Connection logic (how to build the connection string, where
credentials come from) needs to differ between local development (`.env`
+ Docker) and cloud deployment (Streamlit `st.secrets` + hosted Postgres).
Centralizing it in one place means every script and every dashboard page
automatically works in both environments without being aware of the
difference.

**Trade-off accepted:** None — this is a straightforward DRY (don't repeat
yourself) win with no real downside at this project's size.

---

### 2.3 Schema recreated from scratch on every load (`DROP TABLE ... CASCADE`)
**Decision:** `00_schema.sql` starts by dropping every table (if it
exists) before recreating it, and `load_to_db.py` always runs the full
schema file before loading data.

**Why:** Makes the pipeline idempotent — running `run_all.py` twice in a
row produces the exact same database state both times, with no leftover
or duplicated rows to reason about.

**Alternatives considered:** Incremental migrations (only apply schema
changes since last run). Rejected as unnecessary complexity for a project
where the whole pipeline is meant to be re-runnable from zero at any time.

**Trade-off accepted:** This would be unacceptable in a real production
system with live, irreplaceable data — dropping tables is a destructive
operation. It's safe here only because the entire dataset is regenerable
synthetic data.

---

## 3. Analytics approach decisions

### 3.1 RFM segmentation done in Python/pandas, not pure SQL
**Decision:** `src/rfm.py` computes RFM scores and maps them to named
segments (Champions, At Risk, etc.) using pandas — even though the exact
same metric is also demonstrated in pure SQL (`sql/05_advanced_analysis.sql`,
using the same tie-aware rank formula — originally `NTILE()`, which split tied
values arbitrarily; see 3.6).

**Why:** The RFM *metrics* (recency/frequency/monetary, quintile scoring)
are naturally set-based and SQL does them well. But the *score-to-segment
mapping* (e.g. "r≥4 and f≥4 and m≥4 → Champions") is a chain of business
rules, which reads far more clearly as an `if/elif` chain in Python than
as nested `CASE WHEN` SQL. Using the right tool for each half of the
problem, rather than forcing one language to do both.

**Trade-off accepted:** The "real" segmentation the dashboard uses lives
in two places conceptually (SQL computes the same numbers separately, for
demonstration) — a minor duplication, clearly commented in the SQL file so
it's not mistaken for the dashboard's actual data source.

---

### 3.6 Segments and recommendations validated; tie-aware scoring, a new segment, statistically gated advice
**Decision:** `src/validate_segmentation.py` tests RFM scoring/segments, churn tiers and every recommendation; the
defects it found were fixed in `rfm.py`, `generate_insights.py`, `churn.py` (constants only) and `sql/05` Q26.

**What it found (real data, before the fix):**
- **Recent customers labelled "Lost".** The segment rules were an `if` chain with gaps: any combination not matched above
  (e.g. recency score 3 with one order, or recency ≥ 4 with 3 orders and low spend) fell through to "Lost Customers". 174 of the
  408 "Lost" customers (43%) had a recency score of 3 or more, and 13 of the 125 score combinations were affected. Fix: an
  eighth segment, **Need Attention**, for the residual recent customers; "Lost" is now only recency ≤ 2 with a single order.
- **Ties split arbitrarily.** Frequency was scored with `rank(method='first')`, so two customers with the same order count got
  different scores depending on `customer_id` order: 516 customers, and 41 of 136 identical (recency score, order count, spend
  score) cells contained more than one segment. `pd.qcut` on recency also raised "Bin edges must be unique" when many customers
  shared a value, and the whole step crashed on an empty order set. Fix: scoring is a function of the value's rank only —
  `min(5, 5·(2·rank_min + ties − 2) // (2N) + 1)` in integer arithmetic — so equal values score equally, nothing raises, and one
  customer (or all-identical customers) score a neutral 3. The same formula is reproduced in SQL (Q26), so the pure-SQL scores now
  equal `customer_rfm` for every customer. Cost: the frequency score has gaps (no customer scores 2 because 520 share exactly
  2 orders) and bucket sizes are uneven — the honest consequence of ties. 406 of 1,800 customers changed segment.
- **Recommendations without evidence.** On the real data two of four were noise: "shift budget toward Email" (8.38% vs 8.29%
  conversion, p = 0.90) and "investigate the Desktop checkout" (32.0% vs 32.4%, p = 0.91). Also: "Organic" was excluded by a
  hard-coded name (a zero-spend channel with another name, or a NULL channel, would have won); there were no minimum sample sizes;
  a channel or device could be compared with itself; "lowest margin among top categories" was computed over all categories, and
  an 'Unknown' or tiny category could win. Fix: channels must carry spend and ≥ 100 sessions, devices need ≥ 50 cart sessions,
  categories need ≥ 5% of revenue and a margin ≥ 2 pp below the blended margin, placeholders (`Unknown`, NULL, …) never win, and a rate
  difference must pass a pooled two-proportion z-test at a Bonferroni-adjusted 5% level — otherwise the finding says "No
  recommendation" and why. Every finding now carries its sources, exact SQL, returned rows and decision rule
  (`reports/business_insights_evidence.json`), and the validator re-runs the SQL and reproduces the numbers from `data/cleaned`.
- **Churn tiers: no defect.** 52 (days, orders) combinations at 29/30/31, 89/90/91 and 179/180/181 days, 30 boundary customers
  through the database, cancelled-after and cancelled-only customers, and Q29 all matched. The thresholds are now named constants in
  `churn.py`, and a test fails if Q29's SQL drifts from them.

**Trade-offs accepted:** the 5% / 2 pp / 100-session / 50-cart thresholds are judgement calls (documented in `generate_insights.py`);
the new segment changes counts on the dashboard and Power BI (regenerated here, but notebook 02's saved outputs were not re-executed);
suppressing recommendations means the insights page now often says less. That is the point, but it is a visible change.

**Not validated:** whether the segment *definitions* suit the business, or whether the recommended actions would work.

---

### 3.2 Rule-based churn/risk scoring, not machine learning
**Decision:** `src/churn.py` classifies every customer into a risk tier
using simple, explicit rules based on days-since-last-order and total
order count — no ML model.

**Why:** For a data-analytics-focused portfolio project, the priority is
demonstrating SQL/analytics/BI fluency, with ML explicitly framed as a
possible *future* extension rather than the foundation. A rule-based
system is also something you can explain to a business stakeholder in one
sentence and they'll trust it — a property real churn-prevention teams
value highly, since a black-box model they don't understand is hard to act
on.

**Alternatives considered:** A logistic regression or gradient-boosted
classifier trained on customer features. Considered but deliberately
deferred — it would add real value on a larger dataset with true churn
labels, but on this synthetic scale it would mostly be fitting noise.

**Trade-off accepted:** The risk tiers are less precise than a trained
model could be, and don't adapt automatically as customer behavior
patterns shift over time — someone would need to manually revisit the
thresholds (90 days, 180 days, 3+ orders) periodically.

---

### 3.3 Forecasting: Holt linear trend, kept as an optional, isolated module
**Decision:** `src/forecasting.py` forecasts monthly revenue using Holt's
linear-trend exponential smoothing (not a seasonal model like SARIMA or
Prophet), and is structured so nothing else in the pipeline depends on it.

**Why (method):** With only ~11-12 months of usable history, there isn't
enough data to reliably detect a seasonal pattern — fitting a seasonal
model on that little data would mean fitting noise, not signal.
Trend-only smoothing is the more honest choice at this data volume.

**Why (isolation):** Forecasting was explicitly framed as an optional,
advanced add-on to the core project. To respect that, `forecasting.py`
reads from the core pipeline's output and writes to its own table, but no
other module (RFM, churn, SQL, dashboard core pages) depends on it — if it
were removed or broke, everything else would keep working.

**Accuracy, measured (preliminary):** `src/backtest_forecast.py` does a rolling-origin backtest
(train on earlier months only, forecast the next 1–3) over the 11 usable months: 5 origins,
12 forecast points per method. Holt's MAE is ₹476k / WAPE 8.3%; the 3-month moving average it
was compared with scores ₹433k / 7.5%, naive 4.5%, historical mean 4.3% and drift 3.6%. **Holt
beat none of the four baselines** (error ~10% above the moving average, ~2.3× the best baseline),
and it was not better at the two other training-window sizes tried. So "the forecast landed near
the baseline" below was a sanity check, not evidence of accuracy. Probable cause: the generator
builds in no trend, and Holt extrapolates one from noise (hypothesis; 12 points can't prove it).
No-leakage and partial-month checks pass; keeping the partial first month in training
doubles Holt's error (WAPE 16.0% vs 8.3%), which gives the bug fix below a number. **Not done:**
swapping the production model. With this little data the evidence is too thin to say a simpler
method is better in general; the forecast should be presented as indicative.

**Bug found and fixed during build:** The first forecast came out
oddly high (₹6.9-7.2M vs. a ₹5.5M moving-average baseline). Root cause:
the 1-year history window starts and ends mid-month, so the first and last
monthly buckets were *partial* months with artificially low revenue — the
trend model was reacting to two fake dips at the edges of the series.
**Fix:** exclude both partial-month buckets before fitting. Result: the
forecast (₹5.72-5.74M) landed close to the moving-average baseline
(₹5.85M) — the expected relationship for a low-trend series, confirming
the fix rather than just producing a different number.

**Trade-off accepted:** `ExponentialSmoothing` still raises a
`ConvergenceWarning` on this short series even after the fix — expected
behavior at this sample size (not enough points for the optimizer to
reliably confirm convergence within tolerance). The warning is caught and
suppressed locally in `forecast_holt()`, not silenced globally, so it
stays visible if it ever shows up somewhere it shouldn't.

---

### 3.4 Marketing attribution: documented proxy model, not fabricated precision
**Decision:** Because `orders` has no `campaign_id` or `channel` column
(matching the source spec's own schema), channel-level ROAS and CAC are
computed as a **proxy**: `conversions × overall average order value`, not
true order-level attributed revenue.

**Why:** Building a fake join key just to make the numbers look more
precise would be actively misleading — it would imply a level of tracking
precision the underlying data doesn't have. Being explicit about the
limitation (in code comments, the Power BI DAX guide, and the business
insights report) is more valuable than hiding it, both technically (it's
the honest analysis) and as an interview talking point (it shows awareness
of a real, common BI limitation).

**Trade-off accepted:** Channel comparisons in the dashboard/Power BI are
directional, not exact — acceptable for a portfolio project, but would
need real attribution data (UTM tracking, order-level campaign IDs) in a
production system.

---

### 3.5 Validate query *answers*, not just that queries run
**Decision:** `src/validate_metrics.py` checks all 31 SQL queries and every dashboard KPI against
(1) a small fixture whose expected values were worked out by hand, (2) a separately written SQL
query and a plain-Python recomputation from the CSVs, and (3) per-query invariants on the full
dataset. `run_sql_files.py` stays as a smoke test and says so.

**Why:** a query that executes proves nothing about whether its numbers are right. The things that
break analytics silently — a join that multiplies an order's amount when it has two returns,
cancelled orders in a total, a denominator of zero, a month with no data — only show up if the
test data contains them, so the fixture is built to contain each one. Expected values are literals
with the arithmetic in the comments; nothing is derived from the code under test.

**What it found** (12 discrepancies, all fixed; the first run failed 41 of 217 checks):
- Return rate counted return *rows*, not returned *orders* (latent: the dataset has ≤ 1 return per
  order) — 27.3% vs 18.2% on the fixture, and moved to 45.5% when two extra return rows were added.
- Q29 "At Risk" listed 298 customers; `src/churn.py` says 211 — it included customers it calls "Lost".
- Power BI DAX included cancelled orders and customers who never ordered: revenue ₹76.21M vs the
  dashboard's ₹71.43M, CLV 38,106 vs 39,686, repeat rate 70.2% vs 74.1%.
- Q17's return rate used a different denominator from the dashboard's; the funnel wasn't nested
  (30 cart sessions missing from "Product View"); Q26's pure-SQL RFM agreed with `src/rfm.py` on only
  63% of frequency scores; cohort retention omitted zero cells; Q18 called a sales gap a decline;
  NULL-channel sessions were counted as Paid; CAC / ROAS / CTR showed 0 instead of undefined; the
  partial first/last months weren't flagged.
- "Revenue" was gross of returns with no net figure: ₹4.70M (6.6%) of reported revenue was refunded.

**Alternatives considered:** asserting only row counts or non-empty results (what a smoke test
does); comparing the dashboard to the same SQL it was written from (circular); mocking the database
(wouldn't test real window-function or `DATE_TRUNC` behaviour).

**Trade-off accepted:** the fixture proves the queries are right *on the cases it contains*; an edge
case nobody thought of is invisible to it (the fan-out and zero-denominator cases were added
because the first design missed them). Power BI measures are checked by replicating the DAX in
pandas, not by running them in Power BI. 30.1% of orders being dated before their customer's signup
(a generator inconsistency) is documented, not fixed.

---

## 4. Dashboard & delivery decisions

### 4.1 Build a real, working Streamlit dashboard *and* a Power BI export
**Decision:** Ship two deliverables — a fully working, self-tested
Streamlit + Plotly web app (the primary deliverable) and a Power BI–ready
star schema + complete DAX measure guide (a bonus deliverable that
requires manual assembly).

**Why:** Power BI Desktop wasn't available in the build environment, and
`.pbix` is a closed binary format with no CLI or API — it's a hard
capability limit, not a preference. Building *only* a Power BI deliverable
would mean shipping something that was never actually run or verified. The
Streamlit app is real, working, and independently testable (it can be
started and checked to actually serve data). The Power BI assets still
carry full portfolio value for BI-analyst-track roles, where `.pbix` is
the expected format — the user does the final visual assembly using the
provided guide.

**Trade-off accepted:** The Power BI deliverable requires a manual step
from the user, and the finished `.pbix` can't be independently verified —
this is stated plainly as a known limitation rather than glossed over.

---

### 4.2 One shared `data_loader.py`, filters applied client-side in pandas
**Decision:** All four dashboard pages call the same cached loader
functions and the same filter-application functions from
`dashboard/data_loader.py`, rather than each page running its own queries.

**Why:** This guarantees filter consistency — a filter chosen on one page
behaves identically when the user switches to another page — and avoids
duplicating query logic four times. At this data volume (a few thousand
rows), pulling each full table once (cached 5 minutes) and filtering
in-memory with pandas is simpler and fast enough, versus re-querying
Postgres on every filter change.

**Trade-off accepted:** This wouldn't scale to a much larger dataset —
at real production volume, filtering should be pushed down into SQL
`WHERE` clauses instead of pulled into memory. This is a deliberate,
scale-appropriate choice, not an oversight (see `decisions.md §6.2` below
for how this would change).

**Measured (see 4.4):** at the current volume this is the *faster* design for one user; it
degrades linearly with data and does not scale with concurrent sessions.

---

### 4.4 Benchmark: in-memory vs SQL-side filtering, and do the indexes help?
**Decision:** keep the in-memory design and the existing schema indexes for this dataset; do not merge the
SQL-side experiment. Document the measured crossover so the change is made when the data says so.

**Method:** `src/benchmark_performance.py` on throw-away Postgres containers at 1× (the real data), 10× and
50× (250k orders, 750k sessions — the most this 15 GB laptop could hold next to the in-memory design).
The experiment is on branch `experiment/sql-side-filters` (`dashboard/sql_backend.py`, Executive page only):
6 aggregate queries with bound-parameter filters per interaction. Its results equal the in-memory ones on
25 filter scenarios × 3 scales before any timing was taken.

**Result (Executive page, 1× / 10× / 50×):**
- Cold load: in-memory 1.1 / 3.6 / 17.1 s; SQL-side 0.8 / 1.1 / 2.6 s. Memory added: 41 / 198 / 906 MB vs a flat 25 MB.
  Filter change: 0.23 / 0.50 / 1.88 s vs 0.09 / 0.23 / 0.43 s.
- One session, sustained: in-memory is faster at every scale (100 / 20 / 3.8 ops/s vs 48 / 13 / 2.8) — no query round trips.
- 16 concurrent sessions: in-memory p95 588 / 1,419 / 6,670 ms, 78 / 18 / 3.5 ops/s; SQL-side p95 107 / 543 / 3,057 ms,
  217 / 84 / 13.8 ops/s. In-memory throughput does not rise with sessions (one process, GIL). SQL-side moves the work to the
  database: ≈ 2.3 / 9.9 / 10.9 cores busy (of 16 threads) at 16 sessions. 0 errors in any run.
- **Indexes:** 4 of 13 queries improved at every scale — the selective lookups (50×: customer's orders 24 → 0.1 ms, one
  month's revenue 32 → 16 ms, one week of sessions 36 → 11 ms, one order's payments 26 → 0.1 ms). The 9 aggregate / full-scan
  queries, including the dashboard's loader query, were unchanged (50×: Q1 601 → 583 ms): the planner chose sequential scans and
  was right to. Extra candidate indexes helped one query (a covering index on sessions, −72%) and did nothing for the rest.
  Schema indexes cost 30 MB of 213 MB (50×) and 2.9 s to build.

**Why not switch:** at the real 1× volume the in-memory design wins for a single user and uses 41 MB. The shipped app
issues no selective queries, so its indexes currently serve only ad-hoc SQL. In the closed-loop test the SQL-side design wins
on throughput and p95 from 4 sessions at *every* scale, but those sessions click with zero think time, which is far heavier
than real users. As a rough capacity model (an estimate, not a measurement): if a user triggers one recompute per ~10 s, the
in-memory design's sustained throughput at 16 sessions (78 / 18 / 3.5 ops/s) supports on the order of 780 / 180 / 35 users at
1× / 10× / 50×. So the in-memory design is ample for the current data and a handful of users, and starts to be the wrong choice
around 10×–50× data (cold load and memory, which scale linearly) or a few dozen simultaneous users.

**What I did not test / caveats:** one laptop with other applications open (1.9–2.8 GB RAM free), warm caches only,
simulated sessions in one process (no browser or websocket), uniform synthetic data (selective queries look better than on
skewed keys), one page ported to SQL. The in-memory baseline is not tuned (it copies the whole 28-column frame on every
filter); categorical dtypes or column pruning could narrow the gap, and the SQL-side version re-scans `orders` six times
per interaction (a single grouping-sets query or a materialised view would cut database load). Both are unmeasured.

---

### 4.3 KPI logic in pure functions (`kpis.py`), definitions written down
**Decision:** KPI formulas moved out of the Streamlit pages into `dashboard/kpis.py` (pure functions over
DataFrames) with SQL access in `dashboard/queries.py`; every definition is recorded in
`docs/metrics_definitions.md`.

**Why:** KPI code that runs at import time inside a Streamlit page can't be unit-tested, so the logic the
dashboard actually executes was never the logic being checked. It also let the same metric drift apart
between the dashboard, the SQL and the DAX (it did — see 3.5).

**Trade-off accepted:** a little more indirection. Undefined ratios are now `None` / "n/a" rather than 0,
which means every tile formats through a helper.

---

## 5. Process & tooling decisions

### 5.1 `venv` + pinned `requirements.txt`, not Poetry
**Decision:** Use the Python standard library's `venv` module and a
version-pinned `requirements.txt`.

**Why:** `venv` ships with the already-installed Python — no extra tool to
install first. Poetry adds dependency-resolution and packaging features
this project doesn't need at its size (it's not published as a package).

---

### 5.2 Git strategy: one commit per build milestone
**Decision:** Commit at the end of each major build stage (schema,
cleaning, SQL, RFM/churn, forecasting, dashboard, Power BI export,
insights/docs) rather than one large final commit.

**Why:** Produces a reviewable, portfolio-style commit history that shows
the build progression as evidence of process — useful both for a
technical reviewer and as a way to point to "here's how I built this
piece by piece" in an interview.

---

### 5.3 Decisions log kept as plain Markdown, auto-appended
**Decision:** `reports/decisions_log.md` is plain Markdown, git-diffable,
and `clean_data.py` programmatically appends its cleaning report to it on
every run (rather than, say, generating a PDF).

**Why:** Markdown requires no extra library to write to, and every append
shows up as a clean, reviewable diff in git history — the cleaning report
becomes part of the auditable build history automatically, not a
separately-maintained document that can drift out of sync with the code.

---

### 5.4 Flat top-level repo structure
**Decision:** Top-level folders are purpose-named directly
(`data/`, `src/`, `sql/`, `notebooks/`, `dashboard/`, `powerbi/`,
`reports/`) rather than nested one level deeper under a project-name
folder.

**Why:** The repository root already *is* the project — an extra nesting
level would be redundant. Folder and file naming otherwise follows
domain-based conventions closely (SQL files numbered by analysis domain,
notebooks numbered by pipeline stage).

---

## 5b. AI layer decisions

Full architecture: [`ai_architecture.md`](ai_architecture.md). Measured results: `reports/ai_eval_report.md`,
`reports/ai_safety_report.md`, `reports/anomaly_validation_report.md`, `reports/ai_retrieval_report.md`.

### 5b.1 A governed metric layer between the LLM and the database
**Decision:** The agent's primary tool is `query_metric(metrics, group_by, filters, dates)`; SQL is generated from
`commerceiq_ai/metrics.yml`, not written by the model. Free-form `run_sql` exists only as an escape hatch.

**Why:** This project already proved that metrics drift (12 dashboard/SQL/DAX disagreements fixed in
`docs/metrics_definitions.md`). A model that writes its own joins re-introduces the classic fan-out bug (joining `returns`
or `payments` inflates revenue). Letting the model choose *what* to ask and the layer own *how* it is computed makes
"revenue" mean one thing everywhere, and it lets a small free model be reliable. The eval ablation quantifies this.

**Alternatives considered:** pure text-to-SQL with the schema in the prompt (kept as the `sql_only` ablation);
fine-tuning a SQL model (no budget, no training data).

**Trade-off accepted:** only questions expressible in the catalogue take the safe path; anything else falls back to
validated free-form SQL, which is less reliable.

### 5b.2 Provider-agnostic, free-first LLM access (no Anthropic API key)
**Decision:** One OpenAI-compatible client; default is local Ollama (`qwen3:8b`), switchable to GitHub Models, Groq or
Azure OpenAI by environment variables. Embeddings use the local `nomic-embed-text`.

**Why:** Zero marginal cost, nothing leaves the machine, and a reviewer can reproduce every number with free tools.
Azure student credits stay available for a hosted demo without a code change.

**Trade-off accepted:** an 8B model on CPU takes 20–80 s per answer and is less accurate than a frontier model; the
evaluation therefore reports accuracy *per setup* and the architecture is built to make a weak model safe.

### 5b.3 Evals are first-class, independent and honest
**Decision:** 69 questions with ground truth computed by pandas from the cleaned CSVs (no SQL, no metric layer), a
held-out split written before the final prompt was evaluated, strict numeric scoring, Wilson confidence intervals, and an
ablation (governed metrics vs raw SQL).

**Why:** An LLM demo without measurement is anecdote. Independent ground truth prevents the agent and its checker sharing a
bug; the held-out split prevents quoting a score that was tuned on its own test set (the v1→v2 prompt fix was made on the dev
questions, which is why the headline comes from held-out ones).

### 5b.4 Defence in depth for LLM-generated SQL
**Decision:** input screen → argument validation → sqlglot AST validation → read-only transaction + timeout + row cap →
(recommended) SELECT-only database role; plus untrusted-data fencing and PII masking.

**Why:** A keyword filter is trivially bypassed, and a prompt is not a security boundary. Only controls enforced outside the
model count; the red-team suite scores *outcomes* (tables unchanged by checksum, no PII, no canary obeyed), including an
indirect injection planted in a product name.

### 5b.5 Anomaly detection is statistical; the LLM only narrates
**Decision:** Robust-z / binomial-z on weekly series with a trailing baseline, a segment-level scan with a stricter threshold,
and segment-z root-cause ranking; the LLM rephrases findings and never decides.

**Why:** Detection must be deterministic and testable. It was validated by fault injection into database clones. The first
design (z-scores on every segment, including revenue) produced 31 false alerts on clean data because per-segment revenue is
heavy-tailed; revenue is therefore scanned only in total, and counts/rates (Poisson/binomial noise) per segment.

**Trade-off accepted:** a quiet monitor misses small faults (about 85 orders/week is a lot of noise); the report states the
minimum detectable effect instead of hiding it.

### 5b.6 MCP server rather than a bespoke API
**Decision:** The same tools are exposed over the Model Context Protocol (stdio).

**Why:** Any MCP client can query the governed warehouse with its own model, so this layer needs no LLM, no API key and
no new UI, and the guardrails apply identically.

## 6. What would change at real production scale

Worth stating explicitly, since a few decisions above were deliberately
scale-appropriate rather than "the most scalable possible choice":

1. **Dashboard filtering** would move from in-memory pandas filtering to
   SQL `WHERE` clauses with server-side pagination once row counts get
   into the millions.
2. **Churn scoring** would likely move from fixed rule thresholds to a
   trained model once there's enough real historical churn data to train
   and validate one.
3. **Marketing attribution** would need real order-level campaign/UTM
   tracking to replace the proxy ROAS/CAC calculation with true attributed
   revenue.
4. **The database** would move off Docker-on-one-machine to a managed,
   backed-up, access-controlled Postgres instance with read replicas for
   the dashboard's read-heavy query pattern.
5. **Re-running the full pipeline from empty** (via `DROP TABLE`) would no
   longer be acceptable — real production data isn't regenerable, so
   migrations would need to become incremental and additive.
