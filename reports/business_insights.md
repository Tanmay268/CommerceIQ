# CommerceIQ — Business Insights & Recommendations

_Generated 2026-10-17 by `src/generate_insights.py` directly from the loaded database — every figure below is computed from the actual dataset, not written by hand. Each finding lists its evidence (source tables, the exact SQL, the rows returned and the decision rule); a recommendation appears only when the evidence supports it._

---

## Finding 1 — Category revenue vs. margin

**Electronics** generates the highest revenue (₹54,036,431), but **Sports** has the lowest margin of the 4 categories with at least 5% of revenue (26.8% vs 29.9% blended; 6.0% of revenue).

**Recommendation:** Review discounting depth and supplier cost for Sports before scaling its marketing spend further.

<details><summary>Evidence (F1): orders, products</summary>

**Decision rule:** candidates = valid categories with >= 5% of revenue; the lowest-margin one must be >= 2 pp below the blended margin; missing/placeholder categories excluded

```sql
SELECT p.category,
       SUM(o.quantity * p.selling_price * (1 - o.discount)) AS revenue,
       SUM(o.quantity * p.unit_cost) AS cost
FROM orders o
JOIN products p ON p.product_id = o.product_id
WHERE o.order_status <> 'Cancelled'
GROUP BY p.category
ORDER BY revenue DESC
```

| category | revenue | cost |
|---|---|---|
| Electronics | 54,036,430.87 | 37,528,051.44 |
| Home | 5,625,363.01 | 4,009,429.68 |
| Sports | 4,254,965.19 | 3,114,813.56 |
| Fashion | 4,015,030.03 | 2,930,460.00 |
| Toys | 2,222,880.90 | 1,599,070.55 |
| Beauty | 1,279,532.70 | 907,151.61 |

</details>

---

## Finding 2 — Retention risk

**10.5%** of customers (211 of 2,000) are classified **At Risk** (more than 90 and up to 180 days since their last order, 3+ completed orders) — high-value customers going quiet.

**Recommendation:** Launch a targeted win-back campaign (e.g. discount code + personalized email) aimed specifically at the At Risk segment before they lapse to Lost (over 180 days).

<details><summary>Evidence (F2): customer_risk</summary>

**Decision rule:** At Risk = more than 90 and up to 180 days since last completed order with >= 3 orders (src/churn.py)

```sql
SELECT risk_tier, COUNT(*) AS n FROM customer_risk GROUP BY risk_tier ORDER BY risk_tier
```

| risk_tier | n |
|---|---|
| Active | 367 |
| At Risk | 211 |
| Lost | 456 |
| Never Purchased | 200 |
| Watch | 766 |

</details>

---

## Finding 3 — Channel efficiency vs. volume

Among paid/owned channels, **Email** converts at 8.38% (2,314 sessions) vs **Google Ads** at 8.29% (3,317 sessions, the highest traffic). The difference is not statistically significant (p = 0.90, threshold 0.013). For context, **Organic** (no spend, so not a budget target) converts at 8.82%.

**No recommendation.** Difference between email and google ads is within noise.

<details><summary>Evidence (F3): website_sessions, marketing_campaigns</summary>

**Decision rule:** eligible = known channel with spend > 0 and >= 100 sessions; recommend only if best vs highest-traffic differ by a two-proportion z-test at Bonferroni-adjusted alpha 0.05

```sql
WITH s AS (
    SELECT channel, COUNT(*) AS sessions, SUM(CASE WHEN purchased THEN 1 ELSE 0 END) AS purchases
    FROM website_sessions GROUP BY channel
), m AS (
    SELECT channel, SUM(spend) AS spend FROM marketing_campaigns GROUP BY channel
)
SELECT s.channel, s.sessions, s.purchases, COALESCE(m.spend, 0) AS spend
FROM s LEFT JOIN m ON m.channel = s.channel
ORDER BY s.sessions DESC
```

| channel | sessions | purchases | spend |
|---|---|---|---|
| Google Ads | 3317 | 275 | 397,043.16 |
| Organic | 2709 | 239 | 0.00 |
| Instagram | 2684 | 203 | 652,566.08 |
| Email | 2314 | 194 | 25,933.34 |
| Facebook | 2221 | 186 | 356,636.69 |
| Affiliate | 1755 | 131 | 555,176.93 |

</details>

---

## Finding 4 — Checkout completion by device

**Desktop** has the lowest cart-to-purchase completion rate (32.0%) vs **Tablet** at 32.4%. The difference is not statistically significant (p = 0.91, threshold 0.017).

**No recommendation.** Completion-rate gap between desktop and tablet is within noise.

<details><summary>Evidence (F4): website_sessions</summary>

**Decision rule:** eligible = known device (not NULL/'Unknown') with >= 50 cart sessions; recommend only if worst vs best differ by a z-test at Bonferroni-adjusted alpha 0.05

```sql
SELECT device, COUNT(*) AS carts, SUM(CASE WHEN purchased THEN 1 ELSE 0 END) AS purchases
FROM website_sessions
WHERE added_to_cart
GROUP BY device
ORDER BY carts DESC
```

| device | carts | purchases |
|---|---|---|
| Mobile | 2396 | 773 |
| Desktop | 1093 | 350 |
| Tablet | 278 | 90 |
| Unknown | 33 | 15 |

</details>
