"""
Build benchmark databases at several data volumes.

scale 1  = the real cleaned dataset (data/cleaned/*.csv), loaded unchanged.
scale N>1 = a synthetic dataset N times larger, same schema and similar distributions:
            customers, orders, payments, sessions x N; products x ceil(sqrt(N)); campaigns unchanged.
            City/state pairs and product templates are sampled from the real data; order dates are
            uniform over the same one-year window; ~6% of orders are Returned (one return each),
            6% Cancelled, etc., as in the generator. Seeded, so reproducible.

Tables are bulk-loaded with COPY, then customer_rfm / customer_risk are populated with the real
src/rfm.py and src/churn.py code, then ANALYZE.
"""

import io
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
CLEAN = BASE_DIR / "data" / "cleaned"
LOAD_ORDER = ["customers", "products", "orders", "payments", "returns", "marketing_campaigns", "website_sessions"]
START, END = pd.Timestamp("2025-08-21"), pd.Timestamp("2026-08-21")


def real_frames() -> dict:
    return {t: pd.read_csv(CLEAN / f"{t}.csv") for t in LOAD_ORDER}


def synth_frames(scale: int, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    real = real_frames()
    n_c, n_o, n_s = 2000 * scale, 5000 * scale, 15000 * scale
    n_p = 150 * math.ceil(math.sqrt(scale))
    days = (END - START).days

    pairs = real["customers"][["city", "state"]].drop_duplicates().reset_index(drop=True)
    pick = pairs.iloc[rng.integers(0, len(pairs), n_c)].reset_index(drop=True)
    customers = pd.DataFrame({
        "customer_id": [f"C{10001 + i}" for i in range(n_c)],
        "customer_name": [f"Customer {i}" for i in range(n_c)],
        "gender": rng.choice(["Male", "Female"], n_c),
        "age": np.clip(rng.normal(34, 10, n_c).astype(int), 18, 65),
        "city": pick["city"], "state": pick["state"],
        "signup_date": (START - pd.Timedelta(days=200) + pd.to_timedelta(rng.integers(0, days + 200, n_c), unit="D")).strftime("%Y-%m-%d"),
        "customer_segment": rng.choice(["Regular", "Premium", "VIP"], n_c, p=[0.70, 0.24, 0.06]),
    })

    tmpl = real["products"].iloc[rng.integers(0, len(real["products"]), n_p)].reset_index(drop=True)
    jitter = rng.uniform(0.8, 1.2, n_p)
    products = pd.DataFrame({
        "product_id": [f"P{1001 + i}" for i in range(n_p)],
        "product_name": [f"{b} {s} {i}" for i, (b, s) in enumerate(zip(tmpl["brand"], tmpl["subcategory"]))],
        "category": tmpl["category"], "subcategory": tmpl["subcategory"], "brand": tmpl["brand"],
        "unit_cost": (tmpl["unit_cost"] * jitter).round(2), "selling_price": (tmpl["selling_price"] * jitter).round(2),
    })

    cust_idx, prod_idx = rng.integers(0, n_c, n_o), rng.integers(0, n_p, n_o)
    odate = START + pd.to_timedelta(rng.integers(0, days + 1, n_o), unit="D")
    qty = rng.choice([1, 1, 1, 2, 2, 3, 4], n_o)
    disc = rng.choice([0, 0, 0, 0, 0.05, 0.1, 0.15, 0.2], n_o)
    status = rng.choice(["Delivered", "Shipped", "Cancelled", "Returned", "Pending"], n_o, p=[0.72, 0.10, 0.06, 0.06, 0.06])
    method = rng.choice(["UPI", "Credit Card", "Debit Card", "COD", "Net Banking"], n_o)
    orders = pd.DataFrame({
        "order_id": [f"O{100001 + i}" for i in range(n_o)],
        "customer_id": customers["customer_id"].to_numpy()[cust_idx], "order_date": odate.strftime("%Y-%m-%d"),
        "product_id": products["product_id"].to_numpy()[prod_idx], "quantity": qty, "discount": disc,
        "shipping_cost": rng.uniform(0, 150, n_o).round(2), "payment_method": method, "order_status": status,
    })
    amount = (products["selling_price"].to_numpy()[prod_idx] * qty * (1 - disc)).round(2)
    payments = pd.DataFrame({
        "payment_id": [f"PAY{100001 + i}" for i in range(n_o)], "order_id": orders["order_id"],
        "payment_date": (odate + pd.to_timedelta(rng.integers(0, 2, n_o), unit="D")).strftime("%Y-%m-%d"),
        "payment_method": method, "amount": amount,
        "payment_status": np.where(status == "Cancelled", "Failed", "Success"),
    })
    ret = np.flatnonzero(status == "Returned")
    returns = pd.DataFrame({
        "return_id": [f"RET{1001 + i}" for i in range(len(ret))], "order_id": orders["order_id"].to_numpy()[ret],
        "return_date": (odate[ret] + pd.to_timedelta(rng.integers(2, 15, len(ret)), unit="D")).strftime("%Y-%m-%d"),
        "return_reason": rng.choice(["Defective", "Wrong Item", "Size Issue", "Not as Described", "Changed Mind", "Late Delivery"], len(ret)),
        "refund_amount": amount[ret],
    })

    has_c = rng.random(n_s) > 0.2
    pages = rng.poisson(4, n_s) + 1
    cart = rng.random(n_s) < np.where(pages > 3, 0.30, 0.10)
    sessions = pd.DataFrame({
        "session_id": [f"S{1000001 + i}" for i in range(n_s)],
        "customer_id": np.where(has_c, customers["customer_id"].to_numpy()[rng.integers(0, n_c, n_s)], None),
        "session_date": (START + pd.to_timedelta(rng.integers(0, days + 1, n_s), unit="D")).strftime("%Y-%m-%d"),
        "channel": rng.choice(["Google Ads", "Instagram", "Facebook", "Email", "Affiliate", "Organic"], n_s, p=[0.22, 0.18, 0.15, 0.15, 0.12, 0.18]),
        "device": rng.choice(["Mobile", "Desktop", "Tablet"], n_s, p=[0.62, 0.30, 0.08]),
        "pages_viewed": pages, "session_duration": rng.gamma(2, 90, n_s).round(1),
        "added_to_cart": cart, "purchased": cart & (rng.random(n_s) < 0.32),
    })
    return {"customers": customers, "products": products, "orders": orders, "payments": payments, "returns": returns,
            "marketing_campaigns": real["marketing_campaigns"], "website_sessions": sessions}


def build_database(url: str, scale: int, log=print) -> dict:
    """Create schema, load data, populate rfm/risk, ANALYZE. Returns row counts."""
    sys.path.insert(0, str(SRC_DIR))
    import rfm, churn  # noqa: E402  (real analytics code)

    frames = real_frames() if scale == 1 else synth_frames(scale)
    engine = create_engine(url)
    sql = (BASE_DIR / "sql" / "00_schema.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for stmt in sql.split(";"):
            if stmt.strip():
                conn.execute(text(stmt))
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        for t in LOAD_ORDER:
            buf = io.StringIO()
            frames[t].to_csv(buf, index=False, header=False)
            buf.seek(0)
            cols = ", ".join(frames[t].columns)
            cur.copy_expert(f"COPY {t} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '')", buf)
        raw.commit()
    finally:
        raw.close()
    with engine.begin() as conn:
        rfm.compute_rfm(conn).to_sql("customer_rfm", conn, if_exists="append", index=False)
        churn.compute_risk(conn).to_sql("customer_risk", conn, if_exists="append", index=False)
    raw = engine.raw_connection()
    raw.set_isolation_level(0)
    raw.cursor().execute("VACUUM ANALYZE")
    raw.close()
    with engine.connect() as conn:
        counts = {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in LOAD_ORDER + ["customer_rfm", "customer_risk"]}
        counts["_db_bytes"] = conn.execute(text("SELECT pg_database_size(current_database())")).scalar()
    engine.dispose()
    log(f"  scale {scale}: {counts}")
    return counts
