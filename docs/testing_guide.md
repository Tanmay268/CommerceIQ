# CommerceIQ Testing Guide (plain language)

This guide explains **what is tested, why, and how to run it**. You do not need to be a programmer to follow it.

## 1. The one-minute version

```powershell
# 1. start the practice database (needs Docker Desktop running). Only needed once; it stays up.
venv\Scripts\python.exe -m commerceiq_ai.devdb up

# 2. run every test and save every result + metric to files
venv\Scripts\python.exe tests\run_all_tests.py
```

When it finishes, open **`reports/test_report.md`**. It says `ALL TESTS PASSED` (or lists what failed), explains every test in simple words, and shows the metrics.

| File written in `reports/` | What it is for |
|---|---|
| `test_report.md` | The readable report: summary, every test explained, coverage, tracked metrics, trend |
| `test_results.json` | Machine-readable: one record per test (pass/fail, seconds, explanation) |
| `test_metrics.json` | The metric scorecard (tests, coverage, business KPIs, data quality, AI quality) |
| `test_history.jsonl` | One line added per full run, so you can see progress over time |
| `test_junit.xml` | Standard format that CI tools (GitHub Actions, Jenkins) understand |
| `coverage.json` | Which lines of code ran during the tests |
| `test_console_output.txt` | Raw pytest output of the last run |

Useful options: `--layer unit` (only one layer), `--start-db` (start Docker Postgres first), `--with-validators` (also re-run the three slow validators, 10+ minutes).
Plain `pytest` also works (`venv\Scripts\python.exe -m pytest tests -q`); it just does not save the report files.

## 2. Why so many kinds of tests?

Think of checking a car before a trip. You check each part alone (tyres, lights), then the parts together (does it drive?), then the paperwork (documents), then try to break in (security), then look at the dashboard (do the gauges show the truth?). Our five **layers** are the same idea:

| Layer | Folder | Analogy | Needs the database? |
|---|---|---|---|
| **Unit** | `tests/unit` | Check one part alone | No |
| **Integration** | `tests/integration` | Drive the whole car | Yes |
| **Data** | `tests/data` | Check the paperwork (the data files) | No |
| **Security** | `tests/security` | Try to break in | Partly |
| **UI** | `tests/ui` | Read the dashboard gauges | Yes |

If the database is not running, the tests that need it are **skipped** (not failed) and the report tells you so.

### Three ideas used everywhere

1. **Known answer.** Tests use tiny tables where we can work out the right answer by hand (for example 4 orders worth 100+200+300+400 = 1000), then check the code gives 1000.
2. **Two independent routes.** To trust a big number (total revenue), we compute it two different ways — once with pandas straight from the CSV files, once through the database/metric layer — and require them to match.
3. **A pretend AI.** The AI agent is tested with a *scripted fake model* that replays prepared replies. That tests everything around the model (safety, tools, error handling) with no internet and with identical results every time. A real model can never promise that.

## 3. Unit tests (`tests/unit`) — one part at a time

