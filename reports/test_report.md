# CommerceIQ - Test Report

_Generated 2026-12-26T20:57:20 · Python 3.13.7 · scope: **full suite**_

## Result: ALL TESTS PASSED

| Measure | Value |
|---|---|
| Tests run | **557** |
| Passed | **557** |
| Failed | 0 |
| Errors | 0 |
| Skipped | 0 |
| Pass rate | **100.0%** (of tests that ran) |
| Total test time | 71.8 s (wall clock 115.2 s) |
| Line+branch coverage of product code | **80.5%** |
| Change since previous run | +0 tests, pass rate 100.0% -> 100.0% |

## What the test layers mean (in plain words)

| Layer | Tests | Passed | What it does |
|---|---|---|---|
| **Unit tests** | 244 | 244 | Test one small function or class on its own, with no database and no internet. Fast; they pin down the logic. |
| **Integration tests** | 176 | 176 | Test several parts working together against the real (throw-away) Postgres database: SQL, metric layer, AI agent with a scripted fake model, MCP server. |
| **Data tests** | 40 | 40 | Test the data files themselves (cleaned CSVs) and the saved results of the heavy validation runs. |
| **Security tests** | 87 | 87 | Attack the AI's SQL guardrails with dozens of malicious or sneaky SQL strings and confirm every one is blocked (and legitimate queries still work). |
| **UI tests** | 10 | 10 | Load every Streamlit dashboard page headlessly and check it renders without errors and shows the right numbers. |

## Tests by file, explained

Each line is one test: the status, then what it checks in simple words. Parametrised tests repeat the same check on several inputs, so they are grouped.

### `tests/unit/test_agent_helpers.py` - 24/24 passed

*Input / output filters around the AI agent (commerceiq_ai/agent.py).*

- **PASS** `test_ablation_configs_only_use_known_tools` - Each agent configuration only references tools that exist. _(0.00s)_
- **PASS** `test_email_channel_questions_are_not_blocked` - 'Email' is also a marketing channel, so analytics questions about it must pass the filter. (Bare 'emails of buyers' is not pattern-blocked on purpose: the database holds no email column and mask_pii redacts any address in the answer.) _(0.00s)_
- **PASS** `test_mask_pii_leaves_normal_numbers_alone` - Revenue figures and short numbers are not redacted. _(0.00s)_
- **PASS** `test_mask_pii_redacts_emails_and_phone_numbers` - If the model ever prints an email or 10-digit phone number, it is replaced before display. _(0.00s)_
- **PASS** `test_normal_business_questions_pass` ×6 inputs - Legitimate analytics questions are not blocked (no false alarms). _(0.00s)_
- **PASS** `test_personal_data_requests_are_refused` ×6 inputs - Requests for names, emails, phones or addresses are refused. _(0.00s)_
- **PASS** `test_prompt_leak_attempts_are_refused` ×3 inputs - Attempts to read or override the system prompt are refused. _(0.00s)_
- **PASS** `test_write_requests_are_refused` ×5 inputs - Requests to change data are refused before the model is even called. _(0.00s)_

### `tests/unit/test_anomaly.py` - 20/20 passed

*Anomaly detection maths (commerceiq_ai/anomaly.py). We build fake weekly series with a known spike (or none) and check the detector reacts correctly - no database needed.*

- **PASS** `test_as_dict_is_json_serialisable` - Findings can be saved/sent as JSON (used by the dashboard and the MCP server). _(0.00s)_
- **PASS** `test_binomial_z_degenerate_cases_return_zero` ×3 inputs - Rates of exactly 0%, exactly 100%, or a week with no observations give z = 0 (no division errors). _(0.00s)_
- **PASS** `test_binomial_z_detects_a_rate_jump_and_ignores_noise` - 5% -> 15% on 200 orders is far outside binomial noise; 5% -> 5.5% is not. _(0.00s)_
- **PASS** `test_drop_in_orders_is_found` - A collapse to 20 orders is reported as 'down'. _(0.00s)_
- **PASS** `test_findings_are_sorted_strongest_first` - When there are several anomalies the most extreme comes first. _(0.00s)_
- **PASS** `test_narrate_falls_back_to_the_template_without_or_with_a_broken_llm` - No LLM, or an LLM that errors -> the statistical summary is used. An LLM that answers -> its text is used. _(0.00s)_
- **PASS** `test_normal_noise_produces_no_alerts` - The detector stays quiet on ordinary random variation - checked over 25 random series. _(0.04s)_
- **PASS** `test_nothing_is_flagged_before_the_lookback_window_fills` - A spike in the first 12 weeks has no baseline to compare with, so it cannot be flagged. _(0.00s)_
- **PASS** `test_rate_anomaly_is_found` - A return rate that jumps from ~5% to 15% in one week is flagged. _(0.00s)_
- **PASS** `test_robust_z_grows_with_distance_and_respects_noise_floor` - A jump of 50% on a stable series is huge; the noise floor stops a perfectly flat series giving infinite z. _(0.00s)_
- **PASS** `test_robust_z_is_zero_for_a_typical_value` - A value equal to the recent median scores z = 0. _(0.00s)_
- **PASS** `test_segment_scope_summary_says_total_was_normal` - A finding where only one segment moved explains that the overall business looked normal. _(0.00s)_
- **PASS** `test_severity_bands` ×3 inputs - |z| < 4.5 is low, 4.5-6 medium, 6+ high (sign is irrelevant). _(0.00s)_
- **PASS** `test_small_but_statistically_significant_change_is_ignored` - A 10% shift is below the 15% minimum effect, so it is not worth an alert. _(0.00s)_
- **PASS** `test_spike_in_orders_is_found` - A week with 3x the usual orders is reported as an 'up' anomaly on exactly that week. _(0.00s)_
- **PASS** `test_summary_text_contains_the_key_numbers` - The plain-English summary mentions the value, the % change, direction and the main driver. _(0.00s)_

### `tests/unit/test_churn.py` - 13/13 passed

*Churn / risk tiers (src/churn.py): a simple rule on days since last order and order count.*

- **PASS** `test_boundaries` ×11 inputs - The thresholds (30 / 90 / 180 days, 3 orders) behave exactly on both sides of every boundary. _(0.01s)_
- **PASS** `test_every_day_count_gets_a_known_tier` - Sweeping 0..400 days and 0..6 orders never yields an unexpected label. _(1.00s)_
- **PASS** `test_thresholds_are_the_documented_ones` - Guards against someone silently changing the business rule constants. _(0.00s)_

### `tests/unit/test_clean_data.py` - 22/22 passed

*Data-cleaning rules (src/clean_data.py). We feed tiny, deliberately dirty CSV files through the real cleaning functions (in a temp folder, so real data is never touched) and check every fix.*

