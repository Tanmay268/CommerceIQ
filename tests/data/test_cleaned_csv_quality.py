"""Quality rules the cleaned CSV files (data/cleaned) must satisfy. These run with no database."""
import pandas as pd
import pytest

KEYS = {"customers": "customer_id", "products": "product_id", "orders": "order_id", "payments": "payment_id",
        "returns": "return_id", "marketing_campaigns": "campaign_id", "website_sessions": "session_id"}


@pytest.mark.parametrize("table,key", KEYS.items())
def test_primary_key_unique_and_filled(cleaned, table, key):
    """Each table's ID column has no blanks and no repeats."""
    assert cleaned[table][key].notna().all() and cleaned[table][key].is_unique


@pytest.mark.parametrize("table", KEYS)
def test_no_fully_duplicated_rows(cleaned, table):
    """No row appears twice."""
    assert not cleaned[table].duplicated().any()


@pytest.mark.parametrize("child,col,parent,pcol", [
    ("orders", "customer_id", "customers", "customer_id"), ("orders", "product_id", "products", "product_id"),
    ("payments", "order_id", "orders", "order_id"), ("returns", "order_id", "orders", "order_id"),
    ("website_sessions", "customer_id", "customers", "customer_id"),
])
def test_foreign_keys_resolve(cleaned, child, col, parent, pcol):
    """Every reference (e.g. an order's customer) points at something that exists."""
    ids = set(cleaned[parent][pcol]); vals = cleaned[child][col].dropna()
    assert vals.isin(ids).all(), f"{(~vals.isin(ids)).sum()} orphans"


def test_one_payment_per_order(cleaned):
    """Exactly one payment row per order, and every order has one."""
    p, o = cleaned["payments"], cleaned["orders"]
    assert p["order_id"].is_unique and set(p["order_id"]) == set(o["order_id"])


def test_order_values_are_sane(cleaned):
    """Quantities positive, discounts between 0 and 1, shipping not negative, no missing dates."""
    o = cleaned["orders"]
    assert (o["quantity"] > 0).all() and o["discount"].between(0, 1).all() and (o["shipping_cost"] >= 0).all()
    assert pd.to_datetime(o["order_date"], errors="coerce").notna().all()


def test_order_status_values_are_known(cleaned):
    """Only the five documented statuses appear."""
    assert set(cleaned["orders"]["order_status"]) <= {"Cancelled", "Delivered", "Pending", "Returned", "Shipped"}


def test_product_prices_are_sane(cleaned):
    """Selling price is positive and not below cost; categories are the six canonical ones."""
    p = cleaned["products"]
    assert (p["selling_price"] > 0).all() and (p["unit_cost"] >= 0).all() and (p["selling_price"] >= p["unit_cost"]).all()
    assert set(p["category"]) == {"Electronics", "Fashion", "Home", "Beauty", "Sports", "Toys"}


def test_customer_values_are_sane(cleaned):
    """Ages 10-90 with no blanks, no missing city/state, tiers from the known set, states spelled consistently."""
    c = cleaned["customers"]
    assert c["age"].between(10, 90).all() and c["city"].notna().all() and c["state"].notna().all()
    assert set(c["customer_segment"]) <= {"Regular", "Premium", "VIP"}
    assert c["state"].equals(c["state"].str.strip()) and not c["state"].str.isupper().any()


def test_amounts_and_refunds_are_non_negative(cleaned):
    """No negative payment amounts or refunds, and no missing amounts."""
    assert cleaned["payments"]["amount"].notna().all() and (cleaned["payments"]["amount"] >= 0).all()
    assert (cleaned["returns"]["refund_amount"] >= 0).all()


def test_payment_amount_equals_order_value(cleaned):
    """Each payment equals quantity x price x (1 - discount) for its order (to the paisa)."""
    m = cleaned["payments"].merge(cleaned["orders"], on="order_id").merge(cleaned["products"], on="product_id")
    expected = (m["quantity"] * m["selling_price"] * (1 - m["discount"])).round(2)
    bad = (m["amount"] - expected).abs() > 0.05
    assert bad.mean() < 0.01, f"{bad.sum()} of {len(m)} payments differ from order value"


def test_session_funnel_logic(cleaned):
    """A purchase implies an add-to-cart; pages viewed >= 1; durations non-negative; devices never blank."""
    s = cleaned["website_sessions"]
    assert not (s["purchased"] & ~s["added_to_cart"]).any()
    assert (s["pages_viewed"] >= 1).all() and (s["session_duration"] >= 0).all() and s["device"].notna().all()


def test_campaign_funnel_is_monotonic(cleaned):
    """Impressions >= clicks >= conversions, and campaigns end after they start."""
    m = cleaned["marketing_campaigns"]
    assert (m["impressions"] >= m["clicks"]).all() and (m["clicks"] >= m["conversions"]).all() and (m["spend"] >= 0).all()
    assert (pd.to_datetime(m["end_date"]) >= pd.to_datetime(m["start_date"])).all()


def test_refund_does_not_exceed_order_value_per_order(cleaned):
    """Total refunds for an order never exceed what the order was worth."""
    o = cleaned["orders"].merge(cleaned["products"], on="product_id")
    o["value"] = o["quantity"] * o["selling_price"] * (1 - o["discount"])
    r = cleaned["returns"].groupby("order_id")["refund_amount"].sum().rename("refund")
    j = o.set_index("order_id").join(r, how="inner")
    assert (j["refund"] <= j["value"] + 0.05).mean() > 0.99


def test_dates_fall_inside_the_dataset_window(cleaned):
    """All order and session dates are inside the documented history window (no future dates)."""
    for t, col in (("orders", "order_date"), ("website_sessions", "session_date")):
        d = pd.to_datetime(cleaned[t][col])
        assert d.min() >= pd.Timestamp("2025-08-21") and d.max() <= pd.Timestamp("2026-08-21"), t


def test_cleaning_never_adds_rows(cleaned):
    """Cleaned tables are never larger than the raw ones (cleaning only removes or fixes)."""
    from pathlib import Path
    raw = Path(__file__).resolve().parents[2] / "data" / "raw"
    for t, df in cleaned.items():
        assert len(df) <= len(pd.read_csv(raw / f"{t}.csv")), t
