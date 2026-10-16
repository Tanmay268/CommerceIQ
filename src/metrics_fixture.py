"""
Tiny hand-calculated fixture for validating the SQL queries and dashboard KPIs.

Every EXPECTED value below was worked out BY HAND from the rows in this file
(arithmetic shown in the comments) - none is produced by running the code under
test. src/validate_metrics.py loads these rows into an empty database and
asserts that the real queries / KPI functions reproduce the hand-worked numbers.

Dataset design (each oddity exists to exercise one edge case):
  * 13 orders, 6 customers, 4 products, 4 campaigns, 13 sessions.
  * O5 and O13 are Cancelled            -> must be excluded from every revenue metric.
  * O4 and O8 are Returned; O4 has TWO return rows -> a naive join/count double-counts it.
  * O1 has two payment rows (Failed + Success)      -> a join to payments would double its revenue.
  * C5 never ordered                    -> "customers with no orders".
  * O11 is dated BEFORE its customer (C4) signed up -> cohort handling.
  * Orders land on 31 Jan / 1 Feb / 31 Mar / 1 Apr / 30 Apr -> month-boundary handling.
  * CMP3 (Organic) has zero spend / impressions / clicks / conversions -> zero denominators.
  * S13 has a NULL channel; S9 has device 'Unknown'; several sessions are anonymous.
"""

from datetime import date

ANALYSIS_DATE = date(2026, 8, 21)   # hard-coded in sql/05 (Q26, Q29), src/rfm.py, src/churn.py

PRODUCTS = [  # id, name, category, subcategory, brand, unit_cost, selling_price
    ("P1", "Widget", "Electronics", "Audio", "BrandA", 60.00, 100.00),
    ("P2", "Gadget", "Fashion", "Men's Wear", "BrandB", 120.00, 200.00),
    ("P3", "Gizmo", "Home", "Kitchen", "BrandC", 40.00, 50.00),
    ("P4", "Unsold", "Beauty", "Skincare", "BrandD", 30.00, 80.00),
]

CUSTOMERS = [  # id, name, gender, age, city, state, signup_date, tier
    ("C1", "Asha", "Female", 30, "Kochi", "Kerala", date(2026, 1, 15), "Premium"),
    ("C2", "Ben", "Male", 40, "Kochi", "Kerala", date(2026, 1, 20), "Regular"),
    ("C3", "Chitra", "Female", 25, "Guwahati", "Assam", date(2026, 2, 5), "Regular"),
    ("C4", "Dev", "Male", 35, "Guwahati", "Assam", date(2026, 2, 10), "VIP"),
    ("C5", "Esha", "Female", 28, "Patna", "Bihar", date(2026, 3, 1), "Regular"),      # never orders
    ("C6", "Farid", "Male", 50, "Patna", "Bihar", date(2026, 1, 31), "Premium"),
]