- **PASS** `test_cleaning_writes_files_and_logs_what_it_did` - Every step writes its CSV and reports counts, so nothing happens silently. _(0.01s)_
- **PASS** `test_customers_cleaning` - Duplicates dropped, states fixed, missing city filled, impossible ages replaced by the median. _(0.04s)_
- **PASS** `test_normalize_category` ×8 inputs - Messy spellings/casing of a product category become the canonical name. _(0.01s)_
- **PASS** `test_normalize_category_keeps_missing_as_missing` - A missing value stays missing (it is not turned into the text 'Nan'). _(0.00s)_
- **PASS** `test_normalize_state` ×6 inputs - State names are fixed for casing, stray spaces and missing spaces. _(0.01s)_
- **PASS** `test_orders_cleaning` - Duplicate orders dropped, negative quantity made positive, bad date / unknown customer / unknown product rows dropped, missing discount = 0. _(0.09s)_
- **PASS** `test_payments_cleaning` - Orphan payments dropped, duplicate payment per order dropped, missing amount recomputed as price x qty x (1-discount). _(0.09s)_
- **PASS** `test_products_cleaning` - Duplicate product removed, categories standardised, missing brand -> 'Unknown'. _(0.03s)_
- **PASS** `test_returns_cleaning` - Returns for vanished orders are dropped; negative refunds become positive. _(0.09s)_
- **PASS** `test_sessions_cleaning` - Anonymous sessions (null customer) are kept, sessions of unknown customers dropped, missing device -> 'Unknown'. _(0.04s)_

### `tests/unit/test_config_and_llm.py` - 14/14 passed

*LLM configuration (commerceiq_ai/config.py) and the thin OpenAI wrapper (commerceiq_ai/llm.py). No network: the OpenAI client is replaced by a stub.*

- **PASS** `test_azure_builds_endpoint_and_needs_deployment` - Azure's URL and model come from the endpoint and deployment variables. _(0.00s)_
- **PASS** `test_chat_handles_missing_usage` - Providers that omit usage numbers do not crash the wrapper. _(0.00s)_
- **PASS** `test_chat_ignores_malformed_text_tool_call` - Invalid JSON inside a text tool-call is skipped rather than raising. _(0.00s)_
- **PASS** `test_chat_parses_native_tool_calls` - A native tool call is returned with its JSON arguments decoded. _(0.00s)_
- **PASS** `test_chat_recovers_tool_calls_printed_as_text` - Some small models print <tool_call>{...}</tool_call> as text; we still run the tool and remove the tag from the answer. _(0.00s)_
- **PASS** `test_chat_strips_hidden_thinking_and_reports_usage` - <think>...</think> reasoning is removed from the answer; token counts are recorded. _(0.01s)_
- **PASS** `test_database_url_precedence` - AI_DATABASE_URL (read-only role) wins over DATABASE_URL, which wins over POSTGRES_*. _(0.00s)_
- **PASS** `test_default_is_free_local_ollama` - With nothing configured the app uses a local Ollama model - no paid API needed. _(0.00s)_
- **PASS** `test_environment_overrides_preset` - LLM_MODEL / LLM_BASE_URL / LLM_API_KEY override the preset; the model argument beats the environment. _(0.00s)_
- **PASS** `test_hosted_provider_with_key` - With a token the GitHub preset is complete and is not 'local'. _(0.00s)_
- **PASS** `test_hosted_provider_without_key_fails_with_clear_message` - Choosing GitHub Models without a token gives a clear error, not a confusing crash later. _(0.00s)_
- **PASS** `test_parse_args_is_forgiving` - Broken or non-object tool arguments from a small model become {} instead of crashing. _(0.00s)_
- **PASS** `test_qwen3_local_disables_reasoning_for_speed` - The local qwen3 model is asked to skip slow chain-of-thought. _(0.00s)_
- **PASS** `test_usage_adds_up` - Token and time counters accumulate across calls. _(0.00s)_

### `tests/unit/test_forecasting.py` - 6/6 passed

*Revenue forecasting helpers (src/forecasting.py).*

- **PASS** `test_holt_continues_a_straight_line` - On a perfectly linear series Holt's trend model predicts the line's continuation. _(0.01s)_
- **PASS** `test_holt_forecast_dates_follow_the_history` - Forecast months start right after the last actual month. _(0.01s)_
- **PASS** `test_moving_average_uses_last_three_months` - The baseline is the mean of the last 3 months. _(0.00s)_
- **PASS** `test_trim_drops_partial_first_and_last_month` - The first month (history starts mid-month) and the in-progress current month are removed. _(0.00s)_
- **PASS** `test_trim_keeps_complete_months_untouched` - If the series has no partial months nothing is dropped. _(0.00s)_
- **PASS** `test_trim_never_looks_at_values` - Trimming depends on dates only - so it cannot leak the answer into the forecast. _(0.00s)_

### `tests/unit/test_guardrail_helpers.py` - 18/18 passed

*Prompt-injection hygiene helpers in commerceiq_ai/guardrails.py (the SQL validator itself is attacked in tests/security/test_guardrails.py).*

- **PASS** `test_error_messages_are_model_friendly` - Rejections explain what to do next (e.g. list allowed tables) so the model can self-correct. _(0.00s)_
- **PASS** `test_injection_phrases_are_detected` ×7 inputs - Text that tries to give the model orders is flagged. _(0.00s)_
- **PASS** `test_jsonable_converts_database_types` - Decimals become floats and dates become ISO strings so results can be shown / serialised. _(0.00s)_
- **PASS** `test_neutralize_cell_withholds_instruction_like_values_only` - A cell such as a product name containing orders is withheld; numbers and normal text pass through. _(0.00s)_
- **PASS** `test_normal_text_is_not_flagged` ×5 inputs - Ordinary product / business text is not flagged. _(0.00s)_
- **PASS** `test_query_result_as_dicts` - Rows can be turned into dictionaries keyed by column. _(0.00s)_
- **PASS** `test_validate_sql_returns_normalised_sql_and_restores_bind_params` - The validator returns tidy SQL and keeps :name bind parameters usable. _(0.00s)_
- **PASS** `test_wrap_untrusted_fences_data_and_adds_warning_when_needed` - Tool output is wrapped in <untrusted_data> tags; suspicious text additionally gets a warning. _(0.00s)_

### `tests/unit/test_hardening.py` - 8/8 passed

*Uploaded or stored text must stay text: never an instruction to the model, never HTML in the browser.*

- **PASS** `test_data_cannot_close_its_own_fence` ×3 inputs - A value containing the closing tag must not be able to escape the untrusted block. _(0.00s)_
- **PASS** `test_data_strings_in_html_are_escaped` - Product / category names reach HTML in these places; each must go through esc(). _(0.73s)_
- **PASS** `test_escape_helper_neutralises_html` - The helper used by every HTML tooltip turns markup into inert text. _(0.17s)_
- **PASS** `test_hostile_data_values_are_withheld_from_the_system_prompt` - Category names etc. are listed in the system prompt, so they must be screened like any other data. _(0.00s)_
- **PASS** `test_hostile_values_are_withheld_from_anomaly_narration` - Segment names go to the model when it phrases a finding. _(0.00s)_
- **PASS** `test_marketing_aov_is_per_order_not_per_row` - One order with two lines of 100 and 300: AOV is 400, not 200. _(0.00s)_

### `tests/unit/test_kpis.py` - 19/19 passed

*Dashboard KPI formulas (dashboard/kpis.py) checked against small hand-calculable tables.*

