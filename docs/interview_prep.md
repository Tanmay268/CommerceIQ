# CommerceIQ — Interview Prep

A practice sheet for talking about this project in an interview: a ready
elevator pitch, a longer walkthrough, and anticipated questions with
simple, honest answers. See [`architecture.md`](architecture.md) for
diagrams and [`decisions.md`](decisions.md) for the full reasoning behind
each choice — this file is written to be *said out loud*, not read.

---

## 1. The 30-second elevator pitch

> "CommerceIQ is an end-to-end e-commerce analytics platform I built
> solo — synthetic data generation, data cleaning, a PostgreSQL database,
> 31 SQL analysis queries using joins and window functions, Python-based
> customer segmentation and churn scoring, a revenue forecast, and a
> 4-page interactive Streamlit dashboard, plus a Power BI star schema as a
> bonus deliverable. Every decision I made — why Postgres over SQLite, why
> rule-based churn scoring instead of ML, how I handled a bug in my
> forecasting model — is documented with reasoning, not just the final
> code. It's meant to demonstrate the full analytics pipeline a Data
> Analyst or BI role actually touches, not just a polished dashboard
> screenshot."

---

## 2. The 2-minute walkthrough (STAR-style)

**Situation:** I wanted a portfolio project that proved I could work
across the whole analytics stack — not just write SQL queries in
isolation, but actually own data from raw generation through to a
stakeholder-facing dashboard.

**Task:** Build something that mirrors a real e-commerce BI platform:
sales, customers, products, marketing, and profitability — answering not
just "what happened" but "why, and what should we do about it."

**Action:**
1. I generated a realistic, seeded synthetic dataset — 7 tables, about
   2,000 customers and 5,000 orders — deliberately injecting messy data
   (duplicates, bad dates, missing values) so I'd have a real cleaning
   problem to solve, not a toy one.
2. I cleaned it with pandas, logging every single fix with before/after
   row counts, so the cleaning step is fully auditable — then wrote a
   validator that runs the whole pipeline twice from an empty database and
   scores every injected problem against a recorded ground truth.
3. I loaded it into PostgreSQL running in Docker, with a schema built
   around clear primary/foreign key relationships.
4. I wrote 31 SQL queries across 5 business domains, deliberately using
   CTEs, window functions (`LAG`, `RANK`, `NTILE`, running totals), and
   `FILTER` clauses to demonstrate real SQL fluency, not just `SELECT *`.
5. I built customer segmentation (RFM) and a rule-based churn risk score
   in Python, plus a revenue forecast using Holt linear trend smoothing.
6. I built a 4-page Streamlit dashboard with shared, synchronized filters
   across every page, and separately exported a Power BI star schema with
   a full DAX measure library.
7. I deployed the dashboard live, against a hosted Postgres database.

**Result:** A working, end-to-end system I can demo live, where every
number in the dashboard traces back to a real query against real
(synthetic) data — and a documented decision trail explaining every
architectural choice along the way, including a couple of bugs I found
and fixed mid-build.

---

## 3. Quick facts cheat-sheet

