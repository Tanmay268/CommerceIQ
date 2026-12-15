"""Dashboard KPI formulas (dashboard/kpis.py) checked against small hand-calculable tables."""
import numpy as np
import pandas as pd
import pytest

import kpis


@pytest.fixture
def sales():
    # 4 completed orders. Revenue 100+200+300+400 = 1000; cost 60+120+180+240 = 600
    return pd.DataFrame({
        "order_id": ["O1", "O2", "O3", "O4"], "customer_id": ["A", "A", "B", "C"],
        "order_date": pd.to_datetime(["2026-01-05", "2026-01-20", "2026-02-10", "2026-02-11"]),
        "product_id": ["P1", "P2", "P1", "P2"], "product_name": ["Pen", "Ink", "Pen", "Ink"],
        "category": ["Home", "Home", "Home", "Home"], "state": ["Goa", "Goa", "Kerala", "Kerala"],
        "quantity": [1, 2, 3, 4], "revenue": [100.0, 200.0, 300.0, 400.0], "profit": [40.0, 80.0, 120.0, 160.0],
    })


@pytest.fixture
def returns():
    # O2 returned twice (two rows) -> still ONE returned order. O999 is not in the view.
    return pd.DataFrame({"order_id": ["O2", "O2", "O999"], "product_id": ["P2", "P2", "P9"],
                         "refund_amount": [50.0, 30.0, 999.0]})


def test_executive_kpis_values(sales, returns):
    """Revenue, profit, orders, customers, AOV and net revenue match the hand calculation."""
    k = kpis.executive_kpis(sales, returns)
    assert k["revenue"] == 1000 and k["profit"] == 400 and k["orders"] == 4 and k["customers"] == 3
    assert k["aov"] == 250
    assert k["refunds"] == 80 and k["net_revenue"] == 920


def test_return_rate_counts_orders_not_return_rows(sales, returns):
    """An order returned in two rows counts once: 1/4 = 25%, not 2/4 = 50%."""
    assert kpis.executive_kpis(sales, returns)["return_rate"] == pytest.approx(25.0)


def test_returns_outside_the_current_view_are_ignored(sales, returns):
    """Returns for orders not in the filtered view (O999) must not leak into refunds."""
    assert kpis.executive_kpis(sales, returns)["refunds"] == 80


def test_executive_kpis_on_empty_data_do_not_divide_by_zero(sales, returns):
    """An empty filter result gives zeros, not an exception."""
    k = kpis.executive_kpis(sales.iloc[0:0], returns)
    assert k["orders"] == 0 and k["aov"] == 0 and k["return_rate"] == 0


def test_executive_charts_totals_equal_overall_revenue(sales):
    """The monthly and category charts both add up to total revenue (nothing lost or doubled)."""
    ch = kpis.executive_charts(sales)
    assert ch["monthly"]["revenue"].sum() == 1000 and ch["by_category"]["revenue"].sum() == 1000
    assert ch["monthly"]["month"].tolist() == sorted(ch["monthly"]["month"].tolist())


def test_customer_kpis(sales):
    """3 customers, 1 repeat customer (A has 2 orders) -> 33.3% repeat rate; CLV = 1000/3."""
    cust = pd.DataFrame({"customer_id": ["A", "B", "C", "D"]})        # D never ordered -> not in view
    k = kpis.customer_kpis(sales, cust)
    assert k["customers"] == 3 and k["repeat_customers"] == 1
    assert k["repeat_rate"] == pytest.approx(33.333, abs=0.01)
    assert k["clv"] == pytest.approx(1000 / 3)


def test_product_stats_margin_and_return_rate(sales, returns):
    """Margin = profit/revenue; product return rate uses distinct returned orders per product."""
    s = kpis.product_stats(sales, returns).set_index("product_id")
    assert s.loc["P1", "margin_pct"] == 40.0
    assert s.loc["P2", "return_rate_pct"] == 50.0           # 1 returned order of 2 P2 orders
    assert s.loc["P1", "return_rate_pct"] == 0.0