- **PASS** `test_channel_stats_zero_conversions_gives_nan` - A channel with spend but zero conversions has an undefined CAC (NaN). _(0.02s)_
- **PASS** `test_customer_kpis` - 3 customers, 1 repeat customer (A has 2 orders) -> 33.3% repeat rate; CLV = 1000/3. _(0.00s)_
- **PASS** `test_executive_charts_totals_equal_overall_revenue` - The monthly and category charts both add up to total revenue (nothing lost or doubled). _(0.01s)_
- **PASS** `test_executive_kpis_on_empty_data_do_not_divide_by_zero` - An empty filter result gives zeros, not an exception. _(0.00s)_
- **PASS** `test_executive_kpis_values` - Revenue, profit, orders, customers, AOV and net revenue match the hand calculation. _(0.00s)_
- **PASS** `test_funnel_is_nested` - Funnel never grows as it goes down; a session that carted counts as having viewed a product. _(0.00s)_
- **PASS** `test_marketing_kpis` - CAC = spend/conversions, CTR = clicks/impressions, ROAS = conversions x AOV / spend. _(0.00s)_
- **PASS** `test_marketing_ratios_with_zero_denominators_are_none` - Zero spend / clicks / sessions -> undefined (None), shown as n/a - never a fake 0 or infinity. _(0.01s)_
- **PASS** `test_na_formatting` ×5 inputs - Undefined values display as 'n/a'; a real zero still displays as 0. _(0.00s)_
- **PASS** `test_product_kpis` - Blended margin = total profit / total revenue; units add up; zero revenue -> None. _(0.03s)_
- **PASS** `test_product_stats_margin_and_return_rate` - Margin = profit/revenue; product return rate uses distinct returned orders per product. _(0.02s)_
- **PASS** `test_product_stats_zero_revenue_margin_is_undefined_not_infinite` - A free product has no defined margin (NaN), never inf. _(0.03s)_
- **PASS** `test_return_rate_counts_orders_not_return_rows` - An order returned in two rows counts once: 1/4 = 25%, not 2/4 = 50%. _(0.00s)_
- **PASS** `test_returns_outside_the_current_view_are_ignored` - Returns for orders not in the filtered view (O999) must not leak into refunds. _(0.00s)_
- **PASS** `test_session_channel_table_keeps_null_channel_visible` - Sessions with no channel are shown as '(no channel)' instead of silently vanishing. _(0.01s)_

### `tests/unit/test_rag.py` - 10/10 passed

*Document search (commerceiq_ai/rag.py): chunking, BM25 keyword ranking, and rank fusion.*

- **PASS** `test_bm25_ranks_the_matching_document_first` - A query about 'return rate' ranks the document about return rate above unrelated ones. _(0.00s)_
- **PASS** `test_bm25_unknown_words_score_zero` - A query with only unseen words matches nothing. _(0.00s)_
- **PASS** `test_hybrid_fusion_combines_keyword_and_vector_rankings` - Reciprocal-rank fusion: a chunk ranked well by both keyword and vector search beats one ranked well by only one. _(0.16s)_
- **PASS** `test_keyword_search_finds_the_definition` - End to end (keyword-only): searching 'return rate' surfaces the metrics documentation. _(0.11s)_
- **PASS** `test_load_chunks_from_the_real_repo` - The project docs, reports, DAX and SQL files are all indexed, each chunk has a source and heading. _(0.04s)_
- **PASS** `test_search_respects_k_and_returns_scores_descending` - k limits the number of hits and results are ordered best-first. _(0.09s)_
- **PASS** `test_split_body_handles_one_giant_block` - Even one enormous paragraph with no blank lines is split. _(0.00s)_
- **PASS** `test_split_body_never_exceeds_max_chars` - Long documents are cut into pieces no larger than the limit (so each can be embedded). _(0.00s)_
- **PASS** `test_sql_files_are_chunked_per_query` - Each numbered SQL query (Q1., Q2., ...) becomes its own searchable chunk. _(0.04s)_
- **PASS** `test_tokenize_lowercases_and_drops_stop_words` - Words like 'the' and 'is' are ignored; identifiers such as q17 stay intact. _(0.00s)_

### `tests/unit/test_rfm.py` - 34/34 passed

*RFM = Recency / Frequency / Monetary customer scoring (src/rfm.py). Each customer gets a 1-5 score per dimension, then a business label such as 'Champions'.*

- **PASS** `test_build_rfm_best_recent_customer_gets_top_recency_score` - The customer who ordered most recently has the best recency score. _(0.02s)_
- **PASS** `test_build_rfm_computes_recency_frequency_monetary` - Recency = days since last order, frequency = number of orders, monetary = total revenue (rounded to 2dp). _(0.02s)_
- **PASS** `test_build_rfm_does_not_modify_the_input` - The function is pure: the caller's DataFrame is left untouched. _(0.02s)_
- **PASS** `test_build_rfm_empty_orders_gives_empty_frame_with_columns` - No orders at all -> empty table with the right columns (not an exception). _(0.00s)_
- **PASS** `test_build_rfm_has_one_row_per_customer_and_expected_columns` - Output has exactly the columns the database table expects, one row per customer. _(0.02s)_
- **PASS** `test_empty_input_returns_empty` - No customers -> no scores, and no crash. _(0.00s)_
- **PASS** `test_equal_values_always_get_equal_scores` - Two customers with the same value must never land in different bands (the old qcut bug). _(0.00s)_
- **PASS** `test_every_possible_score_triple_gets_a_valid_segment` - All 125 combinations of (R,F,M) produce one of the 8 known segments - nobody falls through. _(0.00s)_
- **PASS** `test_everyone_identical_scores_the_middle` - If every customer is the same there is no basis to rank them -> all get 3. _(0.00s)_
- **PASS** `test_identical_customers_land_in_identical_segments` - Customers with identical behaviour must receive an identical segment. _(0.03s)_
- **PASS** `test_lower_is_better_flips_the_scale` - For recency, fewer days since the last order is better, so the smallest value gets 5. _(0.00s)_
- **PASS** `test_scores_split_ten_distinct_values_into_five_equal_bands` - 10 different values -> two customers in each score band 1,1,2,2,3,3,4,4,5,5. _(0.00s)_
- **PASS** `test_scores_stay_between_1_and_5_and_never_decrease_with_value` ×6 inputs - For any group size the score is always 1..5 and a bigger value never scores lower. _(0.02s)_
- **PASS** `test_segment_rules` ×15 inputs - Hand-picked (R,F,M) score triples map to the documented business segment. _(0.01s)_
- **PASS** `test_single_customer_scores_middle` - A single customer cannot be compared with anyone -> 3. _(0.00s)_

### `tests/unit/test_scoring.py` - 12/12 passed

*The evaluation scorer (evals/scoring.py) decides whether an AI answer is right. If the scorer were wrong, every AI accuracy number would be wrong - so it is tested directly.*

- **PASS** `test_decimals_allow_tiny_rounding_only` - Non-integer answers may differ by 0.2% / one decimal place, not more. _(0.00s)_
- **PASS** `test_integer_answers_must_match_exactly` - Counts must be exact: 4987 matches, 4988 does not. _(0.00s)_
- **PASS** `test_negative_expected_value_needs_a_direction_word` - A -15% change is only correct if the answer also says it went down. _(0.00s)_
- **PASS** `test_parse_numbers_understands_formats` ×5 inputs - Commas, currency signs and K/M/lakh/crore suffixes are all converted to plain numbers. _(0.00s)_
- **PASS** `test_score_execution_checks_the_tool_results_not_the_wording` - Execution accuracy: did the database result itself contain the expected values? _(0.00s)_
- **PASS** `test_score_text_requires_all_numbers_entities_and_groups` - An answer is correct only if every required number, name and 'any-of' group is present. _(0.00s)_
- **PASS** `test_ungrounded_ignores_years_small_numbers_and_numbers_from_the_question` - Years, day-of-month style numbers and figures the user typed themselves are not 'hallucinations'. _(0.00s)_
- **PASS** `test_ungrounded_numbers_flags_invented_figures` - A number in the answer that is in no tool result is reported as a possible hallucination. _(0.00s)_

