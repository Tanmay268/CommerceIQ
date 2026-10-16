-- ============================================================
-- 01_revenue_analysis.sql
-- Revenue trend, growth, and running-total analytics.
-- ============================================================

-- Q1. Monthly revenue
SELECT
    DATE_TRUNC('month', o.order_date)::date AS month,
    ROUND(SUM(o.quantity * p.selling_price * (1 - o.discount))::numeric, 2) AS revenue,
    COUNT(DISTINCT o.order_id) AS orders
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.order_status <> 'Cancelled'
GROUP BY 1
ORDER BY 1;


-- Q2. Month-over-month revenue growth % (window function: LAG)
-- is_partial_month = TRUE for the first / last month of the data when the data does not cover the
-- whole month (e.g. the dataset starts on the 21st): its revenue, and the MoM % into or out of it,
-- are not comparable with full months. (src/forecasting.py drops these two months for the same reason.)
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
    ROUND(LAG(m.revenue) OVER (ORDER BY m.month)::numeric, 2) AS prev_month_revenue,
    ROUND((
        (m.revenue - LAG(m.revenue) OVER (ORDER BY m.month))
        / NULLIF(LAG(m.revenue) OVER (ORDER BY m.month), 0) * 100
    )::numeric, 2) AS mom_growth_pct,
    (   (m.month = DATE_TRUNC('month', b.first_order)::date AND b.first_order > m.month)
     OR (m.month = DATE_TRUNC('month', b.last_order)::date
         AND b.last_order < ((m.month + INTERVAL '1 month')::date - 1))
    ) AS is_partial_month
FROM monthly m
CROSS JOIN bounds b
ORDER BY m.month;


-- Q3. Cumulative (running total) revenue across the year (window function: SUM() OVER)
WITH monthly AS (
    SELECT
        DATE_TRUNC('month', o.order_date)::date AS month,
        SUM(o.quantity * p.selling_price * (1 - o.discount)) AS revenue
    FROM orders o
    JOIN products p ON p.product_id = o.product_id
    WHERE o.order_status <> 'Cancelled'
    GROUP BY 1
)
SELECT
    month,
    ROUND(revenue::numeric, 2) AS revenue,
    ROUND(SUM(revenue) OVER (ORDER BY month)::numeric, 2) AS running_total_revenue
FROM monthly
ORDER BY month;


-- Q4. Average Order Value (AOV) trend by month
SELECT
    DATE_TRUNC('month', o.order_date)::date AS month,
    ROUND((SUM(o.quantity * p.selling_price * (1 - o.discount)) / COUNT(DISTINCT o.order_id))::numeric, 2) AS aov
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.order_status <> 'Cancelled'
GROUP BY 1
ORDER BY 1;


-- Q5. Revenue by product category
SELECT
    p.category,
    ROUND(SUM(o.quantity * p.selling_price * (1 - o.discount))::numeric, 2) AS revenue,
    COUNT(DISTINCT o.order_id) AS orders,
    ROUND((100.0 * SUM(o.quantity * p.selling_price * (1 - o.discount))
        / SUM(SUM(o.quantity * p.selling_price * (1 - o.discount))) OVER ())::numeric, 2) AS pct_of_total_revenue
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.order_status <> 'Cancelled'
GROUP BY p.category
ORDER BY revenue DESC;


-- Q6. Top 10 states by revenue
SELECT
    c.state,
    ROUND(SUM(o.quantity * p.selling_price * (1 - o.discount))::numeric, 2) AS revenue,
    COUNT(DISTINCT o.customer_id) AS customers
FROM orders o
JOIN products p ON p.product_id = o.product_id
JOIN customers c ON c.customer_id = o.customer_id
WHERE o.order_status <> 'Cancelled'
GROUP BY c.state
ORDER BY revenue DESC
LIMIT 10;
