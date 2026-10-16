# CommerceIQ — Metric Definitions

One definition per metric, used identically by the Streamlit dashboard
(`dashboard/kpis.py`), the SQL queries (`sql/`), and the Power BI measures
(`powerbi/dax_measures.md`). Before `src/validate_metrics.py` existed these were
implicit and **disagreed with each other** in 12 places (see
[`reports/metrics_validation_report.md`](../reports/metrics_validation_report.md) §2);
this page is the contract those checks enforce.

## Ground rules

| Rule | Meaning |
|---|---|
| **Completed order** | any order whose `order_status` is not `Cancelled`. This includes Delivered, Shipped, Pending and Returned. Every sales metric below uses completed orders only. |
| **Gross vs net** | Revenue, Profit and AOV are *gross of returns*: a Returned order still counts at full value. **Net Revenue** subtracts refunds. |
| **Zero denominators** | A ratio whose denominator is zero is *undefined*, not zero: SQL returns `NULL`, the dashboard shows **n/a**. (An empty selection reports 0 for counts, sums and AOV.) |
| **Distinct orders** | An order can have several `returns` (partial refunds) or `payments`. Counts are always of distinct orders, and no revenue figure joins to `returns` or `payments`. |
| **Active customer** | a customer with at least one completed order in view. Customer-level ratios divide by active customers, not by everyone in `customers`. |
| **Dates** | Date filters are inclusive at both ends. Months are calendar months (`DATE_TRUNC('month')`). |

## Sales & profit

| Metric | Definition | Dashboard | SQL | DAX |
|---|---|---|---|---|
| Revenue | Σ `quantity × selling_price × (1 − discount)` over completed orders (shipping excluded) | `executive_kpis.revenue` | Q1–Q6, Q12, Q14 | `[Total Revenue]` |
| Cost | Σ `quantity × unit_cost` | — | Q15 | `[Total Cost]` |
| Profit | Revenue − Cost (before shipping, refunds and fees) | `.profit` | Q15, Q19 | `[Total Profit]` |
| Margin % | Profit ÷ Revenue; undefined if revenue is 0 | `product_kpis.blended_margin` | Q15 | `[Margin %]` |
| Orders | distinct completed `order_id` | `.orders` | Q1, Q5 | `[Total Orders]` |
| AOV | Revenue ÷ Orders | `.aov` | Q4 | `[AOV]` |
| Units sold | Σ `quantity` over completed orders | `product_kpis.units_sold` | Q13, Q19 | — |
| Refunds | Σ `refund_amount` of returns whose order is in view | `.refunds` | — | `[Refunds]` |
| Net Revenue | Revenue − Refunds | `.net_revenue` | — | `[Net Revenue]` |
| Returned orders | distinct orders with ≥ 1 return row | `.returned_orders` | Q17 | `[Returned Orders]` |
| Return rate % | Returned orders ÷ Orders (never return *rows*) | `.return_rate` | Q17 | `[Return Rate %]` |

On the generated data, gross revenue is ₹71.43M, of which ₹4.70M (6.58%) was refunded.
Pending (8.0%) and Shipped (10.4%) orders are inside revenue; they are not yet fulfilled.

## Customers

| Metric | Definition | Dashboard | SQL | DAX |
|---|---|---|---|---|
| Customers | active customers (≥ 1 completed order) | `customer_kpis.customers` | Q7 `customers_with_orders` | `[Total Customers]` |
| Registered customers | every row of `customers`, including those who never ordered | — | Q7 `total_customers` | `[Registered Customers]` |
| Repeat customers | active customers with > 1 distinct completed order | `.repeat_customers` | Q7 | `[Repeat Customers]` |
| Repeat rate % | Repeat ÷ active customers | `.repeat_rate` | Q7 | `[Repeat Purchase Rate %]` |
| CLV (avg) | Revenue ÷ active customers (historical, not predictive) | `.clv` | Q8 | `[Customer Lifetime Value]` |
| RFM segment | `src/rfm.py`: tie-aware 1–5 scores (`min(5, 5·(2·rank_min + ties − 2) // (2N) + 1)`, equal values score equally; recency inverted), mapped to 8 segments incl. *Need Attention*; only customers with orders | `customer_rfm` | Q26 (same formula in SQL, identical scores), Q27 | `DimCustomer[rfm_segment]` |
| Risk tier | `src/churn.py`: Lost > 180 days; else At Risk if > 90 days and ≥ 3 orders; else Active ≤ 30 days; else Watch; Never Purchased | `customer_risk` | Q29 (At Risk only) | `DimCustomer[risk_tier]` |
| Cohort retention | share of a signup-month cohort with a completed order in month *k* after signup; 0 if observable and nobody; absent outside the data window | — | Q10, Q31 | — |

## Marketing & funnel

| Metric | Definition | Dashboard | SQL | DAX |
|---|---|---|---|---|
| Spend, Conversions | Σ over campaigns that overlap the date filter (counted in full, not pro-rated) | `marketing_kpis` | Q20, Q21 | `[Total Spend]` |
| CAC | Spend ÷ Conversions; n/a if no conversions | `.cac` | Q21 | `[CAC]` |
| ROAS (proxy) | Conversions × AOV ÷ Spend; n/a if no spend. A documented proxy: orders carry no campaign id | `.roas` | Q22 | `[ROAS]` |
| CTR % | Clicks ÷ Impressions; n/a if no impressions | `.ctr` | Q20 | `[CTR %]` |
| Session conversion % | Purchased sessions ÷ sessions | `.session_conv_rate` | Q23–Q25 | `[Session Conversion Rate %]` |
| Funnel | Visitors → **Product View (pages > 1 *or* added to cart)** → Add to Cart → Purchase. Each stage is a subset of the one before. | `.funnel` | Q28 | Product Views … |

## Time series

The first and last months of the data are **partial** (the dataset starts on 21 Aug 2025 and
ends on 21 Aug 2026). Q2 and Q30 carry an `is_partial_month` column and the revenue trend has a
caption; `src/forecasting.py` drops both months. Do not read the last month's lower revenue
(−22.9% MoM on this data) as a real decline.

## Known data limitations that affect metrics

- **30.1% of orders are dated before their customer's `signup_date`** (the generator draws
  them independently). Cohort retention ignores activity before the signup month.
- Device `Unknown` (~1% of sessions) is a cleaning placeholder but appears as a segment in Q25 and the
  dashboard filter.
- `Profit` excludes shipping cost, refunds and fees.