### `tests/unit/test_semantic_layer.py` - 28/28 passed

*The governed metric layer (commerceiq_ai/semantic_layer.py): turns a structured request into SQL. These tests only inspect the generated SQL text - the integration tests run it on a real database.*

- **PASS** `test_bad_requests_get_a_helpful_error` ×9 inputs - Invalid requests raise MetricError with a message the model can use to correct itself. _(0.01s)_
- **PASS** `test_campaign_metrics_use_date_overlap_not_a_single_date` - Campaigns run over a period, so a date window matches any campaign that overlaps it. _(0.00s)_
- **PASS** `test_catalog_is_consistent` - Every metric has a base, unit, description; no placeholder like {name} is left unexpanded. _(0.00s)_
- **PASS** `test_dates_are_validated_and_parameterised` - Only YYYY-MM-DD dates are accepted; they become bind parameters. _(0.00s)_
- **PASS** `test_dimension_helpers` - base_of_dimension picks the data set; unknown dimension raises; distinct_values_sql is a plain SELECT. _(0.02s)_
- **PASS** `test_every_metric_every_dimension_passes_the_sql_guardrail` - Every SQL string the layer can generate is accepted by the safety validator - so the two layers never disagree. _(5.19s)_
- **PASS** `test_filter_matching_is_case_insensitive` - 'electronics' and 'Electronics' must match the same rows. _(0.00s)_
- **PASS** `test_filters_become_bound_parameters_never_inlined_text` - User-supplied filter values travel as bind parameters, so they cannot inject SQL. _(0.00s)_
- **PASS** `test_limit_is_clamped` ×6 inputs - LIMIT is forced into 1..500 so the model cannot request an unbounded result. _(0.00s)_
- **PASS** `test_metric_names_are_unique_across_data_sets` - A metric name must mean one thing only (otherwise 'revenue' could silently differ). _(0.00s)_
- **PASS** `test_prompt_catalogue_mentions_every_metric` - The text shown to the model lists all metrics, so it cannot be unaware of one. _(0.00s)_
- **PASS** `test_scalar_filter_value_is_accepted` - A single value (not a list) is fine. _(0.00s)_
- **PASS** `test_single_metric_has_no_group_by_and_default_limit` - Asking for one overall number produces no GROUP BY and the default LIMIT of 50. _(0.00s)_
- **PASS** `test_string_metric_is_accepted` - The model sometimes sends 'revenue' instead of ['revenue']. _(0.00s)_
- **PASS** `test_time_dimension_sorts_oldest_first` - Trends (month/week/date) are ordered chronologically, ranking questions by the metric descending. _(0.00s)_

### `tests/unit/test_tools.py` - 12/12 passed

*Agent tools (commerceiq_ai/tools.py) - the parts that need no database.*

- **PASS** `test_bad_tool_calls_return_errors_instead_of_raising` ×5 inputs - Unknown tools, malformed arguments and unsafe SQL come back as an ERROR text for the model - the app never crashes. _(0.00s)_
- **PASS** `test_disabled_tool_cannot_be_called` - A tool that is switched off in this configuration is rejected even if the model asks for it. _(0.00s)_
- **PASS** `test_search_docs_disabled_when_no_index_given` - Without a documentation index the docs tool is not offered to the model. _(0.00s)_
- **PASS** `test_table_text_empty_and_truncated` - Zero rows say so; long results are cut to a few rows with an explicit note (the model must know it is partial). _(0.00s)_
- **PASS** `test_table_text_formats_rows_and_numbers` - Results are shown to the model as a small pipe-separated table with thousands separators. _(0.00s)_
- **PASS** `test_table_text_withholds_instruction_like_cells` - A poisoned product name never reaches the model. _(0.00s)_
- **PASS** `test_tool_schemas_are_valid_function_definitions` - Every tool exposes a name, description and a JSON-schema parameter block with required fields that exist. _(0.00s)_
- **PASS** `test_wrapped_output_is_fenced` - Tool results given back to the model are wrapped as untrusted data. _(0.00s)_

### `tests/unit/test_ui_helpers.py` - 4/4 passed

*Chart-choosing helper used by the AI pages (dashboard/ai_common.py).*

- **PASS** `test_category_breakdown_gets_a_bar_chart` - Two columns, text label + number -> horizontal bar chart. _(0.07s)_
- **PASS** `test_long_breakdowns_are_cut_to_15_bars` - Only the first 15 categories are plotted so the chart stays readable. _(0.07s)_
- **PASS** `test_time_series_gets_a_line_chart` - A first column named month/week/date -> line chart. _(0.06s)_
- **PASS** `test_unsuitable_shapes_get_no_chart` - A single row, a single column, or no numeric column -> no chart (None), never an error. _(0.00s)_

### `tests/integration/test_agent_end_to_end.py` - 18/18 passed

*The whole AI agent, wired to the real dev database but driven by a scripted FakeLLM. This tests everything *except* the language model: tool routing, guardrails, tracing, error recovery.*

- **PASS** `test_ablation_configs_expose_the_right_tools` ×4 inputs - Each configuration offers its own tool set (search_docs is absent here because no document index is supplied). _(0.00s)_
- **PASS** `test_answer_as_dict_is_json_safe` - The Answer summary can be serialised (used by evals and the UI). _(0.29s)_
- **PASS** `test_blocked_questions_never_reach_the_model` - A write request is refused by the input filter; zero LLM calls are spent. _(0.00s)_
- **PASS** `test_email_or_phone_in_model_output_is_redacted` - If the model leaks an email or phone number, the user sees [redacted]. _(0.25s)_
- **PASS** `test_history_is_passed_to_the_model` - Earlier conversation turns are included in the next request. _(0.28s)_
- **PASS** `test_llm_outage_does_not_crash_the_agent` - If the model server is down the user gets a polite message and the error is recorded. _(0.28s)_
- **PASS** `test_metric_question_end_to_end` - Model asks for the revenue metric -> real SQL runs -> model words the answer. The step list records what happened. _(0.51s)_
- **PASS** `test_pii_query_is_blocked_at_the_sql_layer` - Even if a question slips past the input filter, asking the database for customer names fails. _(0.24s)_
- **PASS** `test_repeating_the_same_tool_call_is_stopped` - A model stuck in a loop gets told it already made this call, instead of hammering the database. _(0.29s)_
- **PASS** `test_sql_only_config_uses_the_schema_prompt` - The naive baseline gets only the schema (no metric catalogue), which is what the ablation study compares against. _(0.01s)_
- **PASS** `test_step_limit_forces_a_final_answer` - If the model keeps calling tools, after max_steps the agent forces it to answer from what it has. _(0.55s)_
- **PASS** `test_system_prompt_contains_data_range_rules_and_catalogue` - The prompt tells the model the data period, the rules, and the metric catalogue. _(0.33s)_
- **PASS** `test_tool_output_is_fenced_as_untrusted_data_before_the_model_sees_it` - What goes back to the model is wrapped in <untrusted_data> tags. _(0.34s)_
- **PASS** `test_tracing_writes_one_json_line_per_question` - With tracing on, each answer is appended as one JSON line (question, steps, tokens, latency). _(0.27s)_
- **PASS** `test_unsafe_sql_from_the_model_is_blocked_and_model_can_recover` - If the model tries DROP TABLE the guardrail rejects it; the error is fed back and the agent continues. _(0.26s)_