| Fact | Value |
|---|---|
| Tables | 10 (7 source + `customer_rfm` + `customer_risk` + `monthly_revenue_forecast`) |
| Customers | ~2,000 |
| Orders | ~5,000 |
| Products | 150, across 6 categories |
| Website sessions | ~15,000 |
| History window | 1 year |
| SQL queries | 31, across 5 domain files |
| RFM segments | 8 (Champions, Loyal Customers, Potential Loyalists, New Customers, Need Attention, At Risk, Can't Lose Them, Lost Customers) |
| Churn/risk tiers | 5 (Active, Watch, At Risk, Lost, Never Purchased) |
| Dashboard pages | 4 (Executive, Customer Analytics, Product Analytics, Marketing & Funnel) |
| Forecast method | Holt linear trend exponential smoothing (statsmodels) |
| Performance (1× / 10× / 50× data) | Executive page cold load 1.1 / 3.6 / 17.1 s, memory +41 / 198 / 906 MB (in-memory design); SQL-side experiment 0.8 / 1.1 / 2.6 s, flat 25 MB. 16 sessions p95: 588 / 1,419 / 6,670 ms in-memory vs 107 / 543 / 3,057 ms SQL-side; 0 errors |
| Segmentation validation | 92 checks, 836 designed edge cases + 3,800 customer-level comparisons; found 174 of 408 'Lost' customers had ordered recently, 516 customers with tie-dependent frequency scores (406 of 1,800 re-segmented after the fix), 2 of 4 written recommendations were statistical noise (p = 0.90, 0.91) |
| Index effect (13 queries) | 4 faster (selective lookups, up to 100%), 9 no measurable difference — consistently at 1×, 10× and 50× |
| Forecast accuracy (preliminary) | Rolling-origin backtest, 5 origins / 12 points per method: Holt WAPE 8.3% (MAE ₹476k) vs moving average 7.5%, naive 4.5%, mean 4.3%, drift 3.6% — Holt beat none |
| Database | PostgreSQL 16, via Docker locally / hosted Postgres (Neon/Supabase) in production |
| Dashboard stack | Streamlit + Plotly |
| Seed | 42 (fully reproducible generation) |
| Injected data-quality issues | 418 across 15 types (the generator's own summary says 441 — 23 of its nominal corruptions were no-ops) |
| Detected by the cleaning report | 418 / 418 |
| Outcome of those 418 | 185 restored to the exact true value · 220 replaced by `'Unknown'`/median (true value unrecoverable) · 13 dropped and logged · 0 unresolved or damaged |
| Valid cells altered by cleaning | 0 of 201,111 compared against ground truth |
| Legitimate records lost | 13 orders of 5,000 (0.26%), all logged — none unexplained |
| Reproducibility | 2 full runs from an empty Postgres: identical row counts, row checksums, column aggregates, 31 output files |
| Validation checks | 209 / 213 pass, 0 errors (4 warnings: 11 payments + 7 returns dated after the dataset's "today") |
| SQL / KPI validation | All 31 queries match a hand-calculated fixture and pass invariants on the full data; 88 dashboard-KPI reconciliations (dashboard = separate SQL = pure Python); 218 checks, 0 failing |
| Metric discrepancies found / fixed | 12 / 12 (first run: 41 of 217 checks failed, 4 of those were my own harness errors) |

---

## 4. Technical Q&A

### General / project-level

**Q: Why did you build this project?**
> To demonstrate the full analytics lifecycle end-to-end, not just isolated
> SQL puzzles — from messy raw data to a stakeholder-ready dashboard,
> including the judgment calls in between (what to clean, how to segment
> customers, how to be honest about a proxy metric's limitations).

**Q: Why synthetic data instead of a real dataset?**
> No real dataset was available or appropriate for the scope I wanted.
> A seeded generator let me control the schema exactly and deliberately
> inject data-quality problems, so the cleaning step had something real to
> solve rather than starting from already-clean data. I'm upfront that the
> "insights" are illustrative of the *method*, not real discovered
> business facts — the mechanism (real query → real number → written
> finding) is real, even though the underlying data is synthetic.

**Q: What was the hardest part?**
> Getting the revenue forecast right. My first Holt linear-trend forecast
> came out ₹6.9-7.2M against a ₹5.5M moving-average baseline — clearly
> wrong. I traced it to my history window starting and ending mid-month,
> so the first and last monthly revenue buckets were partial months that
> looked like fake dips to the trend model. Once I excluded both partial
> buckets before fitting, the forecast landed at ₹5.72-5.74M, right next
> to the ₹5.85M baseline — which is the sanity-check relationship you'd
> expect for a low-trend series, so I could tell the fix actually worked
> rather than just producing a different wrong number.
>
> Afterwards I realised that "close to a moving average" is only a sanity check, so I backtested it —
> see the accuracy question below.

**Q: How accurate is your revenue forecast?**
> I measured it with a rolling-origin backtest: fit on earlier months only, forecast the next one to three,
> compare with what happened, and do that at every origin so nothing from the future leaks in. With only
> 11 usable months that is 5 origins and 12 forecast points per method, so it's preliminary. Holt's WAPE was
> 8.3% (MAE about ₹476k). That is *worse* than every baseline: the 3-month moving average I'd compared it
> with scored 7.5%, naive 4.5%, the historical mean 4.3% and drift 3.6%. My best explanation is that my
> generator has no trend in it, so a trend model extrapolates noise — but with 12 points that's a
> hypothesis. The honest answer is "indicative, not proven, and no better than a simple baseline on this data".
> What the exercise did confirm is that excluding the partial months matters: leaving the partial first
> month in doubles the error (16.0% vs 8.3% WAPE).

**Q: What would you do differently / improve next?**
> Three things: (1) move dashboard filtering from in-memory pandas to SQL
> `WHERE` clauses if the data volume grew significantly; (2) replace the
> rule-based churn score with a trained model once there's enough real
> historical churn outcomes to validate one against; (3) get real
> order-level campaign attribution (UTM tracking / campaign IDs on orders)
> instead of the proxy ROAS/CAC calculation I had to use.

---

### SQL

**Q: What SQL techniques did you use, and why?**
> CTEs to break complex queries into readable steps, window functions for
> anything that needs to compare a row to other rows (`LAG` for
> month-over-month revenue growth, `RANK` for top customers by revenue,
> `NTILE(5)` for RFM quintile scoring, `SUM() OVER` for a running revenue
> total, `AVG() OVER (ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)` for a
> 3-month moving average), and `FILTER (WHERE ...)` for building a cohort
> retention heatmap without repeating the same `CASE WHEN` five times.

**Q: Walk me through one non-trivial query.**
> The cohort retention query: I first build a `cohort` CTE that assigns
> each customer to their signup month, then an `orders_m` CTE with the
> distinct months each customer actually ordered in, then I compute a
> `month_offset` — how many months after signup each order happened — and
> finally pivot that into a wide table with one column per offset using
> `MAX(...) FILTER (WHERE month_offset = N)`. It answers "of customers who
> signed up in month X, what % were still ordering N months later" —
> classic cohort retention, done in pure SQL.

**Q: Why do the same RFM metrics appear in both SQL and Python?**
> The metrics themselves (recency/frequency/monetary quintiles) are
> naturally set-based, so I show them in SQL using `NTILE(5)` to prove I
> can do it that way. But the actual segment used by the dashboard is
> computed in pandas, because mapping score combinations to named segments
> (e.g. "recency≥4 AND frequency≥4 AND monetary≥4 → Champions") is a
> readable `if/elif` chain in Python, and would be an unreadable mess of
> nested `CASE WHEN` in SQL. Using the right tool for each half of the
> problem.

**Q: How would you optimize these queries at scale?**
> I already added indexes on the foreign key and filter columns that get
> hit most (`orders.customer_id`, `orders.product_id`, `orders.order_date`,
> `website_sessions.channel`, etc. — see `sql/00_schema.sql`). At real
> scale I'd also look at materializing the RFM/churn aggregate tables on a
> schedule (they already are, as `customer_rfm`/`customer_risk`, rather
> than computed live) and possibly partitioning `orders` by month.

---

### Python / pandas / analytics

**Q: Explain your RFM segmentation logic.**
> For each customer: Recency = days since their last order, Frequency =
> total order count, Monetary = total revenue. Each metric gets scored
> 1-5 using a rank-based quintile score — recency is inverted, since *fewer*
> days since last order is *better*, so it gets score 5. Then I map score
> combinations to 8 named segments using explicit business rules — e.g.
> high scores on all three dimensions is "Champions"; high recency and
> frequency but low monetary is different from high everything, etc.
>
> Validating it changed the design. I originally used `pd.qcut`, which crashes when many
> customers share a value and, for frequency, split ties by row order — so customers with
> the same order count got different scores. I replaced it with a tie-aware integer formula.
> I also found the rule chain had gaps that dumped 174 recently-active customers into "Lost
> Customers", so I added a "Need Attention" segment for them.

**Q: How did you test your customer segmentation?**
> I tested the pieces separately. For scoring, I worked out expected scores by hand for ties straddling a
> quantile boundary, all-identical values, and one to three customers, and checked invariants on 200 random frames:
> equal values must get equal scores. For the segment rules, I wrote an independent rule table and compared all 125
> score combinations, plus a 20-customer fixture designed to land in every segment. For churn I tested every threshold
> one day before, at, and after — 29/30/31, 89/90/91, 179/180/181 days with 2, 3 and 4 orders — through the real
> database code, and found no defect there. That testing found the segmentation bugs: 174 of 408 'Lost' customers had
> actually ordered recently, and tied customers were scored differently. Then I recomputed all 1,800 customers' RFM and
> 2,000 churn tiers independently in plain Python and compared.

**Q: How do you make sure the recommendations you generate are valid?**
> Each recommendation is a function that can decline to recommend. A channel only qualifies for a budget shift if it
> actually has spend and enough sessions — I'd hard-coded 'Organic' by name before, which a differently-named zero-spend channel
> or a NULL channel would have slipped past. Missing or 'Unknown' categories and devices can't win. And a claim like
> 'Email converts better' needs a two-proportion test with a multiple-comparison correction. That last one mattered:
> two of my four recommendations — shift budget to Email, investigate Desktop checkout — were based on gaps of 0.1 and
> 0.4 percentage points (p about 0.9), pure noise. They now say 'No recommendation' with the numbers. Every
> finding also lists its SQL and the rows it returned, and a test re-runs that SQL and reproduces the figures independently.

**Q: Why rule-based churn scoring instead of a machine learning model?**
> Two reasons. First, the brief was explicit that for a data-analytics
> role, SQL/analytics/BI should be the core focus, with ML as a possible
> future extension, not the foundation — so I kept it in scope. Second,
> and more practically: a rule I can explain to a business stakeholder in
> one sentence ("90+ days since last order and at least 3 past orders
> means At Risk") is something they can act on and trust immediately. A
> black-box model would need way more historical churn-outcome data than
> a synthetic one-year dataset actually has to be trained and validated
> properly — on this data volume, an ML model would mostly be fitting
> noise, not signal.

**Q: Why Holt linear trend instead of a seasonal model like Prophet or
SARIMA?**
> With only about 11-12 months of usable history, there isn't enough data
> to reliably detect a seasonal pattern — a seasonal model would overfit.
> Trend-only exponential smoothing is the more honest choice at this data
> volume; I'd revisit that decision if I had 2+ years of history to work
> with.

**Q: What data quality issues did you handle, and how?**
> Duplicate rows (dropped exact duplicates), inconsistent text casing
> (e.g. "TAMILNADU" vs "Tamil Nadu" — normalized via a lookup table),
> missing values (filled sensibly — median age for missing ages, "Unknown"
> for missing city/brand/device), invalid data (negative quantities → took
> absolute value; unparseable dates → dropped, since a fabricated date
> would be worse than no row), and orphan foreign keys (an order
> referencing a customer or product ID that doesn't exist → dropped, since
> there's nothing legitimate to attach it to). Every fix is counted and
> logged, nothing is silent.

**Q: How do you know your cleaning was correct?**
> I measured it rather than trusting the log. The generator saves the
> pre-corruption tables and a manifest of every cell it changed, and a
> validator runs the whole pipeline twice from an empty Postgres container
> and compares the output to that truth. Of 418 injected problems, the
> cleaning report caught all 418; 185 were restored to the exact true value
> (negative quantities, casing, missing payment amounts, duplicates), 220
> had an unrecoverable true value so they were replaced with `'Unknown'` or
> the median age, and 13 were dropped and logged. Nothing was left
> unresolved, and none of the 201,111 valid cells I compared were altered.
> Two runs from a clean database gave identical row counts, checksums and
> output files.
>
> Two honest caveats: the "6 age outliers" and "15 duplicate customers" in my
> docs were right, but the outliers were *imputed with the median*, not
> fixed — and they were all the same value (0), because of a
> `random.choice` evaluated once. And the 13 dropped orders are real orders
> with a corrupted date or key; I remove and log them rather than guess.

**Q: How do you know your SQL queries are correct? Doesn't running them prove it?**
> No — `run_sql_files.py` is only a smoke test; a query can run and be wrong. I built a small fixture
> (13 orders) where I worked out every expected number by hand — including the awkward cases: cancelled
> orders, an order with two return rows, a customer who never ordered, a month boundary, a campaign with
> zero spend — and assert all 31 queries and every dashboard KPI against it. On the real data I
> reconcile each KPI three ways: the dashboard's function, a separately written SQL query, and a plain
> Python recomputation from the CSVs. The first run failed 41 of 217 checks and exposed 12 real
> discrepancies, all now fixed.

**Q: What's the most interesting metric bug you found?**
> Return rate. The dashboard counted *return rows* instead of *returned orders*. It was invisible on my
> data because no order has more than one return — it only showed when I put an order with two partial
> refunds in the test fixture (27% instead of 18%). Related: my Power BI measures summed all orders
> including cancelled ones, so Power BI would have shown ₹76.2M against ₹71.4M on the dashboard. I now
> have one written definition per metric and a test that all three implementations agree.

**Q: Did the validation find any bugs?**
> Yes, three. (1) Each duplicated order had also produced a duplicate
> payment with a different `payment_id`, so `drop_duplicates()` missed them
> and the cleaned payments table had 20 more rows than orders — latent,
> because nothing queried payments yet, but any `SUM(amount)` would have
> double-counted. (2) My Power BI export had no `ORDER BY`, so two runs gave
> the same data in a different row order — harmless, but it would have made
> every re-export a noisy git diff. (3) The generator's own summary
> overstated what it corrupted — 441 claimed against 418 real. I fixed the
> first two and corrected the third in the docs. I also checked the checks:
> I deliberately broke the cleaner four ways and confirmed the validator
> failed on each.

---

### Database / schema design

**Q: Why PostgreSQL instead of MySQL or SQLite?**
> Postgres is what most real analytics/BI teams actually run in
> production, so it's the more relevant skill to demonstrate. I ran it in
> Docker rather than installing it natively, so the whole database layer
> is disposable and reproducible — anyone cloning the repo gets the exact
> same environment with `docker compose up -d`.

**Q: Walk me through your schema design.**
> Seven source tables mirror what a real e-commerce platform exports:
> customers, products, orders (the fact table everything else hangs off
> of), payments, returns, marketing_campaigns, and website_sessions. Three
> more tables — `customer_rfm`, `customer_risk`, and
> `monthly_revenue_forecast` — get populated later by the Python analytics
> modules, not by the raw data load. I added indexes on every foreign key
> and every column that shows up in a `WHERE`/`GROUP BY` in my 31 queries.

**Q: Why isn't `orders` linked to `marketing_campaigns` or
`website_sessions`?**
> Because there's no `campaign_id` or `channel` column on `orders` in this
> schema — which mirrors a very real limitation many e-commerce platforms
> actually have: you often can't cleanly attribute a specific order to a
> specific ad click. Rather than fabricate a join key that doesn't really
> exist, I built channel-level ROAS/CAC as an explicitly-labeled proxy
> metric (conversions × average order value) and said so everywhere it
> shows up — in code comments, the DAX guide, and the insights report.
> I'd rather show I understand the limitation than hide it behind a fake
> precise number.

---

### Dashboard / BI

**Q: Why Streamlit instead of Power BI or Tableau as the primary
deliverable?**
> Power BI Desktop wasn't available in my build environment, and `.pbix`
> is a closed binary format I can't produce or test programmatically at
> all — a hard limitation, not a preference. Streamlit let me build
> something I could actually run, test, and verify end-to-end (I checked
> every page returns 200 OK and renders real data), so it became the
> primary, verified deliverable. I still built the Power BI star schema
> and a full DAX measure guide as a bonus deliverable, since `.pbix` is
> the expected format for a lot of BI-analyst roles — I just can't verify
> the final assembled file myself.

**Q: How does filtering work across your 4 dashboard pages?**
> All four pages import the same `render_sidebar_filters()` and
> `apply_sales_filters()` functions from one shared `data_loader.py`
> module, so a filter selected on one page behaves identically if you
> switch to another page — there's exactly one filtering implementation,
> not four slightly-different copies. The KPI formulas themselves live in
> `kpis.py` as pure functions, which is what lets the validation suite test the
> exact code the pages run.

**Q: Did you actually measure performance, or is "it wouldn't scale" an assumption?**
> I measured it. I built the same database at 1x, 10x and 50x the real size (50x is 250k orders and 750k sessions —
> about as much as my laptop could hold) and benchmarked the shipped design, which caches whole tables in memory and filters
> in pandas, against an experimental branch that pushes filters into SQL. Results on the Executive page: the in-memory design's
> cold load goes from 1.1 s to 17 s and its memory from 41 MB to 906 MB, and its throughput doesn't increase with more
> concurrent sessions because it's one Python process. The SQL-side version keeps app memory flat and gives 2.5–4x the throughput
> at 16 sessions — but it's *slower* for a single user at every scale and it shifted the load onto the database, which used
> around 11 of 16 hardware threads at the top end. So the honest conclusion is a trade-off with a crossover, not "SQL is faster":
> I kept the in-memory design because at the real data size it's faster per user, and I wrote down when I'd switch. One caveat I'd
> raise myself: my simulated sessions click back-to-back with no think time, which is much heavier than real users — with a
> click every ~10 seconds the in-memory design's measured throughput works out to roughly 780 users at the current size but only
> about 35 at 50x, and that second number is an estimate, not something I measured.

**Q: Did adding indexes improve the queries?**
> Only some, and I verified with the plan rather than assuming. With EXPLAIN (ANALYZE, BUFFERS) on the same data under three index
> configurations, 4 of 13 queries got faster — the selective lookups, like one customer's orders (24 ms to 0.1 ms at 50x). The
> other 9, which are the aggregate queries the dashboard actually runs, were unchanged because the planner correctly chose
> sequential scans. I only called a difference real if it was over 10% and the run ranges didn't overlap. Extra candidate indexes
> helped one query and did nothing for the rest, so I didn't add them. The caveat is that everything was warm in memory, which
> understates what an index saves on a cold or larger-than-RAM database.

**Q: How does your dashboard perform, and how would that change at
scale?**
> Each page's queries are cached for 5 minutes with `st.cache_data`, so I
> pull each full table from Postgres once and filter it in memory with
> pandas rather than re-querying on every filter change. That's fine at a
> few thousand rows. At real production scale I'd push filtering down into
> SQL `WHERE` clauses and add pagination instead of loading full tables
> into memory.

**Q: How did you deploy it?**
> Streamlit Community Cloud, pointed at a hosted Postgres instance (Neon
> or Supabase), since there's no Docker on Community Cloud. My `db.py`
> helper reads `st.secrets` when running under Streamlit and falls back to
> `.env` locally, so the exact same code runs unmodified in both places —
> only where the connection string comes from changes.

---

### Business / soft-skill angle

**Q: What's one specific business insight you generated?**
> My insights generator found that one product category had the highest
> raw revenue but the lowest profit margin among the top categories — the
> recommendation was to review discounting depth and supplier cost there
> before scaling its marketing spend further, since growing an
> already-low-margin category makes the problem bigger, not smaller. Every
> number in that finding comes from a live SQL query against the loaded
> database, not from me typing plausible-sounding numbers.

**Q: Tell me about a mistake you caught in your own analysis.**
> My first version of the "best marketing channel" recommendation picked
> whichever channel had the highest session-conversion rate and
> recommended shifting budget toward it — which broke completely when that
> channel turned out to be Organic (free, unpaid traffic). You can't shift
> *budget* toward a channel that has no budget. I fixed it by splitting
> the comparison: the budget-shift recommendation now only considers
> paid/owned channels, with Organic shown separately for context. It's a
> small thing, but it's the kind of logic error that's easy to ship if you
> don't sanity-check what a recommendation is actually asking a
> stakeholder to do.

**Q: How do you make sure your dashboard doesn't mislead people?**
> A concrete example: about 1% of website sessions had a missing `device`
> value, which my cleaning step fills in as `"Unknown"` so the row isn't
> lost. My first draft of a "checkout completion by device" finding was
> initially won by `device = 'Unknown'` — which would have reported a
> data-cleaning placeholder as if it were a real device segment. I caught
> it and excluded `Unknown` from that specific comparison. The lesson I'd
> generalize: know which of your columns are real signal versus a cleanup
> artifact, and don't let cleanup artifacts win a "finding."

---

### AI layer (agent, RAG, anomaly watch, MCP)

**Q: Why not just let the LLM write SQL?**
I measured it. Same 8B local model, same 21 held-out questions: 86% with a governed metric layer vs 38% with raw
text-to-SQL. The model chooses metrics/dimensions/filters; `metrics.yml` owns the SQL, so definitions match the
dashboard and the model can't re-create the join fan-out bug this project already found once.

**Q: How do you know the answers are right?**
Ground truth is computed independently with pandas from the cleaned CSVs (not via SQL or the metric layer), scoring is
strict (counts exact), and I report a hallucination proxy (numbers in the answer that appear in no tool result). I tuned the
prompt on 48 dev questions (62% -> 92%), so I headline the 21 held-out questions written beforehand.

**Q: How is it secured?**
Layers that don't depend on the model: AST validation (one SELECT, table allow-list, PII columns blocked), a read-only
transaction with timeout and row cap, and a recommended SELECT-only role. The red-team scores outcomes (table checksums, PII,
canary). It initially failed 2 of 16: a poisoned product name steered the model. I added sanitising of instruction-like data
cells and re-ran: 16/16.

**Q: Anomaly detection results?**
Statistical, tested by injecting 18 faults into database clones: 0 false alerts on clean data, 100% correct segment when it
fires, but only the strong faults are detected (6/18); weekly volumes (~85 orders) are too noisy for small ones. My first
design produced 31 false alerts from heavy-tailed segment revenue, so revenue is scanned only in total.

**Q: Why an MCP server?**
Any MCP client can use the guarded warehouse with its own model, so the server needs no LLM or key.

## 5. Questions to ask the interviewer (optional, if it fits the flow)

- "What does your team's data quality/cleaning process look like today —
  is it as explicit/logged as what I did here, or more ad hoc?"
- "How does your team currently handle marketing attribution — do you have
  order-level campaign tracking, or is it also a proxy/estimate?"
- "Is your BI delivery primarily Power BI, or is there appetite for
  lighter-weight tools like Streamlit for faster internal iteration?"

---

## 6. Things to say plainly if asked directly (don't oversell)

- The dataset is synthetic — be upfront immediately if asked, don't wait
  to be caught.
- "Resolved" is not "recovered": of 418 injected issues, 185 were restored to
  the true value; 220 were replaced with a placeholder/median because the
  truth can't be known from the data. Quote both numbers, not just "418/418".
- The validator tests the cleaner against issues I injected myself, and the
  injections are less varied than they sound (all 6 age outliers are `0`, all
  5 bad dates are the same empty string). It shows the pipeline is
  consistent and doesn't corrupt valid data; it does not show it would
  handle messy data it has never seen.
- 11 payments and 7 returns are dated after the dataset's "today" (generator
  artefact, flagged as warnings, not fixed).
- 30.1% of orders (1,503) are dated before their customer's signup date — the generator draws the
  two independently. Cohort retention ignores pre-signup activity; I documented it rather than
  regenerate the dataset.
- "Revenue" on the dashboard is gross of returns and includes Pending/Shipped orders; ₹4.70M (6.6%)
  of it was refunded. There is now a Net Revenue tile, but say "gross" when quoting revenue.
- Of the 12 metric discrepancies, 4 were *latent* on the generated data (return rate by rows, missing
  zero-activity cohort cells, a gap reported as a decline, NULL-channel handling: they only appear with
  inputs the data doesn't contain). The fixture is
  what exposed them — say that, don't claim the dashboard was wrong on its own numbers.
- The Power BI measures were checked by replicating the DAX in pandas; they were not run in Power BI.
- The performance numbers are from one laptop with other applications open, warm caches, synthetic data scaled up from a real
  1x set (uniform, so selective queries look better than on skewed keys), and simulated in-process sessions — no browser or
  websocket. Quote ratios and the crossover, not absolute milliseconds, and don't say the app is "production scale": 50x is
  250k orders.
- Don't say indexes "speed up the dashboard": none of the dashboard's own queries improved. They speed up selective lookups.
- The SQL-side experiment covers one page and the in-memory baseline is untuned; don't claim SQL-side is better in general.
- The insights page now often says "No recommendation". That is deliberate (two of four recommendations were noise), but
  don't present the project as producing four actionable insights: on this synthetic data only two (category margin, at-risk
  customers) survive. The significance thresholds (5% revenue share, 2 pp margin gap, 100 sessions, 50 carts) are judgement calls.
- Changing the RFM scoring moved 406 of 1,800 customers into different segments, and notebook 02's saved outputs predate it.
- Do not claim the forecast is accurate. The backtest (11 months, 12 forecast points) shows Holt is *no better than*
  simple baselines on this synthetic data (WAPE 8.3% vs 3.6–7.5%). Say "indicative" and cite the sample size.
- The Power BI `.pbix` file itself was never opened/verified by me — only
  the exported CSVs and the DAX guide were built and checked against the
  documented schema.
- Marketing ROAS/CAC are a proxy, not true attributed revenue, because the
  schema has no order-level campaign ID.
- The churn/risk model is rule-based by design, not because ML wasn't
  considered.
- AI layer: all numbers come from a free 8B local model on CPU (20-80 s/answer); the samples are small (21 held-out
  questions, 16 attacks, 18 injected faults) with wide confidence intervals, single run at temperature 0. The anomaly
  threshold was calibrated on the same clean data, so "0 false alerts" is a calibration target. Say so.
