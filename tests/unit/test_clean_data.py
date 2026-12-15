"""Data-cleaning rules (src/clean_data.py). We feed tiny, deliberately dirty CSV files through the
real cleaning functions (in a temp folder, so real data is never touched) and check every fix."""
import numpy as np
import pandas as pd
import pytest

import clean_data as cd


@pytest.mark.parametrize("raw,expected", [
    ("electronics", "Electronics"), ("  ELECTRONICS ", "Electronics"), ("Electronic", "Electronics"),
    ("toy", "Toys"), ("Toys", "Toys"), ("home", "Home"), ("BEAUTY", "Beauty"),
    ("Garden", "Garden"),          # unknown categories are kept, just tidied
])
def test_normalize_category(raw, expected):
    """Messy spellings/casing of a product category become the canonical name."""
    assert cd.normalize_category(raw) == expected


def test_normalize_category_keeps_missing_as_missing():
    """A missing value stays missing (it is not turned into the text 'Nan')."""
    assert pd.isna(cd.normalize_category(np.nan))


@pytest.mark.parametrize("raw,expected", [
    ("TAMILNADU", "Tamil Nadu"), ("tamil nadu", "Tamil Nadu"), ("West Bengal", "West Bengal"),
    ("  delhi ", "Delhi"), ("UTTARPRADESH", "Uttar Pradesh"), ("goa", "Goa"),
])
def test_normalize_state(raw, expected):
    """State names are fixed for casing, stray spaces and missing spaces."""
    assert cd.normalize_state(raw) == expected


@pytest.fixture
def dirty(tmp_path, monkeypatch):
    raw, clean = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir(); clean.mkdir()
    monkeypatch.setattr(cd, "RAW_DIR", raw)
    monkeypatch.setattr(cd, "CLEAN_DIR", clean)
    monkeypatch.setattr(cd, "report_lines", [])
    monkeypatch.setattr(cd, "log", lambda line="": cd.report_lines.append(line))

    pd.DataFrame({
        "customer_id": ["C1", "C1", "C2", "C3", "C4"],
        "customer_name": ["a", "a", "b", "c", "d"], "gender": ["F"] * 5,
        "age": [30, 30, 5, 120, 40],                                 # 5 and 120 are impossible
        "city": ["X", "X", None, "Z", "Z"],
        "state": ["TAMILNADU", "TAMILNADU", "Kerala", "kerala", "Delhi"],
        "signup_date": ["2026-01-01"] * 5, "customer_segment": ["Regular"] * 5,
    }).to_csv(raw / "customers.csv", index=False)
    pd.DataFrame({
        "product_id": ["P1", "P1", "P2"], "product_name": ["a", "a", "b"],
        "category": ["electronics", "electronics", "TOY"], "subcategory": ["s"] * 3,
        "brand": [None, None, "B"], "unit_cost": [5.0, 5.0, 2.0], "selling_price": [10.0, 10.0, 4.0],
    }).to_csv(raw / "products.csv", index=False)
    pd.DataFrame({
        "order_id": ["O1", "O1", "O2", "O3", "O4", "O5", "O6"],
        "customer_id": ["C1", "C1", "C2", "C3", "C2", "GHOST", "C2"],
        "product_id": ["P1", "P1", "P2", "P1", "P2", "P1", "NOPE"],
        "order_date": ["2026-02-01", "2026-02-01", "2026-02-02", "not-a-date", "2026-02-04", "2026-02-05", "2026-02-06"],
        "quantity": [2, 2, -3, 1, 1, 1, 1], "discount": [0.1, 0.1, None, 0, 0, 0, 0],
        "shipping_cost": [1.0] * 7, "payment_method": ["UPI"] * 7, "order_status": ["Delivered"] * 7,
    }).to_csv(raw / "orders.csv", index=False)
    pd.DataFrame({
        "payment_id": ["PAY1", "PAY2", "PAY3", "PAY4", "PAY5"],
        "order_id": ["O1", "O1", "O2", "O4", "O-GONE"],
        "payment_date": ["2026-02-01"] * 5, "payment_method": ["UPI"] * 5,
        "amount": [18.0, 18.0, None, 4.0, 9.0], "payment_status": ["Success"] * 5,
    }).to_csv(raw / "payments.csv", index=False)
    pd.DataFrame({
        "return_id": ["R1", "R2"], "order_id": ["O1", "O-GONE"], "return_date": ["2026-02-10"] * 2,
        "return_reason": ["x", "y"], "refund_amount": [-5.0, 3.0],
    }).to_csv(raw / "returns.csv", index=False)
    pd.DataFrame({
        "session_id": ["S1", "S2", "S3"], "customer_id": [None, "C1", "GHOST"],
        "session_date": ["2026-02-01"] * 3, "channel": ["Email"] * 3, "device": [None, "Mobile", "Mobile"],
        "pages_viewed": [1, 2, 3], "session_duration": [1.0] * 3, "added_to_cart": [False] * 3, "purchased": [False] * 3,
    }).to_csv(raw / "website_sessions.csv", index=False)
    pd.DataFrame({
        "campaign_id": ["M1"], "campaign_name": ["n"], "channel": ["Email"], "start_date": ["2026-01-01"],
        "end_date": ["2026-01-31"], "spend": [1.0], "impressions": [1], "clicks": [1], "conversions": [1],
    }).to_csv(raw / "marketing_campaigns.csv", index=False)
    return cd