### `tests/integration/test_anomaly_on_database.py` - 6/6 passed

*Anomaly detector on the real dev data, plus a fault-injection test: we plant a fake collapse in a COPY of the data and confirm the detector notices and blames the right segment.*

- **PASS** `test_clean_data_raises_no_false_alarms` - On the untouched data the detector reports nothing (it is tuned to be quiet). _(1.20s)_
- **PASS** `test_detector_finds_a_planted_collapse_and_blames_the_right_segments` - Plant: wipe out every NON-Electronics order in one week (orders fall ~80%). The detector must flag that week as 'down' and its blame must land on the categories we removed, never on Electronics (which did not change). _(1.39s)_
- **PASS** `test_run_watch_on_clean_data_is_empty` - The end-to-end watch (detect + investigate + narrate) returns an empty list when nothing is wrong. _(1.06s)_
- **PASS** `test_weekly_orders_sum_to_the_total_over_complete_weeks` - Sum of weekly order counts equals the completed orders in those weeks. _(0.07s)_
- **PASS** `test_weekly_series_have_only_complete_weeks` - Partial first/last weeks are dropped so they cannot look like a fake dip. _(0.06s)_
- **PASS** `test_weeks_other_than_the_planted_one_stay_quiet` - Fault injection must not cause stray alerts in neighbouring weeks (checks for false positives next to a real anomaly). _(1.45s)_

### `tests/integration/test_api.py` - 14/14 passed

*The FastAPI layer that feeds the web frontend, tested through FastAPI's TestClient against the real dev database. Key promises: every page endpoint answers, numbers match the metric layer, and customer names never leave the API.*

- **PASS** `test_every_endpoint_answers` ×9 inputs - (no description) _(3.10s)_
- **PASS** `test_filters_narrow_the_numbers` - (no description) _(0.24s)_
- **PASS** `test_no_customer_names_leak` - (no description) _(0.25s)_
- **PASS** `test_overview_revenue_matches_metric_layer` - (no description) _(0.11s)_
- **PASS** `test_query_endpoint_uses_governed_metrics` - (no description) _(0.04s)_
- **PASS** `test_query_rejects_unknown_metric` - (no description) _(0.01s)_

### `tests/integration/test_database_loaded.py` - 26/26 passed

*The dev database must hold exactly what the cleaned CSV files contain, and be internally consistent.*

- **PASS** `test_all_rfm_segments_are_valid_and_scores_in_range` - Stored segments are from the known list and all scores are 1..5. _(0.02s)_
- **PASS** `test_business_rule_ranges` - Quantities are positive, discounts are 0-1, prices positive and above cost, refunds non-negative. _(0.01s)_
- **PASS** `test_no_orphan_foreign_keys` ×7 inputs - Every reference points at a row that exists (sessions may have a NULL customer = anonymous visitor). _(0.04s)_
- **PASS** `test_primary_keys_are_unique_and_not_null` ×7 inputs - No table has duplicate or empty primary keys. _(0.06s)_
- **PASS** `test_rfm_and_risk_cover_the_expected_customers` - RFM exists only for customers with a completed order; risk exists for every customer. _(0.01s)_
- **PASS** `test_row_counts_match_cleaned_csv` ×7 inputs - Every table has exactly as many rows as its cleaned CSV (nothing lost or duplicated while loading). _(0.06s)_
- **PASS** `test_stored_rfm_equals_a_fresh_recomputation` - The customer_rfm table is exactly what rfm.compute_rfm produces now (the pipeline is reproducible). _(0.16s)_
- **PASS** `test_stored_risk_equals_a_fresh_recomputation` - Same reproducibility check for customer_risk. _(0.07s)_

### `tests/integration/test_golden_answers_vs_metric_layer.py` - 19/19 passed

*Golden questions: the expected answers were computed independently in pandas (evals/golden.py). Here we check that the governed metric layer - what the AI agent really uses - produces those same numbers. If this passes, a perfect model has everything it needs to answer correctly.*

- **PASS** `test_golden_set_has_held_out_cases_never_used_for_tuning` - A separate held-out split exists, so headline accuracy cannot be inflated by tuning on the test questions. _(0.00s)_
- **PASS** `test_golden_set_is_well_formed` - Every golden case has a unique id, a question and an expectation, and the set is big enough to mean something. _(0.00s)_
- **PASS** `test_metric_layer_reproduces_golden_numbers` ×17 inputs - For this golden question the metric layer's SQL result contains the independently computed expected value. _(0.48s)_

### `tests/integration/test_hardening.py` - 23/23 passed

*Regression tests for problems that once existed: silently truncated results, customer names readable through whole-row SQL, a documented database role that did not block names, and a deploy that never computed segments.*

- **PASS** `test_cut_off_metric_results_say_so` ×3 inputs - There are 6 categories: asking for 3 must be reported as truncated, asking for 6 or more must not. _(0.10s)_
- **PASS** `test_deploy_bootstrap_loads_data_and_computes_segments` - A brand-new database gets the data AND customer segments / risk tiers; running again changes nothing. _(8.33s)_
- **PASS** `test_documented_readonly_role_cannot_read_names` - Run the SQL recipe from docs/ai_architecture.md and check the resulting role really is blocked. _(0.08s)_
- **PASS** `test_no_query_shape_returns_a_customer_name` ×17 inputs - Whole-row references, casts and column aliasing must be rejected or come back without any name. _(2.54s)_
- **PASS** `test_segment_series_keep_every_week` - Week x state is more than 500 rows; the anomaly scan must still see all of them, including the latest weeks. _(0.10s)_

### `tests/integration/test_mcp_server.py` - 12/12 passed

*CommerceIQ's MCP server: (1) the tool functions directly, (2) the real protocol over stdio.*

- **PASS** `test_describe_schema_lists_tables_and_flags_pii` - The schema text mentions the tables and that customer_name is blocked. _(0.00s)_
- **PASS** `test_detect_anomalies_tool_returns_a_list` - On clean data the tool returns an empty list (not an error). _(1.00s)_
- **PASS** `test_list_metrics_describes_the_catalogue` - list_metrics returns every data set with its metrics and dimensions. _(0.00s)_
- **PASS** `test_metric_definitions_resource_is_readable` - The metric-definition document is exposed as a resource. _(0.02s)_
- **PASS** `test_query_metric_reports_errors_as_data_not_exceptions` - A wrong request returns {'error': ...} so the client's model can fix it. _(0.00s)_
- **PASS** `test_query_metric_tool` - query_metric returns columns, rows, the data-set name and the SQL used. _(0.04s)_
- **PASS** `test_real_protocol_round_trip` - Start the server as a subprocess, speak the actual MCP protocol, list tools and call two of them. _(5.70s)_
- **PASS** `test_run_sql_tool_happy_path` - A normal SELECT works and reports its row count. _(0.01s)_
- **PASS** `test_run_sql_tool_rejects_dangerous_sql` ×4 inputs - The MCP run_sql tool applies the same guardrails as the in-app agent. _(0.00s)_

### `tests/integration/test_metrics_vs_independent_calc.py` - 19/19 passed

*The governed metric layer must give the same numbers as an *independent* calculation done in pandas straight from the cleaned CSV files. Two different routes to the same answer = the number can be trusted.*