# id, customer, date, product, qty, discount, shipping, payment_method, status
#                                             revenue = qty*price*(1-disc)   cost = qty*unit_cost
ORDERS = [
    ("O1", "C1", date(2026, 1, 31), "P1", 1, 0.00, 10, "UPI", "Delivered"),   # 1*100       = 100   cost  60
    ("O2", "C1", date(2026, 2, 1), "P2", 2, 0.10, 20, "UPI", "Delivered"),    # 2*200*0.9   = 360   cost 240
    ("O3", "C2", date(2026, 1, 20), "P1", 3, 0.00, 5, "COD", "Delivered"),    # 3*100       = 300   cost 180
    ("O4", "C2", date(2026, 3, 15), "P3", 4, 0.20, 0, "UPI", "Returned"),     # 4*50*0.8    = 160   cost 160 (profit 0)
    ("O5", "C3", date(2026, 2, 10), "P2", 1, 0.00, 15, "UPI", "Cancelled"),   # excluded (would be 200)
    ("O6", "C3", date(2026, 3, 31), "P1", 2, 0.05, 0, "UPI", "Delivered"),    # 2*100*0.95  = 190   cost 120
    ("O7", "C4", date(2026, 4, 1), "P3", 1, 0.00, 0, "COD", "Pending"),       # 1*50        = 50    cost  40
    ("O8", "C4", date(2026, 4, 30), "P1", 1, 0.00, 0, "UPI", "Returned"),     # 1*100       = 100   cost  60
    ("O9", "C1", date(2026, 3, 31), "P3", 2, 0.00, 5, "UPI", "Shipped"),      # 2*50        = 100   cost  80
    ("O10", "C6", date(2026, 1, 30), "P2", 1, 0.10, 0, "UPI", "Delivered"),   # 1*200*0.9   = 180   cost 120
    ("O11", "C4", date(2026, 1, 10), "P3", 1, 0.00, 0, "UPI", "Delivered"),   # 1*50 = 50 cost 40 (BEFORE C4's signup)
    ("O12", "C3", date(2026, 2, 20), "P3", 1, 0.00, 0, "UPI", "Delivered"),   # 1*50        = 50    cost  40
    ("O13", "C6", date(2026, 2, 25), "P3", 1, 0.00, 0, "UPI", "Cancelled"),   # excluded (would be 50)
]

RETURNS = [  # id, order, date, reason, refund   (O4 deliberately has TWO rows)
    ("R1", "O4", date(2026, 3, 20), "Defective", 100.00),
    ("R2", "O4", date(2026, 3, 22), "Size Issue", 60.00),
    ("R3", "O8", date(2026, 5, 5), "Defective", 100.00),
]

PAYMENTS = [  # id, order, date, method, amount, status   (O1 deliberately has TWO rows)
    ("PAY1", "O1", date(2026, 1, 31), "UPI", 100.00, "Failed"),
    ("PAY2", "O1", date(2026, 1, 31), "UPI", 100.00, "Success"),
    ("PAY3", "O2", date(2026, 2, 1), "UPI", 360.00, "Success"),
    ("PAY4", "O4", date(2026, 3, 15), "UPI", 160.00, "Success"),
    ("PAY5", "O4", date(2026, 3, 16), "UPI", 160.00, "Success"),
]

CAMPAIGNS = [  # id, name, channel, start, end, spend, impressions, clicks, conversions
    ("CMP1", "Google Ads Jan Push", "Google Ads", date(2026, 1, 1), date(2026, 1, 31), 1000.00, 10000, 500, 25),
    ("CMP2", "Email Feb Push", "Email", date(2026, 2, 1), date(2026, 2, 28), 200.00, 2000, 100, 10),
    ("CMP3", "Organic Mar Push", "Organic", date(2026, 3, 1), date(2026, 3, 31), 0.00, 0, 0, 0),
    ("CMP4", "Google Ads Jan-Feb Push", "Google Ads", date(2026, 1, 15), date(2026, 2, 15), 500.00, 5000, 250, 5),
]

SESSIONS = [  # id, customer, date, channel, device, pages, duration, added_to_cart, purchased
    ("S1", None, date(2026, 1, 5), "Google Ads", "Mobile", 1, 30.0, False, False),
    ("S2", "C1", date(2026, 1, 10), "Google Ads", "Mobile", 3, 120.0, True, True),
    ("S3", "C2", date(2026, 1, 20), "Google Ads", "Desktop", 5, 200.0, True, False),
    ("S4", None, date(2026, 2, 2), "Instagram", "Mobile", 2, 60.0, False, False),
    ("S5", "C3", date(2026, 2, 10), "Instagram", "Mobile", 1, 40.0, True, False),     # cart with 1 page viewed
    ("S6", "C4", date(2026, 2, 15), "Email", "Desktop", 4, 150.0, True, True),
    ("S7", None, date(2026, 3, 1), "Email", "Tablet", 2, 50.0, False, False),
    ("S8", "C1", date(2026, 3, 10), "Organic", "Mobile", 6, 300.0, True, True),
    ("S9", None, date(2026, 3, 15), "Organic", "Unknown", 1, 10.0, False, False),
    ("S10", "C6", date(2026, 3, 31), "Facebook", "Desktop", 2, 80.0, True, False),
    ("S11", None, date(2026, 4, 1), "Affiliate", "Mobile", 3, 90.0, False, False),
    ("S12", "C2", date(2026, 4, 15), "Organic", "Mobile", 2, 70.0, False, False),
    ("S13", None, date(2026, 4, 30), None, "Mobile", 2, 55.0, False, False),           # NULL channel
]