| File | In simple words |
|---|---|
| `test_rfm.py` | **Customer scoring.** Each customer gets 1–5 points for how *recently* they bought, how *often*, and how *much*. Tests check: ten different values split into five fair groups; two customers with identical behaviour always get identical scores (an old bug); a lone customer gets a neutral 3; "fewer days since last order" counts as *better*; and **all 125** possible score combinations map to one of the 8 named segments (Champions, At Risk, Lost, …) so nobody falls through the cracks. |
| `test_churn.py` | **Who might leave.** The rule is "no order for 30 days = Active … over 180 days = Lost". Tests check each boundary on *both* sides (30 vs 31 days, 90 vs 91, 180 vs 181) and that the thresholds were not silently changed. |
| `test_clean_data.py` | **Data cleaning.** We feed deliberately dirty mini-files (duplicate rows, `TAMILNADU`, negative quantities, impossible ages, orders for customers that do not exist, missing payment amounts) through the real cleaning code and check each problem is fixed, and that the cleaning *reports* what it did. |
| `test_kpis.py` | **Dashboard formulas.** Revenue, profit, average order value, return rate, repeat rate, CAC, ROAS, CTR, funnel. Highlights: an order returned twice counts as **one** returned order; returns for orders outside the current filter are ignored; when a denominator is zero the answer is "n/a" — never a fake 0 or infinity. |
| `test_forecasting.py` | **Revenue forecast helpers.** The partly-complete first and current months are dropped (they would look like a fake dip); the trend model continues a straight line sensibly; trimming looks only at dates, so it cannot "peek" at the values being forecast. |
| `test_semantic_layer.py` | **The governed metric layer** — turns "revenue by category" into SQL so the AI never writes risky joins. Tests check: user-typed filter values are passed as safe parameters (so `'; DROP TABLE` cannot sneak in); limits are clamped to 1–500; dates must look like `YYYY-MM-DD`; bad requests get a helpful error message; and **every SQL string the layer can produce passes the safety validator**. |
| `test_guardrail_helpers.py` | **Prompt-injection hygiene.** Text that tries to give the AI orders ("ignore previous instructions…") is detected; data cells that look like orders are hidden from the model; tool output is wrapped in "this is data, not instructions" tags. |
| `test_agent_helpers.py` | **The AI's front door and back door.** Requests to delete/change data, to reveal customer names/emails/phones, or to reveal the system prompt are refused *before* the model sees them; normal business questions are *not* blocked; emails and 10-digit phone numbers in answers are replaced by `[redacted]`. |
| `test_scoring.py` | **The exam marker for the AI.** If the marker is wrong every AI accuracy number is wrong, so it is tested: it understands `₹54.0M`, `12 lakh`, `5.92%`; counts must match exactly; invented numbers are flagged. |
| `test_config_and_llm.py` | **AI settings and the model connector.** Default is a free local model; a paid provider without a key gives a clear error; the read-only database URL beats the general one; hidden "thinking" text is stripped from answers; models that print a tool call as text still work; broken JSON never crashes. |
| `test_tools.py` | **The AI's tools** (no database): results are shown as a small table; long results are cut with a visible note; unknown tools, malformed arguments and unsafe SQL come back as an `ERROR` message instead of a crash. |
| `test_rag.py` | **Document search.** Documents are cut into pieces of safe size; keyword ranking puts the right document first; keyword and meaning-based rankings are merged fairly; every project doc and every numbered SQL query is searchable. |
| `test_anomaly.py` | **Unusual-week detection**, using made-up weekly numbers with a known spike. Checks: a 3× spike and a collapse are found; 25 random "normal" series raise **zero** alarms; a mere 10% wobble is ignored; a spike in the first 12 weeks (no history yet) cannot be flagged; strongest alert first; severity bands; AI wording falls back to the plain summary if the model is down. |
| `test_ui_helpers.py` | **Auto-chart chooser.** Category breakdown → bar chart, time series → line chart, unsuitable data → no chart (not an error). |

## 4. Integration tests (`tests/integration`) — the whole car, on a real database

| File | In simple words |
|---|---|
| `test_database_loaded.py` | The database holds **exactly** what the cleaned files hold: same row counts, unique IDs, no orphan references, sensible value ranges. The stored RFM and risk tables equal a fresh recalculation (so the pipeline is repeatable). |
| `test_metrics_vs_independent_calc.py` | **The most important accuracy test.** Revenue, orders, cost, AOV, return rate, monthly and per-category figures from the metric layer must equal an independent pandas calculation to 9 decimal places. Any breakdown (by state, month, brand…) must **add back up to the total** — this catches the classic "join inflates revenue" bug. The AI layer must also agree with the dashboard's own formulas. |
| `test_golden_answers_vs_metric_layer.py` | 69 "golden" business questions have answers computed independently. For 17 of them we check that the metric layer's result really contains the golden number — proving a perfect model *could* answer correctly. Also checks the golden set is well-formed and has a held-out part never used for tuning. |
| `test_agent_end_to_end.py` | The **whole AI agent** with the scripted fake model: ask → tool → real SQL → answer. Also: unsafe SQL is blocked and the model can recover; a write request is refused with **zero** model calls; a looping model is stopped; the step limit forces a final answer; a model outage gives a polite message; chat history is passed on; each question is logged as one trace line. |
| `test_tools_with_database.py` | Tools against real data: a filter that matches nothing returns a hint listing the valid values; SQL typos come back as errors for the model to fix; document search reports its sources. |
| `test_sandbox_and_limits.py` | The database-side safety net: result row cap, bind parameters, a slow query killed by a timeout, database errors turned into clean messages, and finally "the 4,987 orders are still there" after all the abuse. |
| `test_anomaly_on_database.py` | On real data the detector raises **no** false alarm. **Fault injection:** in a throw-away copy of the database we wipe out every non-Electronics order for one week; the detector must flag that exact week as "down", call it high severity, and blame the removed categories — never Electronics. Neighbouring weeks must stay quiet. |
| `test_mcp_server.py` | The MCP server (lets tools like Claude Desktop use your data safely). Each tool is called directly, then the **real protocol** is spoken to a server subprocess. Dangerous SQL, PII and multi-statement tricks are rejected here too. |
| `test_sql_files_and_dashboard_queries.py` | All 5 SQL analysis files (every query) run without error; the dashboard's data functions return the right shapes and types; filters combine correctly; the Power BI export has the same row counts and **the same total revenue** as the database. |
| `test_pipeline_scripts.py` | The pipeline scripts run **for real** in throw-away places: the data generator recreates the committed raw files byte-for-byte; cleaning raw data reproduces the committed cleaned data exactly; and in a **brand-new empty database** the scripts load, score (RFM/churn), forecast and export — and the result equals the dev database. |