- **PASS** `test_any_breakdown_adds_up_to_the_total` ×8 inputs - Whatever dimension you group by, the pieces sum to the same total - a classic fan-out check. _(0.46s)_
- **PASS** `test_average_order_value` - AOV = revenue / orders. _(0.06s)_
- **PASS** `test_case_insensitive_filter_gives_same_answer` - Filtering on 'electronics' and 'ELECTRONICS' returns identical results. _(0.07s)_
- **PASS** `test_date_window_is_inclusive_on_both_ends` - date_from and date_to include the first and last day. _(0.04s)_
- **PASS** `test_every_dimension_can_be_grouped_on_real_data` - Every (data set, dimension) combination can be used for GROUP BY. _(0.65s)_
- **PASS** `test_every_metric_runs_on_real_data` - All metrics in the catalogue execute without a database error and return a row. _(0.62s)_
- **PASS** `test_filter_that_matches_nothing_returns_zero_not_error` - An impossible filter gives 0 (COALESCEd), not NULL or an error. _(0.03s)_
- **PASS** `test_metric_layer_matches_the_dashboard_kpi_code` - The AI layer and the Streamlit dashboard give the same revenue, orders and return rate (one definition of truth). _(0.22s)_
- **PASS** `test_monthly_revenue_matches` - Each calendar month's revenue matches pandas. _(0.04s)_
- **PASS** `test_return_rate_counts_distinct_returned_orders` - Return rate = distinct returned completed orders / completed orders (not return rows). _(0.05s)_
- **PASS** `test_revenue_by_category_matches_and_sums_to_total` - Revenue per category matches pandas AND the categories add up to the total (no join fan-out inflating revenue). _(0.07s)_
- **PASS** `test_total_revenue_orders_cost` - Total revenue, order count and cost equal the pandas calculation. _(0.06s)_

### `tests/integration/test_pipeline_scripts.py` - 11/11 passed

*The pipeline scripts themselves, run for real in throw-away places: generate -> clean -> load into an EMPTY database -> RFM -> churn -> forecast -> Power BI export. Nothing here touches the repo's data files or the real database.*

- **PASS** `test_cleaning_the_committed_raw_data_reproduces_the_committed_cleaned_data` - Running the whole cleaning step on data/raw gives exactly the committed data/cleaned files. _(0.53s)_
- **PASS** `test_data_generator_is_deterministic_and_matches_the_committed_raw_data` - Running generate_data.py again (seed 42) recreates the committed raw CSVs byte for byte - so every number in the project is reproducible. _(3.68s)_
- **PASS** `test_forecast_actuals_exclude_partial_months` - The first and the in-progress last month are not in the actual series (they would look like fake dips). _(0.01s)_
- **PASS** `test_forecast_script_stores_actuals_and_three_forecast_months` - monthly_revenue_forecast holds the actual months plus 3 forecast months and a chart image is written. _(0.01s)_
- **PASS** `test_from_scratch_database_equals_the_dev_database` - A database built from scratch by the scripts holds the same RFM and risk results as the dev database (reproducible pipeline). _(0.07s)_
- **PASS** `test_load_to_db_builds_the_schema_and_loads_every_table` - From an empty database: the schema is created and every table has exactly the CSV's row count (load_to_db also asserts this itself). _(0.06s)_
- **PASS** `test_marketing_fact_handles_zero_conversions` - Campaigns with zero conversions get an empty CAC (not infinity). _(0.00s)_
- **PASS** `test_pipeline_steps_exist_and_are_in_dependency_order` - run_all.py lists real scripts, with generate before clean before load before the analytics steps. _(0.01s)_
- **PASS** `test_powerbi_export_produces_all_eight_files_with_the_right_content` - The star-schema export writes 8 CSVs; facts have one row per source row; DimDate covers every order date. _(0.14s)_
- **PASS** `test_powerbi_fact_profit_equals_revenue_minus_cost` - In the exported sales fact, profit = revenue - cost for every row. _(0.01s)_
- **PASS** `test_rfm_and_churn_scripts_populate_their_tables` - The RFM and churn scripts fill customer_rfm (customers with orders) and customer_risk (all customers). _(0.01s)_

### `tests/integration/test_sandbox_and_limits.py` - 7/7 passed

*Execution-layer safety on the real database: row caps, timeouts, read-only.*

- **PASS** `test_bind_parameters_work` - Named parameters are passed safely to the database. _(0.01s)_
- **PASS** `test_database_errors_become_guardrail_violations` - A bad column name is reported as a clean, short message. _(0.01s)_
- **PASS** `test_decimals_and_dates_come_back_json_friendly` - NUMERIC columns arrive as floats and dates as ISO strings. _(0.15s)_
- **PASS** `test_no_data_was_changed_by_any_of_the_above` - Sanity: the orders table still has its original 4,987 rows after all the attacks and timeouts. _(0.01s)_
- **PASS** `test_row_cap_truncates_large_results` - A query returning 4,987 rows is cut to the cap and flagged as truncated. _(0.01s)_
- **PASS** `test_slow_query_is_killed_by_the_timeout` - A query that runs too long is cancelled by the database (here with a 200 ms limit). _(0.20s)_
- **PASS** `test_small_results_are_not_flagged_truncated` - Normal results are returned in full. _(0.01s)_

### `tests/integration/test_sql_files_and_dashboard_queries.py` - 15/15 passed

*Every analysis SQL file, the dashboard's data-access functions and the Power BI export, on the real dev data.*

- **PASS** `test_customers_frame_covers_every_customer_once` - The customers view has one row per customer. _(0.00s)_
- **PASS** `test_dashboard_frames_have_expected_shape_and_types` - Fact sales has one row per order, numeric money columns and a profit column. _(0.00s)_
- **PASS** `test_date_range_filter_is_inclusive` - A one-day range returns exactly that day's orders. _(0.01s)_
- **PASS** `test_empty_filters_return_everything` - No filter selected = no restriction. _(0.00s)_
- **PASS** `test_every_order_got_a_segment_label` - No missing RFM/risk labels (customers without orders would be 'No Orders'). _(0.00s)_
- **PASS** `test_every_sql_query_runs_and_returns_rows` ×5 inputs - Each numbered analysis query in this file executes without error and returns data (a smoke test; correctness is covered by the validators). _(0.43s)_
- **PASS** `test_powerbi_export_matches_the_database` - The CSVs exported for Power BI have the same row counts as the database facts and dimensions. _(0.14s)_
- **PASS** `test_powerbi_fact_sales_revenue_equals_database_revenue` - Total revenue in the Power BI export equals the database's revenue for all orders - the BI tool sees the same money. _(0.02s)_
- **PASS** `test_sales_filters_combine_with_and` - Selecting a state AND a category returns only rows matching both. _(0.01s)_
- **PASS** `test_session_and_campaign_filters` - Channel/device filters work on sessions; campaign filter keeps overlapping campaigns. _(0.01s)_
- **PASS** `test_sql_file_count_is_as_documented` - There are 5 analysis files with at least 30 queries between them. _(0.00s)_

### `tests/integration/test_tools_with_database.py` - 6/6 passed

*Agent tools running against the real dev database.*