# ----------------------------------------------------------------------------
# Overlay A: a customer who is "Lost" (>180 days) but has 3 orders  (Q29 vs churn.py)
# ----------------------------------------------------------------------------
OVERLAY_LOST = {
    "customers": [("C7", "Gina", "Female", 33, "Surat", "Gujarat", date(2025, 9, 1), "Regular")],
    "orders": [
        ("O20", "C7", date(2025, 10, 1), "P3", 1, 0.00, 0, "UPI", "Delivered"),
        ("O21", "C7", date(2025, 10, 15), "P3", 1, 0.00, 0, "UPI", "Delivered"),
        ("O22", "C7", date(2025, 11, 1), "P3", 1, 0.00, 0, "UPI", "Delivered"),
    ],
}   # last order 2025-11-01 -> 293 days before 2026-08-21 (> 180 => churn.py says "Lost")

# Overlay B: extra return rows for orders that ALREADY have returns (fan-out metamorphic test)
OVERLAY_FANOUT_RETURNS = [
    ("R4", "O8", date(2026, 5, 6), "Defective", 0.00),
    ("R5", "O4", date(2026, 3, 25), "Late Delivery", 0.00),
]
OVERLAY_FANOUT_PAYMENTS = [
    ("PAY6", "O8", date(2026, 4, 30), "UPI", 100.00, "Success"),
    ("PAY7", "O8", date(2026, 5, 1), "UPI", 100.00, "Success"),
    ("PAY8", "O3", date(2026, 1, 20), "COD", 300.00, "Success"),
    ("PAY9", "O3", date(2026, 1, 21), "COD", 300.00, "Success"),
]

# Overlay C: a free product that is actually ordered (revenue = 0 with non-empty data)
OVERLAY_FREEBIE = {
    "products": [("P9", "Freebie", "Toys", "Educational", "BrandZ", 10.00, 0.00)],
    "orders": [("O30", "C1", date(2026, 4, 5), "P9", 1, 0.00, 0, "UPI", "Delivered")],
}

