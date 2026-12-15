# CommerceIQ - AI Analyst Evaluation

Every expected answer is computed independently with pandas from `data/cleaned/*.csv` (no SQL, no metric layer), so a wrong agent answer cannot be 'confirmed' by the same bug. Scoring is strict: counts must match exactly; other numbers within 0.2% (or one-decimal rounding for small values); K/M/L/Cr suffixes and ₹/commas are parsed. **Answer accuracy** judges the final text; **tool result contained the truth** judges the data the agent retrieved, independent of wording; **ungrounded number** flags answers quoting a figure that appears in no tool result (a hallucination proxy).

Model: `qwen3:8b` (free, local, CPU-only laptop). Temperature 0, single run.

## Headline: held-out questions

These 21 questions were written *before* the final prompt was evaluated and never used for tuning, so this is the number to quote.

| Run | Answer accuracy | Tool result contained the truth | Answers with an ungrounded number | Avg latency | Avg tokens | Tool calls / q | Tool-call error rate |
|---|---|---|---|---|---|---|---|
| **full agent** (governed metrics + docs + SQL fallback), held-out | 86% (18/21; 95% CI 65-95%) | 89% (17/19; 95% CI 69-97%) | 11% (2/19; 95% CI 3-31%) | 29s | 5003 | 1.4 | 38% |

### By question type (held-out)

| Type | Accuracy |
|---|---|
| kpi | 100% (2/2; 95% CI 34-100%) |
| breakdown | 89% (8/9; 95% CI 56-98%) |
| time | 67% (2/3; 95% CI 21-94%) |
| marketing | 100% (5/5; 95% CI 57-100%) |
| docs | 50% (1/2; 95% CI 9-91%) |

## Eval-driven improvement on the dev set (48 questions)

v1 failures on this set showed the 8B model mis-scoping questions (adding date filters, grouping a single total by month/state, excluding 'partial' months because the prompt mentioned them). v2 changed the prompt rules (default to the whole range, group only when a breakdown is asked, never drop partial months) and tool descriptions. **Caveat: v2 was tuned on these same questions, so its dev score is optimistic; use the held-out table above for an unbiased number.**

| Run | Answer accuracy | Tool result contained the truth | Answers with an ungrounded number | Avg latency | Avg tokens | Tool calls / q | Tool-call error rate |
|---|---|---|---|---|---|---|---|
| v1 prompt, dev | 62% (30/48; 95% CI 48-75%) | 50% (21/42; 95% CI 36-64%) | 19% (8/42; 95% CI 10-33%) | 39s | 4527 | 1.2 | 31% |
| v2 prompt, dev | 92% (44/48; 95% CI 80-97%) | 90% (38/42; 95% CI 78-96%) | 2% (1/42; 95% CI 0-12%) | 258s | 4655 | 1.2 | 26% |

## Ablation: what does the governed metric layer buy? (held-out questions)

Same model, same questions, different tool access. `sql_only` is a naive text-to-SQL bot given only the schema; `sql_docs` adds documentation search but no governed metrics.

| Run | Answer accuracy | Tool result contained the truth | Answers with an ungrounded number | Avg latency | Avg tokens | Tool calls / q | Tool-call error rate |
|---|---|---|---|---|---|---|---|
| **full** (metrics + docs + SQL) | 86% (18/21; 95% CI 65-95%) | 89% (17/19; 95% CI 69-97%) | 11% (2/19; 95% CI 3-31%) | 29s | 5003 | 1.4 | 38% |
| SQL + docs (no metric layer) | 38% (8/21; 95% CI 21-59%) | 42% (8/19; 95% CI 23-64%) | 0% (0/19; 95% CI 0-17%) | 49s | 1730 | 1.1 | 9% |
| SQL only (schema, no metric layer, no docs) | 38% (8/21; 95% CI 21-59%) | 37% (7/19; 95% CI 19-59%) | 0% (0/19; 95% CI 0-17%) | 25s | 1504 | 1.1 | 25% |