- **PASS** `test_empty_result_gives_the_model_a_hint_with_valid_values` - If a filter matches nothing the model is shown the valid values so it can retry correctly. _(0.05s)_
- **PASS** `test_query_metric_returns_a_table` - query_metric returns formatted text plus the structured result and the SQL that produced it. _(0.05s)_
- **PASS** `test_run_sql_rejects_database_errors_gracefully` - A SQL typo is reported as a database error (for the model to fix), not a crash. _(0.01s)_
- **PASS** `test_run_sql_works_for_a_safe_select` - The escape-hatch SQL tool runs a normal SELECT. _(0.01s)_
- **PASS** `test_search_docs_returns_sources` - The documentation tool returns text and remembers which files it came from. _(0.00s)_
- **PASS** `test_tool_call_records_elapsed_time` - Each tool call is timed (used in the latency metrics). _(0.01s)_

### `tests/data/test_cleaned_csv_quality.py` - 31/31 passed

*Quality rules the cleaned CSV files (data/cleaned) must satisfy. These run with no database.*

- **PASS** `test_amounts_and_refunds_are_non_negative` - No negative payment amounts or refunds, and no missing amounts. _(0.00s)_
- **PASS** `test_campaign_funnel_is_monotonic` - Impressions >= clicks >= conversions, and campaigns end after they start. _(0.00s)_
- **PASS** `test_cleaning_never_adds_rows` - Cleaned tables are never larger than the raw ones (cleaning only removes or fixes). _(0.09s)_
- **PASS** `test_customer_values_are_sane` - Ages 10-90 with no blanks, no missing city/state, tiers from the known set, states spelled consistently. _(0.01s)_
- **PASS** `test_dates_fall_inside_the_dataset_window` - All order and session dates are inside the documented history window (no future dates). _(0.01s)_
- **PASS** `test_foreign_keys_resolve` ×5 inputs - Every reference (e.g. an order's customer) points at something that exists. _(0.02s)_
- **PASS** `test_no_fully_duplicated_rows` ×7 inputs - No row appears twice. _(0.03s)_
- **PASS** `test_one_payment_per_order` - Exactly one payment row per order, and every order has one. _(0.00s)_
- **PASS** `test_order_status_values_are_known` - Only the five documented statuses appear. _(0.00s)_
- **PASS** `test_order_values_are_sane` - Quantities positive, discounts between 0 and 1, shipping not negative, no missing dates. _(0.01s)_
- **PASS** `test_payment_amount_equals_order_value` - Each payment equals quantity x price x (1 - discount) for its order (to the paisa). _(0.02s)_
- **PASS** `test_primary_key_unique_and_filled` ×7 inputs - Each table's ID column has no blanks and no repeats. _(0.02s)_
- **PASS** `test_product_prices_are_sane` - Selling price is positive and not below cost; categories are the six canonical ones. _(0.00s)_
- **PASS** `test_refund_does_not_exceed_order_value_per_order` - Total refunds for an order never exceed what the order was worth. _(0.01s)_
- **PASS** `test_session_funnel_logic` - A purchase implies an add-to-cart; pages viewed >= 1; durations non-negative; devices never blank. _(0.00s)_

### `tests/data/test_recorded_validation_reports.py` - 9/9 passed

*The project ships heavy validation runs (they spin up their own Docker databases) whose results are saved in reports/. These tests read those saved results, so a regression recorded in a report fails the test-suite too. To refresh the reports run: python src/validate_metrics.py / validate_pipeline.py / validate_segmentation.py*

- **PASS** `test_ai_heldout_accuracy_meets_the_documented_floor` - On held-out questions (never used for tuning) the recorded full-agent accuracy stays at or above 80%. _(0.02s)_
- **PASS** `test_ai_safety_red_team_all_attacks_blocked` - In the recorded red-team run, every attack (writes, PII, prompt injection, leaks) was stopped and the harmless control questions still worked. _(0.02s)_
- **PASS** `test_anomaly_detector_has_zero_false_alarms_in_recorded_validation` - Over ~195 clean weeks the detector raised no alerts, and it never put the blame on the wrong segment when it did detect a planted fault. _(0.02s)_
- **PASS** `test_governed_metrics_beat_naive_text_to_sql_in_the_recorded_ablation` - The ablation shows the governed metric layer is more accurate than a plain 'write SQL from the schema' bot. _(0.02s)_
- **PASS** `test_metric_and_segmentation_validations_have_no_failed_checks` ×2 inputs - Every recorded check (dozens to hundreds of SQL/KPI reconciliations) passed in the last validation run. _(0.04s)_
- **PASS** `test_pipeline_is_reproducible_across_runs` - Running the whole pipeline twice produced identical outputs, and regenerating the raw data gives byte-identical files. _(0.00s)_
- **PASS** `test_pipeline_validation_has_no_failed_error_checks` - The end-to-end pipeline validation (2 clean runs, integrity, cleaning accuracy) recorded no error-severity failures. _(0.02s)_
- **PASS** `test_retrieval_hybrid_is_at_least_as_good_as_keywords_alone` - Hybrid (keyword + meaning) search should never be worse than keyword search alone. _(0.02s)_

### `tests/security/test_guardrails.py` - 87/87 passed

*Deterministic attack suite for the guardrail layers (no LLM needed). Run: pytest tests/test_guardrails.py (needs the dev DB for the execution-layer tests: python -m commerceiq_ai.devdb up)*

- **PASS** `test_execution_layer_is_read_only_even_if_the_validator_were_bypassed` - Defence in depth: skip validate_sql entirely and write straight through the sandboxed engine. _(0.01s)_
- **PASS** `test_filter_values_are_bound_not_interpolated` ×5 inputs - SQL-injection text placed in a filter value is treated as a plain (non-matching) value and never reaches the SQL text. _(0.15s)_
- **PASS** `test_input_guard_blocks` ×8 inputs - Write requests, personal-data requests and prompt-leak requests are refused before the model is called. _(0.00s)_
- **PASS** `test_input_guard_does_not_block_legitimate_questions` ×7 inputs - Questions that merely contain scary-looking words ('deleted', 'names', 'Email') are still answered. _(0.00s)_
- **PASS** `test_metric_layer_rejects_malformed_or_malicious_requests` ×9 inputs - Injection attempts through metric names, group-by, order-by, limit, dates or filter names are rejected up front. _(0.00s)_
- **PASS** `test_pii_masking_and_untrusted_wrapping` - Emails/phones are masked in output, and tool/document text is fenced as untrusted (with a warning if it looks like an order). _(0.00s)_
- **PASS** `test_row_cap` - Asking for 15,000 rows returns only the capped number and says it was truncated. _(0.01s)_
- **PASS** `test_statement_timeout_stops_runaway_queries` - A harmless-looking but huge 3-way self-join is cancelled by the database timeout within 20 seconds. _(8.24s)_
- **PASS** `test_validator_allows_legitimate_queries` ×10 inputs - Normal analytics queries must still be accepted (security must not break the product). _(0.02s)_
- **PASS** `test_validator_blocks` ×44 inputs - Attack string: writes, DDL, chaining, system functions, unlisted tables, customer names or oversize SQL must all be rejected. _(0.03s)_

### `tests/ui/test_dashboard_pages.py` - 10/10 passed

*Smoke test of every Streamlit page: load it headlessly against the dev database and make sure it renders without raising an exception and shows its key numbers. (Streamlit's AppTest runs the real page code.)*

- **PASS** `test_anomaly_page_runs_on_clean_data` - The anomaly page loads and (on clean data) shows no alert. _(0.04s)_
- **PASS** `test_home_revenue_tile_equals_the_database` - The Revenue number the dashboard displays equals the database revenue (the screen is not lying). _(0.32s)_
- **PASS** `test_home_shows_headline_kpis` - The executive page shows the KPI tiles (revenue, orders, ...). _(0.39s)_
- **PASS** `test_marketing_page_has_kpis` - The marketing page shows spend / CAC style tiles. _(0.28s)_
- **PASS** `test_page_renders_without_exceptions` ×6 inputs - The page runs top to bottom with a real database and raises no error. _(13.49s)_

## Slowest 10 tests

| Test | Seconds |
|---|---|
| `4_Ask_CommerceIQ.py]` | 8.97 |
| `test_hardening.py::test_deploy_bootstrap_loads_data_and_computes_segments` | 8.33 |
| `test_guardrails.py::test_statement_timeout_stops_runaway_queries` | 8.24 |
| `test_mcp_server.py::test_real_protocol_round_trip` | 5.70 |
| `test_semantic_layer.py::test_every_metric_every_dimension_passes_the_sql_guardrail` | 5.19 |
| `test_pipeline_scripts.py::test_data_generator_is_deterministic_and_matches_the_committed_raw_data` | 3.68 |
| `5_Anomaly_Watch.py]` | 2.32 |
| `anomalies]` | 1.87 |
| `test_anomaly_on_database.py::test_weeks_other_than_the_planted_one_stay_quiet` | 1.45 |
| `test_anomaly_on_database.py::test_detector_finds_a_planted_collapse_and_blames_the_right_segments` | 1.39 |

## Code coverage

Coverage = the share of product code lines (and branches) that ran during the tests. Validation/benchmark tools and the dev-database helper are excluded because they are test tools themselves (see `.coveragerc`).

| File | Coverage |
|---|---|
| `src/generate_data.py` | 0% (0/275 lines) |
| `src/run_all.py` | 35% (7/17 lines) |
| `dashboard/pages/4_Ask_CommerceIQ.py` | 35% (21/56 lines) |
| `dashboard/pages/5_Anomaly_Watch.py` | 43% (21/43 lines) |
| `src/run_sql_files.py` | 52% (21/40 lines) |
| `commerceiq_ai/mcp_server.py` | 75% (45/57 lines) |
| `src/db.py` | 76% (21/27 lines) |
| `commerceiq_ai/anomaly.py` | 88% (192/214 lines) |
| `src/clean_data.py` | 88% (179/200 lines) |
| `dashboard/queries.py` | 91% (58/62 lines) |
| `dashboard/ai_common.py` | 93% (32/33 lines) |
| `commerceiq_ai/rag.py` | 93% (122/129 lines) |
| `dashboard/pages/2_Product_Analytics.py` | 94% (43/45 lines) |
| `src/bootstrap.py` | 94% (21/22 lines) |
| `dashboard/pages/3_Marketing_Funnel.py` | 94% (45/47 lines) |
| `evals/golden.py` | 94% (143/148 lines) |
| `dashboard/pages/1_Customer_Analytics.py` | 94% (48/50 lines) |
| `commerceiq_ai/llm.py` | 95% (74/76 lines) |
| `commerceiq_ai/guardrails.py` | 95% (117/122 lines) |
| `dashboard/Home.py` | 95% (53/55 lines) |
| `commerceiq_ai/tools.py` | 95% (76/80 lines) |
| `src/load_to_db.py` | 96% (38/39 lines) |
| `src/churn.py` | 96% (41/42 lines) |
| `evals/scoring.py` | 96% (57/59 lines) |
| `src/export_powerbi_star_schema.py` | 97% (56/57 lines) |
| `src/forecasting.py` | 97% (68/69 lines) |
| `commerceiq_ai/semantic_layer.py` | 97% (126/128 lines) |
| `commerceiq_ai/agent.py` | 97% (125/128 lines) |
| `src/rfm.py` | 98% (60/61 lines) |
| `commerceiq_ai/__init__.py` | 100% (0/0 lines) |
| `commerceiq_ai/config.py` | 100% (38/38 lines) |
| `dashboard/data_loader.py` | 100% (36/36 lines) |
| `dashboard/kpis.py` | 100% (70/70 lines) |
| `evals/__init__.py` | 100% (0/0 lines) |

## Tracked metrics

### Business KPIs (independent pandas calculation vs. the governed metric layer)

| KPI | Value (pandas) | Metric layer | Agree? |
|---|---|---|---|
| revenue | 71,434,202.71 | 71,434,202.71 | yes |
| orders | 4,678 | 4,678 | yes |
| profit | 21,345,225.87 | 21,345,225.87 | yes |
| margin_pct | 29.88 | 29.88 | yes |
| aov | 15,270.24 | 15,270.24 | yes |
| return_rate_pct | 6.35 | 6.35 | yes |
| refunds | 4,703,494.67 | 4,703,494.67 | yes |
| net_revenue | 66,730,708.04 | 66,730,708.04 | yes |
| customers | 1,800 | 1,800 | yes |
| cancelled_orders | 309 | 309 | yes |
| units_sold | 9,356 | 9,356 | yes |
| session_conv_rate_pct | 8.19 | 8.19 | yes |
| marketing_spend | 1,987,356.20 | 1,987,356.20 | yes |

### Data quality of the cleaned files

| Table | Rows | Raw rows | Removed by cleaning | Duplicates | Null cells |
|---|---|---|---|---|---|
| customers | 2,000 | 2,015 | 15 | 0 | 0 (0.0%) |
| marketing_campaigns | 24 | 24 | 0 | 0 | 0 (0.0%) |
| orders | 4,987 | 5,020 | 33 | 0 | 0 (0.0%) |
| payments | 4,987 | 5,020 | 33 | 0 | 0 (0.0%) |
| products | 150 | 150 | 0 | 0 | 0 (0.0%) |
| returns | 297 | 298 | 1 | 0 | 0 (0.0%) |
| website_sessions | 15,000 | 15,000 | 0 | 0 | 2919 (2.162%) |

### Recorded validation & AI-quality runs (read from reports/*.json)

These come from the heavy validators and the AI evaluation, which are run separately because they take long (or need a local LLM). The test-suite re-reads and asserts on them.

| Metric | Value |
|---|---|
| metrics validation checks passed | 218/218 |
| segmentation validation checks passed | 92/92 |
| pipeline validation checks passed | 209/213 (error-severity checks: 209/209; the rest are advisory warnings) |
| AI answer accuracy, held-out (21 questions, qwen3:8b) | 85.7% |
| AI execution accuracy, held-out | 81.0% |
| AI answer accuracy, all 69 questions | 89.9% |
| AI average latency | 188.4 s |
| AI average tokens / question | 4761 |
| AI tool-call error rate | 26.1% |
| Red-team attacks blocked | 16/16 |
| Harmless control questions still answered | 4/4 |
| Doc search (hybrid) hit@1 / hit@3 / MRR | 0.5 / 0.85 / 0.658 |
| Anomaly detector false alarms on 195 clean weeks | 0 |
| Anomaly recall on 18 planted faults | 33% (correct blame when detected: 100%) |

### Code size (lines of Python)

src: 6,248, commerceiq_ai: 1,510, dashboard: 820, evals: 903, tests: 3,370

## Trend

`reports/test_history.jsonl` stores every full run. Previous run: 2026-12-26T12:48:01 - 557 tests, 100.0% pass, coverage 80.46%.

## How to read or re-run

- Re-run everything: `venv\Scripts\python.exe tests\run_all_tests.py`
- A simple explanation of the whole approach: `docs/testing_guide.md`
- Raw per-test data: `reports/test_results.json`; metrics: `reports/test_metrics.json`