# ----------------------------------------------------------------------------
# EXPECTED values (hand-calculated).  None == SQL NULL.
# ----------------------------------------------------------------------------
# Completed (= not Cancelled) orders: O1,O2,O3,O4,O6,O7,O8,O9,O10,O11,O12 -> 11 orders.
#   revenue = 100+360+300+160+190+50+100+100+180+50+50            = 1640
#   cost    = 60+240+180+160+120+40+60+80+120+40+40               = 1140
#   profit  = 1640-1140                                           = 500
#   AOV     = 1640/11                                             = 149.0909
#   customers with a completed order: C1,C2,C3,C4,C6              = 5   (of 6; C5 never ordered)
#   orders per customer: C1=3 (O1,O2,O9) C2=2 (O3,O4) C3=2 (O6,O12) C4=3 (O7,O8,O11) C6=1 (O10)
#   repeat customers (>1 order) = C1,C2,C3,C4 = 4 -> 4/5 = 80%
#   customer revenue: C1 560, C2 460, C3 240, C4 200, C6 180 -> CLV = 1640/5 = 328
#   returned ORDERS = O4, O8 = 2 (3 return ROWS)  -> return rate = 2/11 = 18.18%   (not 3/11 = 27.27%)
#   refunds = 100+60+100 = 260                    -> net revenue = 1640-260 = 1380
#   units = P1: 1+3+2+1=7, P2: 2+1=3, P3: 4+1+2+1+1=9            = 19
#   blended margin = 500/1640 = 30.4878%
EXPECTED_KPIS = {
    "revenue": 1640.0, "cost": 1140.0, "profit": 500.0, "orders": 11, "customers": 5,
    "aov": 1640.0 / 11, "returned_orders": 2, "return_rate_pct": 2 / 11 * 100,
    "refunds": 260.0, "net_revenue": 1380.0,
    "repeat_customers": 4, "repeat_rate_pct": 80.0, "clv": 328.0,
    "units": 19, "blended_margin_pct": 500 / 1640 * 100,
}
# Marketing (all campaigns, all sessions):
#   spend = 1000+200+0+500 = 1700; conversions = 25+10+0+5 = 40; CAC = 1700/40 = 42.50
#   ROAS (proxy) = 40 * 149.0909 / 1700 = 3.5080
#   CTR = (500+100+0+250)/(10000+2000+0+5000) = 850/17000 = 5.00%
#   session conversion = 3 purchases / 13 sessions = 23.077%
#   funnel (nested definition): visitors 13; viewed = pages>1 OR added_to_cart = 13 - {S1,S9} = 11;
#                               carts = S2,S3,S5,S6,S8,S10 = 6; purchases = S2,S6,S8 = 3
EXPECTED_MARKETING = {
    "spend": 1700.0, "conversions": 40, "cac": 42.5, "roas": 40 * (1640 / 11) / 1700, "ctr_pct": 5.0,
    "session_conv_pct": 3 / 13 * 100,
    "funnel": {"Visitors": 13, "Product View": 11, "Add to Cart": 6, "Purchase": 3},
}

# Dashboard-filter scenarios on the fixture (completed orders only):
#   date 2026-01-31..2026-01-31      -> O1                       revenue 100,  orders 1
#   date 2026-03-31..2026-03-31      -> O6 (190) + O9 (100)       revenue 290,  orders 2, customers 2
#   date 2026-02-01..2026-02-28      -> O2 (360) + O12 (50)       revenue 410,  orders 2   (O5 cancelled)
#   date 2025-01-01..2025-01-31      -> nothing                   revenue 0,    orders 0
#   state Assam  (C3,C4)             -> O6,O7,O8,O11,O12          revenue 440 (190+50+100+50+50), orders 5,
#                                       returned orders = O8 -> 1/5 = 20%
#   category Home (P3)               -> O4,O7,O9,O11,O12          revenue 410 (160+50+100+50+50), orders 5,
#                                       customers C2,C4,C1,C4,C3 = 4 distinct,
#                                       returned orders = O4 (2 rows!) -> 1/5 = 20%
FILTER_SCENARIOS = [
    # (label, filters-dict-overrides, revenue, orders, customers, returned_orders)
    ("single day 31-Jan", {"date_range": (date(2026, 1, 31), date(2026, 1, 31))}, 100.0, 1, 1, 0),
    ("single day 31-Mar", {"date_range": (date(2026, 3, 31), date(2026, 3, 31))}, 290.0, 2, 2, 0),
    ("February", {"date_range": (date(2026, 2, 1), date(2026, 2, 28))}, 410.0, 2, 2, 0),
    ("before any data", {"date_range": (date(2025, 1, 1), date(2025, 1, 31))}, 0.0, 0, 0, 0),
    ("state = Assam", {"states": ["Assam"]}, 440.0, 5, 2, 1),
    ("category = Home", {"categories": ["Home"]}, 410.0, 5, 4, 1),
]