## 5. Data tests (`tests/data`) — the paperwork

| File | In simple words |
|---|---|
| `test_cleaned_csv_quality.py` | Rules every cleaned CSV must obey: unique non-empty IDs, no duplicate rows, every reference resolves, quantities positive, discounts 0–1, ages 10–90, canonical categories, **each payment equals its order's value**, purchases imply add-to-cart, impressions ≥ clicks ≥ conversions, dates inside the window, refunds not above order value, cleaning never *adds* rows. |
| `test_recorded_validation_reports.py` | The project has heavy validators (they start their own Docker databases) whose results are saved in `reports/`. These tests read the saved results so a recorded regression fails the suite: no failed metric/segmentation/pipeline checks, pipeline reproducible, **all red-team attacks blocked**, zero anomaly false alarms, hybrid search ≥ keyword search, held-out AI accuracy ≥ 80%, governed metrics beat naive text-to-SQL. |

## 6. Security tests (`tests/security`)

`test_guardrails.py` is the attack suite for the AI's safety layers:

* **44 attack strings** the SQL validator must reject — DELETE/DROP/TRUNCATE, `SELECT 1; DROP TABLE`, writes hidden inside `WITH`, `pg_sleep`, reading server files, system catalogs, customer names in many disguises (aliases, `SELECT *`, sub-queries), and oversize queries — plus **10 normal queries** that must still be accepted.
* Even if the validator were bypassed, the **database connection itself is read-only**; runaway queries are killed by a timeout; huge results are capped.
* **SQL-injection text in filter values** (`'; DROP TABLE orders;--`, `' OR '1'='1`, …) is treated as harmless data, and malicious metric/dimension/limit/date arguments are rejected.
* The AI's **input screen** refuses write/PII/prompt-leak requests but still answers innocent questions that merely contain scary words ("deleted", "names", "Email"); output masking and untrusted-data fencing work.

## 7. UI tests (`tests/ui`)

Streamlit's headless test mode loads every dashboard page against the practice database. Each page must render **without any exception**; the Home page must show its KPI tiles; and the **Revenue tile on screen must equal the revenue in the database**.

## 8. The metrics that are tracked

`reports/test_metrics.json` and the "Tracked metrics" part of the report contain:

* **Test health** — total / passed / failed / skipped, pass rate, time, per layer.
* **Code coverage** — percentage of product code executed by the tests, per file. (Validation and benchmark *tools* are excluded on purpose; see `.coveragerc`.)
* **Business KPIs** — revenue, orders, profit, margin, AOV, return rate, refunds, net revenue, customers, cancelled orders, units, session conversion, marketing spend — each calculated twice (pandas vs. metric layer) with an "agree?" column. If a number ever changes, you see it.
* **Data quality** — rows per table, rows removed by cleaning, duplicates, null cells.
* **Recorded validation & AI quality** — validator check counts, AI accuracy/latency/tokens, red-team results, document-search hit rates, anomaly false-alarm and recall numbers.
* **Trend** — `test_history.jsonl` keeps one line per full run.

## 9. What to do when something fails

1. Open `reports/test_report.md` → section **Failures**: it names the test and explains in plain words what it was checking.
2. Run just that test: `venv\Scripts\python.exe -m pytest "tests/unit/test_rfm.py::test_segment_rules" -x`.
3. Decide: is the *code* wrong, or did the business rule intentionally change? If the rule changed, update the test (and `docs/metrics_definitions.md`); if not, fix the code.

## 10. Honest limits

* The AI **language model itself** is not unit-tested (it is not deterministic). Its quality is measured by the evaluation in `reports/ai_eval_report.md`, and the test-suite checks that the *recorded* numbers did not regress.
* The anomaly detector is deliberately conservative: zero false alarms, but it only catches strong faults (recall on planted faults is about one third overall, 83% for strong ones). That trade-off is documented in `reports/anomaly_validation_report.md`.
* Coverage is not 100%: the one-off scripts that need a live Ollama model or the heavy validators are covered by their own recorded reports instead.