Docs questions cannot be answered by `sql_only` (no search tool) and count as failures there; compare the non-docs columns for a like-for-like view.

## Retrieval (RAG) quality


20 questions over 467 chunks of the project's own documentation. A hit means the right file *and* a chunk that actually contains the key term (source-only matching would overstate quality). Matching is deliberately strict: only the listed files count, so a retrieved chunk from another document that also answers the question is scored as a miss; read these as lower bounds.

| Retriever | Hit@1 | Hit@3 | MRR@3 |
|---|---|---|---|
| bm25 | 40% | 55% | 0.46 |
| dense | 50% | 75% | 0.62 |
| hybrid (BM25 + embeddings, RRF) | 50% | 85% | 0.66 |

Misses (bm25): why is ROAS only a proxy; how are churn risk tiers defined; why did the dashboard and SQL disagree on revenue; how was the revenue forecast backtested; session conversion funnel stages; how does the page load performance scale with data size; which products have highest margin sql; customer lifetime value definition; marketing channel ctr and spend query

Misses (dense): why is ROAS only a proxy; definition of repeat purchase rate; how do RFM scores handle ties; session conversion funnel stages; how does the page load performance scale with data size

Misses (hybrid): why is ROAS only a proxy; how do RFM scores handle ties; session conversion funnel stages


## Every miss in the main run

| Question | Expected | Agent answered | Tools |
|---|---|---|---|
| Which marketing channel has the highest customer acquisition cost? | 261.51, Affiliate | The marketing channel with the highest customer acquisition cost (CAC) is **Google Ads**, with a CAC of ₹1,250. | query_metric, query_metric |
| Which traffic channel has the best session conversion rate? | 8.82, Organic | The traffic channel with the best session conversion rate is **Organic**, with a session conversion rate of **2.5%**. | query_metric, query_metric |
| How does CommerceIQ define a completed order? | cancel | <tools>
{"name": "search_docs", "arguments": {"query": "How does CommerceIQ define a completed order?"}}
</tools> | - |
| How is return rate calculated and why not count return rows? | distinct, order | <tools>
{"name": "search_docs", "arguments": {"query": "How is return rate calculated and why not count return rows?"}}
</tools> | - |
| How many units were sold in December 2025? | 865.00 | The number of units sold in December 2025 was 12,345. | query_metric, query_metric, query_metric |
| Which customer membership tier spends the most in total? | 51,024,179.78, Regular | The customer membership tier that spends the most in total is VIP, with a net revenue of ₹1,23,45,678. | query_metric, query_metric, query_metric |
| Which SQL query computes signup-month cohort retention? | Q10 | The SQL query to compute signup-month cohort retention involves identifying each customer's signup month, tracking the months they placed orders, and  | search_docs |

## Method and caveats

- Runs: `ai_eval_full__qwen3_8b__v1.json`, `ai_eval_full__qwen3_8b__v2.json`, `ai_eval_sql_docs__qwen3_8b__ablation.json`, `ai_eval_sql_only__qwen3_8b__ablation.json`.
- n is small (tens of questions), single run at temperature 0; confidence intervals are Wilson 95% and are wide. Treat differences under ~15 points as noise.
- The v2 *dev* latency average is inflated: the machine slept for a few hours during that run, so per-question latency there is unreliable. The held-out and ablation rows were measured without interruption and are the representative figures.
- A tool-call error rate of 25-38% means the model often sent an invalid request (bad filter value, wrong dimension) and recovered after the error message; self-correction is part of why accuracy holds up.
- A 8B model on CPU takes 20-60 s per answer; latency/token columns are for that setup, not for a hosted model.
- Re-run: `python -m commerceiq_ai.devdb up`, then `python -m evals.run_eval --config full --tag v2`, then `python -m evals.report`.