# --- SQL queries: expected rows, column order = the query's SELECT list ----------------
# Compared as unordered multisets after rounding to 2 dp (ORDER BY ties are not asserted).
D = lambda y, m, d: f"{y:04d}-{m:02d}-{d:02d}"
EXPECTED_SQL = {
    # Q1 month, revenue, orders.   Jan: O1 100 + O3 300 + O10 180 + O11 50 = 630 (4 orders)
    #                              Feb: O2 360 + O12 50 = 410 (2)   Mar: O4 160 + O6 190 + O9 100 = 450 (3)
    #                              Apr: O7 50 + O8 100 = 150 (2)
    1: [(D(2026, 1, 1), 630.0, 4), (D(2026, 2, 1), 410.0, 2), (D(2026, 3, 1), 450.0, 3), (D(2026, 4, 1), 150.0, 2)],
    # Q2 month, revenue, prev, mom%, is_partial_month.  Feb (410-630)/630=-34.92  Mar (450-410)/410=+9.76
    #                                                    Apr (150-450)/450=-66.67.  Jan is partial: the data's first
    #                                                    order is 10-Jan (not the 1st).
    2: [(D(2026, 1, 1), 630.0, None, None, True), (D(2026, 2, 1), 410.0, 630.0, -34.92, False),
        (D(2026, 3, 1), 450.0, 410.0, 9.76, False), (D(2026, 4, 1), 150.0, 450.0, -66.67, False)],
    # Q3 running total: 630, 630+410=1040, 1040+450=1490, 1490+150=1640
    3: [(D(2026, 1, 1), 630.0, 630.0), (D(2026, 2, 1), 410.0, 1040.0), (D(2026, 3, 1), 450.0, 1490.0),
        (D(2026, 4, 1), 150.0, 1640.0)],
    # Q4 AOV: 630/4=157.50  410/2=205  450/3=150  150/2=75
    4: [(D(2026, 1, 1), 157.5), (D(2026, 2, 1), 205.0), (D(2026, 3, 1), 150.0), (D(2026, 4, 1), 75.0)],
    # Q5 category, revenue, orders, pct.  Electronics O1,O3,O6,O8 = 100+300+190+100 = 690 (4 orders) 690/1640=42.07%
    #    Fashion O2,O10 = 360+180 = 540 (2) 32.93%     Home O4,O7,O9,O11,O12 = 160+50+100+50+50 = 410 (5) 25.00%
    5: [("Electronics", 690.0, 4, 42.07), ("Fashion", 540.0, 2, 32.93), ("Home", 410.0, 5, 25.0)],
    # Q6 state, revenue, customers.  Kerala C1 560 + C2 460 = 1020 (2)  Assam C3 240 + C4 200 = 440 (2)  Bihar C6 180 (1)
    6: [("Kerala", 1020.0, 2), ("Assam", 440.0, 2), ("Bihar", 180.0, 1)],
    # Q7 total customers 6, with orders 5, repeat 4, 4/5 = 80%
    7: [(6, 5, 4, 80.0)],
    # Q8 customer, name, orders, lifetime revenue, rank
    8: [("C1", "Asha", 3, 560.0, 1), ("C2", "Ben", 2, 460.0, 2), ("C3", "Chitra", 2, 240.0, 3),
        ("C4", "Dev", 3, 200.0, 4), ("C6", "Farid", 1, 180.0, 5)],
    # Q9 new vs returning customers per month.  First completed-order month: C1 Jan, C2 Jan, C3 Feb (O12), C4 Jan (O11), C6 Jan.
    #    Active (customer,month): C1 Jan,Feb,Mar | C2 Jan,Mar | C3 Feb,Mar | C4 Jan,Apr | C6 Jan
    #    Jan: 4 new, 0 returning   Feb: C3 new, C1 returning   Mar: C1,C2,C3 returning   Apr: C4 returning
    9: [(D(2026, 1, 1), 4, 0), (D(2026, 2, 1), 1, 1), (D(2026, 3, 1), 0, 3), (D(2026, 4, 1), 0, 1)],
    # Q10 cohort retention by signup month: (cohort, cohort size, offset, active, retention%).
    #   Cohorts: Jan = C1,C2,C6 (3) | Feb = C3,C4 (2) | Mar = C5 (1).  Data window ends Apr-2026.
    #   Jan: offset0 (Jan) C1,C2,C6 = 3 -> 100.00 | offset1 (Feb) C1 -> 33.33 | offset2 (Mar) C1,C2 -> 66.67 | offset3 (Apr) 0 -> 0.00
    #   Feb: offset0 C3 -> 50.00 | offset1 (Mar) C3 -> 50.00 | offset2 (Apr) C4 -> 50.00   (C4's January order pre-dates signup: not retention)
    #   Mar: C5 never ordered: offset0 0.00, offset1 (Apr) 0.00
    10: [(D(2026, 1, 1), 3, 0, 3, 100.0), (D(2026, 1, 1), 3, 1, 1, 33.33), (D(2026, 1, 1), 3, 2, 2, 66.67),
         (D(2026, 1, 1), 3, 3, 0, 0.0),
         (D(2026, 2, 1), 2, 0, 1, 50.0), (D(2026, 2, 1), 2, 1, 1, 50.0), (D(2026, 2, 1), 2, 2, 1, 50.0),
         (D(2026, 3, 1), 1, 0, 0, 0.0), (D(2026, 3, 1), 1, 1, 0, 0.0)],
    # Q11 tier, customers, orders, avg.  Premium C1(3)+C6(1) = 4 / 2 = 2.00 | Regular C2(2)+C3(2)+C5(0) = 4 / 3 = 1.33 | VIP C4 3 / 1
    11: [("Premium", 2, 4, 2.0), ("Regular", 3, 4, 1.33), ("VIP", 1, 3, 3.0)],
    # Q12 revenue by tier: Premium 560+180 = 740 | Regular 460+240 = 700 | VIP 200
    12: [("Premium", 740.0), ("Regular", 700.0), ("VIP", 200.0)],
    # Q13 units: P3 = 9, P1 = 7, P2 = 3
    13: [("P3", "Gizmo", "Home", 9), ("P1", "Widget", "Electronics", 7), ("P2", "Gadget", "Fashion", 3)],
    # Q14 revenue: P1 690, P2 540, P3 410
    14: [("P1", "Widget", "Electronics", 690.0), ("P2", "Gadget", "Fashion", 540.0), ("P3", "Gizmo", "Home", 410.0)],
    # Q15 category, revenue, cost, profit, margin.  Electronics cost 60+180+120+60 = 420 -> 270, 39.13%
    #    Fashion cost 240+120 = 360 -> 180, 33.33%     Home cost 160+40+80+40+40 = 360 -> 50, 12.20%
    15: [("Electronics", 690.0, 420.0, 270.0, 39.13), ("Fashion", 540.0, 360.0, 180.0, 33.33),
         ("Home", 410.0, 360.0, 50.0, 12.2)],
    # Q16 one ordered product per category -> rank 1 each
    16: [("P1", "Widget", "Electronics", 690.0, 1), ("P2", "Gadget", "Fashion", 540.0, 1), ("P3", "Gizmo", "Home", 410.0, 1)],
    # Q17 return rate (returned ORDERS / completed orders; >= 5 completed orders).  Only P3 qualifies:
    #   completed orders O4,O7,O9,O11,O12 = 5 (the cancelled O13 is NOT in the denominator); returned orders: O4 only
    #   (it has 2 return rows) -> 1/5 = 20.00%   [row-count/all-orders versions give 2/6 = 33.33% or 2/5 = 40%]
    17: [("P3", "Gizmo", "Home", 5, 1, 20.0)],
    # Q18 product revenue falling vs the IMMEDIATELY PRECEDING calendar month.
    #   P1: Jan 400 (O1+O3), Mar 190 (O6), Apr 100 (O8)  -> Apr -47.37 vs Mar; Mar has no adjacent Feb (not a MoM comparison)
    #   P3: Jan 50, Feb 50, Mar 260 (O4+O9), Apr 50 (O7) -> Apr -80.77 vs Mar;  P2: Jan 180, Feb 360 (growth)
    18: [("P3", "Gizmo", D(2026, 4, 1), 50.0, 260.0, -80.77), ("P1", "Widget", D(2026, 4, 1), 100.0, 190.0, -47.37)],
    # Q19 id, name, category, units, revenue, profit
    19: [("P1", "Widget", "Electronics", 7, 690.0, 270.0), ("P2", "Gadget", "Fashion", 3, 540.0, 180.0),
         ("P3", "Gizmo", "Home", 9, 410.0, 50.0)],
    # Q20 id, name, channel, spend, impr, clicks, conv, ctr%, conv%.  CMP3 has 0 impressions/clicks -> NULL, not 0
    20: [("CMP1", "Google Ads Jan Push", "Google Ads", 1000.0, 10000, 500, 25, 5.0, 5.0),
         ("CMP4", "Google Ads Jan-Feb Push", "Google Ads", 500.0, 5000, 250, 5, 5.0, 2.0),
         ("CMP2", "Email Feb Push", "Email", 200.0, 2000, 100, 10, 5.0, 10.0),
         ("CMP3", "Organic Mar Push", "Organic", 0.0, 0, 0, 0, None, None)],
    # Q21 CAC: Google (1000+500)/(25+5) = 50.00 | Email 200/10 = 20.00 | Organic 0 conversions -> NULL
    21: [("Email", 200.0, 10, 20.0), ("Google Ads", 1500.0, 30, 50.0), ("Organic", 0.0, 0, None)],
    # Q22 ROAS proxy with overall AOV 149.0909: Email 10*149.0909 = 1490.91, /200 = 7.45 | Google 30*149.0909 = 4472.73, /1500 = 2.98
    #     Organic 0.00 attributed, spend 0 -> ROAS NULL
    22: [("Email", 200.0, 10, 1490.91, 7.45), ("Google Ads", 1500.0, 30, 4472.73, 2.98), ("Organic", 0.0, 0, 0.0, None)],
    # Q23 channel, sessions, carts, purchases, rate.  Google S1,S2,S3: carts S2,S3, purchase S2 -> 33.33 | Instagram S4,S5: 1 cart 0 -> 0
    #     Email S6,S7: 1,1 -> 50 | Organic S8,S9,S12: 1,1 -> 33.33 | Facebook S10 | Affiliate S11 | NULL channel S13
    23: [("Google Ads", 3, 2, 1, 33.33), ("Instagram", 2, 1, 0, 0.0), ("Email", 2, 1, 1, 50.0),
         ("Organic", 3, 1, 1, 33.33), ("Facebook", 1, 1, 0, 0.0), ("Affiliate", 1, 0, 0, 0.0), (None, 1, 0, 0, 0.0)],
    # Q24 group, sessions, purchases, rate.  Paid = Google 3 + Instagram 2 + Facebook 1 + Affiliate 1 = 7 (1 purchase) -> 14.29
    #     S13 (NULL channel) is not "Paid": it is unattributed
    24: [("Email", 2, 1, 50.0), ("Organic", 3, 1, 33.33), ("Paid", 7, 1, 14.29), ("Unattributed", 1, 0, 0.0)],
    # Q25 device, sessions, rate.  Mobile S1,S2,S4,S5,S8,S11,S12,S13 = 8 (2 purchases) 25.00 | Desktop S3,S6,S10 = 3 (1) 33.33 | Tablet 1 | Unknown 1
    25: [("Mobile", 8, 25.0), ("Desktop", 3, 33.33), ("Tablet", 1, 0.0), ("Unknown", 1, 0.0)],
    # Q27 (from customer_rfm populated by src/rfm.py): one customer per segment, see EXPECTED_RFM
    27: [("Champions", 1, 20.0, 560.0), ("Loyal Customers", 1, 20.0, 200.0), ("Potential Loyalists", 1, 20.0, 240.0),
         ("At Risk", 1, 20.0, 460.0), ("Lost Customers", 1, 20.0, 180.0)],
    # Q28 funnel (nested): 13 -> 11 -> 6 -> 3.   11/13 = 84.62  6/11 = 54.55  3/6 = 50.00 ; of visitors: 84.62, 46.15, 23.08
    28: [("Visitors", 13, None, 100.0), ("Product View", 11, 84.62, 84.62), ("Add to Cart", 6, 54.55, 46.15),
         ("Purchase", 3, 50.0, 23.08)],
    # Q29 at risk (>90 days since last order AND >= 3 orders, and NOT yet Lost (> 180d)):  C1 143d (3 orders), C4 113d (3 orders)
    29: [("C1", "Asha", 3, 143), ("C4", "Dev", 3, 113)],
    # Q30 3-month moving average: Jan 630 | Feb (630+410)/2 = 520 | Mar (630+410+450)/3 = 496.67 | Apr (410+450+150)/3 = 336.67
    30: [(D(2026, 1, 1), 630.0, 630.0, True), (D(2026, 2, 1), 410.0, 520.0, False),
         (D(2026, 3, 1), 450.0, 496.67, False), (D(2026, 4, 1), 150.0, 336.67, False)],
    # Q31 heat-map: m0..m5 (1 dp); NULL = month not yet observable (after Apr-2026), 0.0 = observable and nobody active
    31: [(D(2026, 1, 1), 3, 100.0, 33.3, 66.7, 0.0, None, None),
         (D(2026, 2, 1), 2, 50.0, 50.0, 50.0, None, None, None),
         (D(2026, 3, 1), 1, 0.0, 0.0, None, None, None, None)],
}

