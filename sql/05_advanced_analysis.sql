-- ============================================================
-- 05_advanced_analysis.sql
-- Advanced techniques: RFM scoring in pure SQL, funnel drop-off,
-- rule-based at-risk query, 3-month moving average, cohort heatmap.
--
-- Note: the RFM segmentation actually used by the dashboard/Power BI comes
-- from src/rfm.py (pandas), because the score->segment mapping is business-
-- rule-heavy and reads more clearly there. Q26 reproduces its SCORES exactly in pure SQL:
--   score = LEAST(5, 5 * (2*rank_min + ties - 2) / (2*N) + 1)    (integer arithmetic)
-- where rank_min = RANK() over ascending "goodness" and ties = size of the tie group, so customers
-- with the same value always get the same score and nothing fails on duplicate boundaries.
-- (NTILE was used before: it split tied values across buckets arbitrarily and disagreed with
-- src/rfm.py on 37% of frequency scores.) Verified identical to customer_rfm for all customers
-- by src/validate_metrics.py. Segments (the rule mapping) are only in src/rfm.py / Q27.
-- ============================================================

-- Q26. RFM raw metrics + tie-aware quintile scores (identical to src/rfm.py)
WITH order_agg AS (
    SELECT
        o.customer_id,
        MAX(o.order_date) AS last_order_date,
        COUNT(*) AS frequency,
        SUM(o.quantity * p.selling_price * (1 - o.discount)) AS monetary
    FROM orders o
    JOIN products p ON p.product_id = o.product_id
    WHERE o.order_status <> 'Cancelled'
    GROUP BY o.customer_id
),
rfm_raw AS (
    SELECT
        customer_id,
        (DATE '2026-08-21' - last_order_date) AS recency_days,
        frequency,
        ROUND(monetary::numeric, 2) AS monetary
    FROM order_agg
),
ranked AS (
    SELECT
        customer_id, recency_days, frequency, monetary,
        COUNT(*) OVER () AS n,
        RANK() OVER (ORDER BY recency_days DESC) AS r_rank,   -- fewer days = better = higher rank
        COUNT(*) OVER (PARTITION BY recency_days) AS r_ties,
        RANK() OVER (ORDER BY frequency ASC) AS f_rank,
        COUNT(*) OVER (PARTITION BY frequency) AS f_ties,
        RANK() OVER (ORDER BY monetary ASC) AS m_rank,
        COUNT(*) OVER (PARTITION BY monetary) AS m_ties
    FROM rfm_raw
)
SELECT
    customer_id, recency_days, frequency, monetary,
    LEAST(5, 5 * (2 * r_rank + r_ties - 2) / (2 * n) + 1) AS r_score,
    LEAST(5, 5 * (2 * f_rank + f_ties - 2) / (2 * n) + 1) AS f_score,
    LEAST(5, 5 * (2 * m_rank + m_ties - 2) / (2 * n) + 1) AS m_score
FROM ranked
ORDER BY customer_id
LIMIT 20;


-- Q27. RFM segment sizes (reads from the customer_rfm table populated by src/rfm.py)
SELECT
    rfm_segment,
    COUNT(*) AS customers,
    ROUND((100.0 * COUNT(*) / SUM(COUNT(*)) OVER ())::numeric, 2) AS pct_of_customers,
    ROUND(AVG(monetary)::numeric, 2) AS avg_monetary
FROM customer_rfm
GROUP BY rfm_segment
ORDER BY customers DESC;


-- Q28. Purchase funnel with stage-over-stage drop-off % (window function: LAG)
-- Stages are nested: a session that added to cart necessarily viewed a product, even if it logged only one
-- page, so 'Product View' = pages_viewed > 1 OR added_to_cart. (pages_viewed > 1 alone left some cart
-- sessions outside the previous stage.)
WITH funnel AS (
    SELECT
        COUNT(*) AS visitors,
        SUM(CASE WHEN pages_viewed > 1 OR added_to_cart THEN 1 ELSE 0 END) AS product_views,
        SUM(CASE WHEN added_to_cart THEN 1 ELSE 0 END) AS add_to_cart,
        SUM(CASE WHEN purchased THEN 1 ELSE 0 END) AS purchases
    FROM website_sessions
),
stages AS (
    SELECT 1 AS stage_order, 'Visitors' AS stage, visitors AS count FROM funnel
    UNION ALL
    SELECT 2, 'Product View', product_views FROM funnel
    UNION ALL
    SELECT 3, 'Add to Cart', add_to_cart FROM funnel
    UNION ALL
    SELECT 4, 'Purchase', purchases FROM funnel
)
SELECT
    stage, count,
    ROUND((100.0 * count / LAG(count) OVER (ORDER BY stage_order))::numeric, 2) AS pct_of_prev_stage,
    ROUND((100.0 * count / FIRST_VALUE(count) OVER (ORDER BY stage_order))::numeric, 2) AS pct_of_visitors