def test_customers_cleaning(dirty):
    """Duplicates dropped, states fixed, missing city filled, impossible ages replaced by the median."""
    c = dirty.clean_customers()
    assert len(c) == 4 and c["customer_id"].is_unique
    assert set(c["state"]) == {"Tamil Nadu", "Kerala", "Delhi"}
    assert c.loc[c.customer_id == "C2", "city"].item() == "Unknown"
    assert c["age"].between(10, 90).all() and c["age"].notna().all()


def test_products_cleaning(dirty):
    """Duplicate product removed, categories standardised, missing brand -> 'Unknown'."""
    p = dirty.clean_products()
    assert len(p) == 2 and set(p["category"]) == {"Electronics", "Toys"}
    assert p.loc[p.product_id == "P1", "brand"].item() == "Unknown"


def test_orders_cleaning(dirty):
    """Duplicate orders dropped, negative quantity made positive, bad date / unknown customer / unknown product rows dropped, missing discount = 0."""
    c, p = dirty.clean_customers(), dirty.clean_products()
    o = dirty.clean_orders(c, p)
    assert sorted(o["order_id"]) == ["O1", "O2", "O4"]
    assert (o["quantity"] > 0).all()
    assert o.loc[o.order_id == "O2", "discount"].item() == 0.0


def test_payments_cleaning(dirty):
    """Orphan payments dropped, duplicate payment per order dropped, missing amount recomputed as price x qty x (1-discount)."""
    c, p = dirty.clean_customers(), dirty.clean_products()
    o = dirty.clean_orders(c, p)
    pay = dirty.clean_payments(o, p)
    assert pay["order_id"].is_unique and set(pay["order_id"]) == {"O1", "O2", "O4"}
    assert pay.loc[pay.order_id == "O2", "amount"].item() == pytest.approx(3 * 4.0)   # P2 price 4, qty 3 (abs), no discount
    assert pay["amount"].notna().all()


def test_returns_cleaning(dirty):
    """Returns for vanished orders are dropped; negative refunds become positive."""
    c, p = dirty.clean_customers(), dirty.clean_products()
    o = dirty.clean_orders(c, p)
    r = dirty.clean_returns(o)
    assert list(r["order_id"]) == ["O1"] and (r["refund_amount"] >= 0).all()


def test_sessions_cleaning(dirty):
    """Anonymous sessions (null customer) are kept, sessions of unknown customers dropped, missing device -> 'Unknown'."""
    c = dirty.clean_customers()
    s = dirty.clean_website_sessions(c)
    assert sorted(s["session_id"]) == ["S1", "S2"]
    assert s.loc[s.session_id == "S1", "device"].item() == "Unknown"


def test_cleaning_writes_files_and_logs_what_it_did(dirty):
    """Every step writes its CSV and reports counts, so nothing happens silently."""
    dirty.clean_customers()
    assert (dirty.CLEAN_DIR / "customers.csv").exists()
    assert any("Removed 1 exact duplicate" in line for line in dirty.report_lines)