# RFM by hand (analysis date 2026-08-21).  Recency = days from last completed order:
#   C1 last 2026-03-31 -> 143d | C2 03-15 -> 159d | C3 03-31 -> 143d | C4 04-30 -> 113d | C6 01-30 -> 203d
#   frequency C1 3, C2 2, C3 2, C4 3, C6 1  | monetary C1 560, C2 460, C3 240, C4 200, C6 180
# src/rfm.py tie-aware score = min(5, 5*(2*rank_min + ties - 2) // (2*N) + 1), N = 5 customers:
#   r (ranks of -recency): C6 203d rank1 -> 5*1//10+1 = 1 | C2 159d rank2 -> 15//10+1 = 2 |
#                          C1,C3 143d rank3 ties2 -> 5*(6+2-2)//10+1 = 4 (both) | C4 113d rank5 -> 45//10+1 = 5
#   f: C6 freq1 rank1 -> 1 | C2,C3 freq2 rank2 ties2 -> 5*(4+2-2)//10+1 = 3 (both) | C1,C4 freq3 rank4 ties2 -> 5*(8+2-2)//10+1 = 5 (both)
#   m (distinct): C6 180 ->1, C4 200 ->2 (15//10+1), C3 240 ->3, C2 460 ->4, C1 560 ->5
EXPECTED_RFM = {  # customer -> (recency_days, frequency, monetary, r, f, m, segment)
    "C1": (143, 3, 560.0, 4, 5, 5, "Champions"),            # r>=4,f>=4,m>=4
    "C2": (159, 2, 460.0, 2, 3, 4, "At Risk"),              # r<=2 and f>=2
    "C3": (143, 2, 240.0, 4, 3, 3, "Potential Loyalists"),  # r>=3,f>=2,m>=3 (f=3 so not "New")
    "C4": (113, 3, 200.0, 5, 5, 2, "Loyal Customers"),      # r>=3,f>=4 but m=2 so not Champions
    "C6": (203, 1, 180.0, 1, 1, 1, "Lost Customers"),       # falls through every rule
}
# src/churn.py: C1 143d & 3 orders -> At Risk | C2 159d & 2 -> Watch | C3 143d & 2 -> Watch
#               C4 113d & 3 -> At Risk | C5 no orders -> Never Purchased | C6 203d > 180 -> Lost
EXPECTED_RISK = {"C1": "At Risk", "C2": "Watch", "C3": "Watch", "C4": "At Risk", "C5": "Never Purchased", "C6": "Lost"}
# Overlay A: C7 last order 293d ago with 3 orders -> churn.py "Lost" (so it must NOT be in Q29's "At Risk" list)
EXPECTED_RISK_OVERLAY_C7 = "Lost"