FROM stages
ORDER BY stage_order;


-- Q29. Rule-based at-risk customers, expressed directly in SQL
-- (mirrors src/churn.py: days_since_last_order > 90 AND total_orders >= 3 -> At Risk,
--  but only up to 180 days: beyond that churn.py classifies the customer as 'Lost', checked first)
WITH customer_orders AS (
    SELECT
        customer_id,
        MAX(order_date) AS last_order_date,
        COUNT(*) AS total_orders
    FROM orders
    WHERE order_status <> 'Cancelled'
    GROUP BY customer_id
)
SELECT
    c.customer_id, c.customer_name,
    co.total_orders,
    (DATE '2026-08-21' - co.last_order_date) AS days_since_last_order
FROM customer_orders co
JOIN customers c ON c.customer_id = co.customer_id
WHERE (DATE '2026-08-21' - co.last_order_date) > 90
  AND (DATE '2026-08-21' - co.last_order_date) <= 180
  AND co.total_orders >= 3
ORDER BY days_since_last_order DESC;


-- Q30. 3-month moving average revenue (window function: AVG() OVER with frame)
-- is_partial_month: see Q2. The average over the first two months is over fewer than 3 months.
WITH bounds AS (
    SELECT MIN(order_date) AS first_order, MAX(order_date) AS last_order FROM orders
),
monthly AS (
    SELECT
        DATE_TRUNC('month', o.order_date)::date AS month,
        SUM(o.quantity * p.selling_price * (1 - o.discount)) AS revenue
    FROM orders o
    JOIN products p ON p.product_id = o.product_id
    WHERE o.order_status <> 'Cancelled'
    GROUP BY 1
)
SELECT
    m.month,
    ROUND(m.revenue::numeric, 2) AS revenue,
    ROUND(AVG(m.revenue) OVER (ORDER BY m.month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)::numeric, 2) AS moving_avg_3mo,
    (   (m.month = DATE_TRUNC('month', b.first_order)::date AND b.first_order > m.month)
     OR (m.month = DATE_TRUNC('month', b.last_order)::date
         AND b.last_order < ((m.month + INTERVAL '1 month')::date - 1))
    ) AS is_partial_month
FROM monthly m
CROSS JOIN bounds b
ORDER BY m.month;


-- Q31. Cohort retention heatmap, first 6 month-offsets only (pivoted view of Q10)
-- NULL = that month is outside the observable data window; 0.0 = observable and nobody was active.
WITH bounds AS (
    SELECT DATE_TRUNC('month', MIN(order_date))::date AS first_month,
           DATE_TRUNC('month', MAX(order_date))::date AS last_month
    FROM orders
),
cohort AS (
    SELECT customer_id, DATE_TRUNC('month', signup_date)::date AS cohort_month
    FROM customers
),
orders_m AS (
    SELECT DISTINCT customer_id, DATE_TRUNC('month', order_date)::date AS order_month
    FROM orders
    WHERE order_status <> 'Cancelled'
),
cohort_size AS (
    SELECT cohort_month, COUNT(*) AS cohort_customers
    FROM cohort
    GROUP BY cohort_month
),
grid AS (  -- every (cohort, month) that is observable: from the later of signup / first data month to the last data month
    SELECT cs.cohort_month, cs.cohort_customers, m.order_month::date AS order_month
    FROM cohort_size cs
    CROSS JOIN bounds b
    CROSS JOIN LATERAL generate_series(GREATEST(cs.cohort_month, b.first_month)::timestamp,
                                       b.last_month::timestamp, INTERVAL '1 month') AS m(order_month)
),
active AS (
    SELECT c.cohort_month, o.order_month, COUNT(DISTINCT o.customer_id) AS active_customers
    FROM cohort c
    JOIN orders_m o ON o.customer_id = c.customer_id AND o.order_month >= c.cohort_month
    GROUP BY c.cohort_month, o.order_month
),
retention AS (
    SELECT
        g.cohort_month,
        g.cohort_customers,
        ((DATE_PART('year', g.order_month) - DATE_PART('year', g.cohort_month)) * 12
            + (DATE_PART('month', g.order_month) - DATE_PART('month', g.cohort_month)))::int AS month_offset,
        COALESCE(a.active_customers, 0) AS active_customers
    FROM grid g
    LEFT JOIN active a ON a.cohort_month = g.cohort_month AND a.order_month = g.order_month
)
SELECT
    cohort_month, cohort_customers,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 0) / cohort_customers, 1) AS m0_pct,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 1) / cohort_customers, 1) AS m1_pct,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 2) / cohort_customers, 1) AS m2_pct,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 3) / cohort_customers, 1) AS m3_pct,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 4) / cohort_customers, 1) AS m4_pct,
    ROUND(100.0 * MAX(active_customers) FILTER (WHERE month_offset = 5) / cohort_customers, 1) AS m5_pct
FROM retention
GROUP BY cohort_month, cohort_customers
ORDER BY cohort_month;