def test_product_stats_zero_revenue_margin_is_undefined_not_infinite(sales, returns):
    """A free product has no defined margin (NaN), never inf."""
    free = sales.copy(); free["revenue"] = 0.0; free["profit"] = -5.0
    assert kpis.product_stats(free, returns)["margin_pct"].isna().all()


def test_product_kpis(sales, returns):
    """Blended margin = total profit / total revenue; units add up; zero revenue -> None."""
    st = kpis.product_stats(sales, returns)
    k = kpis.product_kpis(st)
    assert k["blended_margin"] == pytest.approx(40.0) and k["units_sold"] == 10
    assert kpis.product_kpis(st.assign(revenue=0.0))["blended_margin"] is None


@pytest.fixture
def mkt():
    campaigns = pd.DataFrame({"channel": ["Email", "Email", "Ads"], "spend": [100.0, 100.0, 200.0],
                              "conversions": [5, 5, 10], "clicks": [50, 50, 100], "impressions": [1000, 1000, 2000]})
    sessions = pd.DataFrame({"session_id": ["a", "b", "c", "d"], "channel": ["Email", "Email", None, "Ads"],
                             "pages_viewed": [1, 3, 1, 1], "added_to_cart": [False, True, True, False],
                             "purchased": [False, True, False, False]})
    return campaigns, sessions


def test_marketing_kpis(mkt, sales):
    """CAC = spend/conversions, CTR = clicks/impressions, ROAS = conversions x AOV / spend."""
    c, s = mkt
    k = kpis.marketing_kpis(c, s, sales)
    assert k["spend"] == 400 and k["conversions"] == 20
    assert k["cac"] == 20 and k["ctr"] == pytest.approx(5.0)
    assert k["roas"] == pytest.approx(20 * 250 / 400)


def test_funnel_is_nested(mkt, sales):
    """Funnel never grows as it goes down; a session that carted counts as having viewed a product."""
    c, s = mkt
    f = kpis.marketing_kpis(c, s, sales)["funnel"]
    assert f == {"Visitors": 4, "Product View": 2, "Add to Cart": 2, "Purchase": 1}
    vals = list(f.values())
    assert vals == sorted(vals, reverse=True) or vals[1] >= vals[2] >= vals[3]


def test_marketing_ratios_with_zero_denominators_are_none(sales):
    """Zero spend / clicks / sessions -> undefined (None), shown as n/a - never a fake 0 or infinity."""
    c = pd.DataFrame({"channel": ["Organic"], "spend": [0.0], "conversions": [0], "clicks": [0], "impressions": [0]})
    s = pd.DataFrame({"session_id": [], "channel": [], "pages_viewed": [], "added_to_cart": pd.Series(dtype=bool), "purchased": pd.Series(dtype=bool)})
    k = kpis.marketing_kpis(c, s, sales)
    assert k["cac"] is None and k["roas"] is None and k["ctr"] is None and k["session_conv_rate"] is None


def test_channel_stats_zero_conversions_gives_nan(mkt):
    """A channel with spend but zero conversions has an undefined CAC (NaN)."""
    c, _ = mkt
    c = pd.concat([c, pd.DataFrame({"channel": ["Dud"], "spend": [50.0], "conversions": [0], "clicks": [1], "impressions": [1]})])
    out = kpis.channel_stats(c, 250).set_index("channel")
    assert np.isnan(out.loc["Dud", "cac"]) and out.loc["Email", "cac"] == 20


def test_session_channel_table_keeps_null_channel_visible(mkt):
    """Sessions with no channel are shown as '(no channel)' instead of silently vanishing."""
    _, s = mkt
    t = kpis.session_channel_table(s).set_index("channel")
    assert "(no channel)" in t.index and t["sessions"].sum() == 4
    assert t.loc["Email", "conversion_rate_pct"] == 50.0


@pytest.mark.parametrize("v,shown", [(None, "n/a"), (float("nan"), "n/a"), (float("inf"), "n/a"), (12.345, "12.35"), (0, "0.00")])
def test_na_formatting(v, shown):
    """Undefined values display as 'n/a'; a real zero still displays as 0."""
    assert kpis.na(v, "{:.2f}") == shown
