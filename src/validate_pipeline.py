"""
End-to-end validation of the CommerceIQ data pipeline.

What it does
------------
1. Runs the FULL pipeline (src/run_all.py) twice. Each run happens in an isolated
   copy of src/ + sql/ against a brand-new, throwaway Postgres 16 container, so
   (a) the database really is clean, (b) nothing in your repo or in any real
   database (e.g. the Neon one in .env) is touched.
2. Snapshots every run: file hashes, per-table row counts, per-table row checksums
   and per-column aggregates, and compares the two runs.
3. Asserts integrity on the loaded database: primary-key uniqueness, foreign-key
   integrity, valid dates, allowed quantity / price / discount / age ranges.
4. Scores every injected data-quality issue against the generator's ground truth
   (data/ground_truth/, written by generate_data.py): how many were injected,
   how many the cleaning report says it detected, and - measured independently,
   by comparing cleaned values to the pre-injection truth - how many were
   recovered exactly, neutralised by a documented placeholder/imputation,
   dropped by design, or left unresolved / damaged.
5. Proves cleaning neither silently removes legitimate records nor rewrites valid
   values: every truth record missing from the output must be explained by a
   logged drop, and every cell that is not an injected cell must equal the truth.

Output: reports/validation_report.md (human-readable) and
        reports/validation_results.json (machine-readable).

Usage (from the repo root, Docker Desktop running):
    venv\\Scripts\\python.exe src\\validate_pipeline.py [--keep] [--runs 2]

Exit code is non-zero if any error-severity check fails.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
REPORT_MD = BASE_DIR / "reports" / "validation_report.md"
REPORT_JSON = BASE_DIR / "reports" / "validation_results.json"

PG_IMAGE = "postgres:16"

TABLES = ["customers", "products", "orders", "payments", "returns", "marketing_campaigns", "website_sessions"]
ANALYTICS_TABLES = ["customer_rfm", "customer_risk", "monthly_revenue_forecast"]
PK = {
    "customers": "customer_id", "products": "product_id", "orders": "order_id", "payments": "payment_id",
    "returns": "return_id", "marketing_campaigns": "campaign_id", "website_sessions": "session_id",
    "customer_rfm": "customer_id", "customer_risk": "customer_id", "monthly_revenue_forecast": "forecast_month",
}
FKS = [  # child, child col, parent, parent col
    ("orders", "customer_id", "customers", "customer_id"),
    ("orders", "product_id", "products", "product_id"),
    ("payments", "order_id", "orders", "order_id"),
    ("returns", "order_id", "orders", "order_id"),
    ("website_sessions", "customer_id", "customers", "customer_id"),
    ("customer_rfm", "customer_id", "customers", "customer_id"),
    ("customer_risk", "customer_id", "customers", "customer_id"),
]

# --- how each injected issue is expected to be resolved -----------------------
DROP_ISSUES = {"ORD_INVALID_DATE", "ORD_ORPHAN_CUSTOMER", "ORD_ORPHAN_PRODUCT"}  # row removed by design
PLACEHOLDER = {"CUST_CITY_MISSING": "Unknown", "PROD_BRAND_MISSING": "Unknown", "SESS_DEVICE_MISSING": "Unknown"}
IMPUTED_AGE = {"CUST_AGE_MISSING", "CUST_AGE_OUTLIER"}
# Cells whose true value the cleaner cannot know -> allowed to differ from truth.
UNRECOVERABLE = {"CUST_AGE_MISSING", "CUST_AGE_OUTLIER", "CUST_CITY_MISSING", "PROD_BRAND_MISSING",
                 "SESS_DEVICE_MISSING"}

# issue -> (table section in the cleaning report, regex whose group(1) is the detected count)
DETECTION_PATTERNS = {
    "CUST_DUPLICATE_ROWS": ("customers", r"Removed (\d+) exact duplicate rows"),
    "CUST_AGE_OUTLIER": ("customers", r"Treated (\d+) impossible age values"),
    "CUST_AGE_MISSING": ("customers", r"imputed all (\d+) missing ages"),   # includes the outliers -> derived below
    "CUST_STATE_CASING": ("customers", r"Normalized (\d+) inconsistent state"),
    "CUST_CITY_MISSING": ("customers", r"Filled (\d+) missing city"),
    "PROD_CATEGORY_CASING": ("products", r"Standardized (\d+) category values"),
    "PROD_BRAND_MISSING": ("products", r"Filled (\d+) missing brand"),
    "ORD_DUPLICATE_ROWS": ("orders", r"Removed (\d+) exact duplicate rows"),
    "ORD_NEGATIVE_QTY": ("orders", r"Fixed (\d+) negative quantity"),
    "ORD_INVALID_DATE": ("orders", r"Dropped (\d+) rows with invalid"),
    "ORD_ORPHAN_CUSTOMER": ("orders", r"Dropped (\d+) rows with an order customer_id"),
    "ORD_ORPHAN_PRODUCT": ("orders", r"Dropped (\d+) rows with an order product_id"),
    "PAY_DUPLICATE_PER_ORDER": ("payments", r"Removed (\d+) duplicate payment rows"),
    "PAY_AMOUNT_MISSING": ("payments", r"Recomputed (\d+) missing amount"),
    "RET_NEGATIVE_REFUND": ("returns", r"Fixed (\d+) negative refund_amount"),
    "SESS_DEVICE_MISSING": ("website_sessions", r"Filled (\d+) missing device"),
}


# =============================================================================
# small helpers
# =============================================================================

def log(msg=""):
    print(msg, flush=True)


def sha256_file(path: Path, strip_generated_line=False) -> str:
    data = path.read_bytes()
    if strip_generated_line:
        data = b"\n".join(l for l in data.split(b"\n") if b"Generated " not in l)
    return hashlib.sha256(data).hexdigest()


def norm(v):
    """Normalise a CSV cell for value comparison: '' -> None, numbers -> rounded float, else stripped str."""
    if v is None:
        return None
    v = str(v).strip()
    if v == "" or v.lower() == "nan":
        return None
    try:
        return round(float(v), 4)
    except ValueError:
        return v


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 0.005
    return a == b


def load_str(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def md_table(headers, rows) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


class Checks:
    def __init__(self):
        self.items = []

    def add(self, category, name, passed, detail="", severity="error"):
        self.items.append({"category": category, "name": name, "passed": bool(passed),
                           "detail": detail, "severity": severity})
        flag = "PASS" if passed else ("FAIL" if severity == "error" else "WARN")
        log(f"  [{flag}] {category}: {name}" + (f"  ({detail})" if detail and not passed else ""))

    def failed(self, severity="error"):
        return [c for c in self.items if not c["passed"] and c["severity"] == severity]


# =============================================================================
# throwaway Postgres + isolated pipeline run
# =============================================================================

def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


def start_postgres(tag: str):
    name = f"commerceiq_validation_{tag}_{os.getpid()}"
    docker("run", "-d", "--rm", "--name", name, "-e", "POSTGRES_USER=validate", "-e", "POSTGRES_PASSWORD=validate",
           "-e", "POSTGRES_DB=validate", "-p", "127.0.0.1::5432", PG_IMAGE)
    port = docker("port", name, "5432/tcp").stdout.strip().splitlines()[0].rsplit(":", 1)[1]
    url = f"postgresql+psycopg2://validate:validate@127.0.0.1:{port}/validate"
    engine = create_engine(url)
    for _ in range(60):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            break
        except Exception:
            time.sleep(1)
    else:
        docker("stop", name, check=False)
        raise RuntimeError("Postgres container did not become ready")
    return name, url, engine


def stop_postgres(name: str):
    docker("stop", "-t", "2", name, check=False)


def run_pipeline(run_idx: int, db_url: str, keep: bool):
    wd = Path(tempfile.mkdtemp(prefix=f"ciq_validate_run{run_idx}_"))
    shutil.copytree(SRC_DIR, wd / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(BASE_DIR / "sql", wd / "sql")
    (wd / "reports").mkdir()
    decisions = BASE_DIR / "reports" / "decisions_log.md"
    shutil.copy(decisions, wd / "reports" / "decisions_log.md")
    log_len_before = len((wd / "reports" / "decisions_log.md").read_text(encoding="utf-8"))

    env = dict(os.environ, DATABASE_URL=db_url, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    for k in [k for k in env if k.startswith("POSTGRES_")]:
        env.pop(k)
    t0 = time.time()
    proc = subprocess.run([sys.executable, str(wd / "src" / "run_all.py")], cwd=wd / "src", env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    elapsed = time.time() - t0
    (wd / "pipeline.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"run {run_idx}: pipeline failed (exit {proc.returncode}); see {wd / 'pipeline.log'}\n"
                           + proc.stdout[-1500:] + proc.stderr[-1500:])
    full_log = (wd / "reports" / "decisions_log.md").read_text(encoding="utf-8")
    return {"workdir": wd, "elapsed_s": round(elapsed, 1), "cleaning_report": full_log[log_len_before:],
            "keep": keep}


# =============================================================================
# snapshot
# =============================================================================

def snapshot_files(wd: Path) -> dict:
    out = {}
    for sub in ["data/raw", "data/ground_truth", "data/cleaned", "powerbi/star_schema_export", "reports/figures"]:
        for p in sorted((wd / sub).glob("*")):
            if p.is_file():
                out[f"{sub}/{p.name}"] = sha256_file(p)
    insights = wd / "reports" / "business_insights.md"
    if insights.exists():
        out["reports/business_insights.md"] = sha256_file(insights, strip_generated_line=True)
    return out


def snapshot_db(engine) -> dict:
    snap = {}
    with engine.connect() as conn:
        for table in TABLES + ANALYTICS_TABLES:
            cols = conn.execute(text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=:t ORDER BY ordinal_position"), {"t": table}).fetchall()
            cols = [(c, d) for c, d in cols if c != "computed_at"]  # wall-clock column, not data
            collist = ", ".join(f'"{c}"' for c, _ in cols)
            pk = PK[table]
            rows, md5 = conn.execute(text(
                f"SELECT COUNT(*), md5(COALESCE(string_agg(t::text, '|' ORDER BY t.\"{pk}\"), '')) "
                f"FROM (SELECT {collist} FROM {table}) t")).fetchone()
            entry = {"rows": int(rows), "row_checksum": md5, "aggregates": {}}
            for c, d in cols:
                if d in ("integer", "bigint", "numeric", "smallint", "double precision"):
                    v = conn.execute(text(f'SELECT SUM("{c}")::text FROM {table}')).scalar()
                elif d == "boolean":
                    v = conn.execute(text(f'SELECT COUNT(*) FILTER (WHERE "{c}")::text FROM {table}')).scalar()
                elif d == "date":
                    v = conn.execute(text(f'SELECT MIN("{c}")::text || \'..\' || MAX("{c}")::text FROM {table}')).scalar()
                else:
                    continue
                entry["aggregates"][c] = v
            snap[table] = entry
    return snap


# =============================================================================
# cleaning-report parsing
# =============================================================================

def parse_cleaning_report(report: str) -> dict:
    sections, current = {}, None
    for line in report.splitlines():
        m = re.match(r"### (\w+)", line)
        if m:
            current = m.group(1)
            sections[current] = []
        elif current and line.startswith("- "):
            sections[current].append(line[2:])
    return sections


def detected_counts(sections: dict) -> dict:
    out = {}
    for issue, (table, pattern) in DETECTION_PATTERNS.items():
        val = None
        for line in sections.get(table, []):
            m = re.search(pattern, line)
            if m:
                val = int(m.group(1))
                break
        out[issue] = val
    if out["CUST_AGE_MISSING"] is not None and out["CUST_AGE_OUTLIER"] is not None:
        out["CUST_AGE_MISSING"] -= out["CUST_AGE_OUTLIER"]  # report's total includes the outliers
    return out


def report_row_accounting(sections: dict) -> dict:
    """raw - (removed + dropped) must equal cleaned, using only numbers printed in the report."""
    out = {}
    for table, lines in sections.items():
        raw = cleaned = None
        removed = 0
        for line in lines:
            if m := re.match(r"Raw row count: (\d+)", line):
                raw = int(m.group(1))
            elif m := re.match(r"Cleaned row count: (\d+)", line):
                cleaned = int(m.group(1))
            elif m := re.match(r"(?:Removed|Dropped) (\d+)", line):
                removed += int(m.group(1))
            else:
                for m in re.finditer(r"dropped (\d+) rows", line):
                    removed += int(m.group(1))
        out[table] = {"raw": raw, "removed": removed, "cleaned": cleaned}
    return out


# =============================================================================
# integrity checks (database + cleaned CSVs)
# =============================================================================

def scalar(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def integrity_checks(checks: Checks, engine, wd: Path, manifest: dict, truth: dict, run: int):
    cat = f"run{run}"
    contract = manifest["contract"]
    today = manifest["today"]
    hs = manifest["history_start"]
    counts = {t: scalar(engine, f"SELECT COUNT(*) FROM {t}") for t in TABLES + ANALYTICS_TABLES}

    # --- primary keys -------------------------------------------------------
    for t in TABLES + ANALYTICS_TABLES:
        pk = PK[t]
        dup = scalar(engine, f'SELECT COUNT(*) - COUNT(DISTINCT "{pk}") FROM {t}')
        nul = scalar(engine, f'SELECT COUNT(*) FROM {t} WHERE "{pk}" IS NULL')
        checks.add(cat, f"PK unique & non-null: {t}.{pk}", dup == 0 and nul == 0, f"dupes={dup} nulls={nul}")
    for t in TABLES:  # same property on the cleaned CSV, before the database's constraints could mask it
        df = pd.read_csv(wd / "data" / "cleaned" / f"{t}.csv", usecols=[PK[t]])
        checks.add(cat, f"cleaned CSV key unique: {t}.{PK[t]}", df[PK[t]].is_unique, f"dupes={int(df[PK[t]].duplicated().sum())}")
    # business-level uniqueness the schema does NOT enforce
    for t, col in [("payments", "order_id"), ("returns", "order_id")]:
        extra = scalar(engine, f"SELECT COUNT(*) - COUNT(DISTINCT {col}) FROM {t}")
        checks.add(cat, f"one {t[:-1]} per order ({t}.{col} unique)", extra == 0, f"extra rows={extra}")

    # --- foreign keys -------------------------------------------------------
    for child, ccol, parent, pcol in FKS:
        orphans = scalar(engine, f'SELECT COUNT(*) FROM {child} c LEFT JOIN {parent} p ON c."{ccol}" = p."{pcol}" '
                                 f'WHERE c."{ccol}" IS NOT NULL AND p."{pcol}" IS NULL')
        checks.add(cat, f"FK integrity: {child}.{ccol} -> {parent}.{pcol}", orphans == 0, f"orphans={orphans}")
    n_fk = scalar(engine, "SELECT COUNT(*) FROM pg_constraint WHERE contype='f'")
    checks.add(cat, "database enforces foreign keys (pg_constraint)", n_fk >= len(FKS), f"{n_fk} FK constraints")
    no_pay = scalar(engine, "SELECT COUNT(*) FROM orders o WHERE NOT EXISTS (SELECT 1 FROM payments p WHERE p.order_id=o.order_id)")
    checks.add(cat, "every order has a payment", no_pay == 0, f"orders without payment={no_pay}")
    ret_mis = scalar(engine, """SELECT COUNT(*) FROM orders o FULL JOIN returns r ON r.order_id=o.order_id
                                WHERE (o.order_status='Returned') <> (r.return_id IS NOT NULL)""")
    checks.add(cat, "returns <-> orders with status 'Returned' match 1:1", ret_mis == 0, f"mismatches={ret_mis}")

    # --- valid dates --------------------------------------------------------
    for t in TABLES:
        for col in {"customers": ["signup_date"], "orders": ["order_date"], "payments": ["payment_date"],
                    "returns": ["return_date"], "marketing_campaigns": ["start_date", "end_date"],
                    "website_sessions": ["session_date"]}.get(t, []):
            ser = pd.read_csv(wd / "data" / "cleaned" / f"{t}.csv", usecols=[col], dtype=str, keep_default_na=False)[col]
            bad = int(pd.to_datetime(ser, format="%Y-%m-%d", errors="coerce").isna().sum())
            checks.add(cat, f"cleaned CSV dates strictly parse (YYYY-MM-DD): {t}.{col}", bad == 0, f"unparseable={bad}")
    date_rules = [
        ("orders.order_date within [history_start, today]",
         f"SELECT COUNT(*) FROM orders WHERE order_date < DATE '{hs}' OR order_date > DATE '{today}'", "error"),
        ("customers.signup_date within [history_start-200d, today]",
         f"SELECT COUNT(*) FROM customers WHERE signup_date < DATE '{hs}' - {contract['signup_window_days_before_history_start']} "
         f"OR signup_date > DATE '{today}'", "error"),
        ("website_sessions.session_date within [history_start, today]",
         f"SELECT COUNT(*) FROM website_sessions WHERE session_date < DATE '{hs}' OR session_date > DATE '{today}'", "error"),
        ("marketing_campaigns: start in window and end >= start",
         f"SELECT COUNT(*) FROM marketing_campaigns WHERE end_date < start_date OR start_date < DATE '{hs}' "
         f"OR start_date > DATE '{today}'", "error"),
        ("payments.payment_date is 0-1 day after its order",
         "SELECT COUNT(*) FROM payments p JOIN orders o USING(order_id) WHERE p.payment_date - o.order_date NOT BETWEEN 0 AND 1", "error"),
        ("returns.return_date is 2-14 days after its order",
         "SELECT COUNT(*) FROM returns r JOIN orders o USING(order_id) WHERE r.return_date - o.order_date NOT BETWEEN 2 AND 14", "error"),
        ("no payment dated after the dataset's 'today'",
         f"SELECT COUNT(*) FROM payments WHERE payment_date > DATE '{today}'", "warning"),
        ("no return dated after the dataset's 'today'",
         f"SELECT COUNT(*) FROM returns WHERE return_date > DATE '{today}'", "warning"),
    ]
    for name, sql, sev in date_rules:
        bad = scalar(engine, sql)
        checks.add(cat, f"valid dates: {name}", bad == 0, f"violations={bad}", severity=sev)

    # --- value ranges -------------------------------------------------------
    q = contract["quantity_values"]
    disc = ",".join(str(d) for d in contract["discount_values"])
    lo_age, hi_age = contract["age_range"]
    cat_ranges = " UNION ALL ".join(f"SELECT '{c}' AS category, {lo}::numeric AS lo, {hi}::numeric AS hi"
                                    for c, (lo, hi) in contract["category_price_ranges"].items())
    truth_states = sorted(set(truth["customers"]["state"]))
    truth_cities = sorted(set(truth["customers"]["city"]))
    truth_brands = sorted(set(truth["products"]["brand"].replace("", pd.NA).dropna()))
    truth_devices = sorted(set(truth["website_sessions"]["device"].replace("", pd.NA).dropna()))
    sql_list = lambda xs: ",".join("'" + x.replace("'", "''") + "'" for x in xs)
    m_lo, m_hi = contract["markup_range"]
    range_rules = [
        (f"orders.quantity in {q}", f"SELECT COUNT(*) FROM orders WHERE quantity NOT IN ({','.join(map(str, q))})"),
        (f"orders.discount in {{{disc}}}", f"SELECT COUNT(*) FROM orders WHERE discount NOT IN ({disc})"),
        ("orders.shipping_cost within [0,150]", "SELECT COUNT(*) FROM orders WHERE shipping_cost < 0 OR shipping_cost > 150"),
        ("orders.order_status allowed", f"SELECT COUNT(*) FROM orders WHERE order_status NOT IN ({sql_list(contract['allowed_order_statuses'])})"),
        (f"customers.age in [{lo_age},{hi_age}]", f"SELECT COUNT(*) FROM customers WHERE age IS NULL OR age < {lo_age} OR age > {hi_age}"),
        ("customers.state is a known state", f"SELECT COUNT(*) FROM customers WHERE state NOT IN ({sql_list(truth_states)})"),
        ("customers.city is a known city or 'Unknown'", f"SELECT COUNT(*) FROM customers WHERE city NOT IN ({sql_list(truth_cities + ['Unknown'])})"),
        ("products.category is canonical", f"SELECT COUNT(*) FROM products WHERE category NOT IN ({sql_list(contract['canonical_categories'])})"),
        ("products.brand is a known brand or 'Unknown'", f"SELECT COUNT(*) FROM products WHERE brand NOT IN ({sql_list(truth_brands + ['Unknown'])})"),
        ("products.unit_cost within category price range",
         f"SELECT COUNT(*) FROM products p JOIN ({cat_ranges}) r USING(category) WHERE p.unit_cost < r.lo OR p.unit_cost > r.hi * 0.7"),
        (f"products.selling_price = unit_cost x [{m_lo},{m_hi}]",
         f"SELECT COUNT(*) FROM products WHERE selling_price < ROUND(unit_cost * {m_lo}, 2) - 0.02 "
         f"OR selling_price > ROUND(unit_cost * {m_hi}, 2) + 0.02 OR unit_cost <= 0"),
        ("payments.amount = price x qty x (1-discount)",
         "SELECT COUNT(*) FROM payments p JOIN orders o USING(order_id) JOIN products pr USING(product_id) "
         "WHERE p.amount IS NULL OR p.amount <= 0 OR ABS(p.amount - ROUND(pr.selling_price * o.quantity * (1 - o.discount), 2)) > 0.011"),
        ("returns.refund_amount = price x qty x (1-discount)",
         "SELECT COUNT(*) FROM returns r JOIN orders o USING(order_id) JOIN products pr USING(product_id) "
         "WHERE r.refund_amount IS NULL OR r.refund_amount <= 0 OR ABS(r.refund_amount - ROUND(pr.selling_price * o.quantity * (1 - o.discount), 2)) > 0.011"),
        ("marketing: spend>=0, conversions<=clicks<=impressions, Organic spend=0",
         "SELECT COUNT(*) FROM marketing_campaigns WHERE spend < 0 OR conversions > clicks OR clicks > impressions "
         "OR (channel='Organic' AND spend <> 0)"),
        ("sessions: pages>=1, duration>=0, purchased => added_to_cart, device known/'Unknown'",
         f"SELECT COUNT(*) FROM website_sessions WHERE pages_viewed < 1 OR session_duration < 0 "
         f"OR (purchased AND NOT added_to_cart) OR device NOT IN ({sql_list(truth_devices + ['Unknown'])})"),
    ]
    for name, sql in range_rules:
        bad = scalar(engine, sql)
        checks.add(cat, f"allowed range: {name}", bad == 0, f"violations={bad}")

    # --- analytics layer sanity ---------------------------------------------
    checks.add(cat, "customer_risk has one row per customer", counts["customer_risk"] == counts["customers"],
               f"{counts['customer_risk']} vs {counts['customers']}")
    return counts


def load_fidelity_checks(checks: Checks, engine, wd: Path, run: int):
    """The loader must not alter values: CSV aggregates == database aggregates."""
    cat = f"run{run}"
    for t in TABLES:
        csv = pd.read_csv(wd / "data" / "cleaned" / f"{t}.csv")
        rows = scalar(engine, f"SELECT COUNT(*) FROM {t}")
        problems = [] if rows == len(csv) else [f"rows {len(csv)} vs {rows}"]
        for col in csv.columns:
            s = csv[col]
            if pd.api.types.is_bool_dtype(s):
                db = scalar(engine, f'SELECT COUNT(*) FILTER (WHERE "{col}") FROM {t}')
                if db != int(s.sum()):
                    problems.append(f"{col}: true-count {int(s.sum())} vs {db}")
            elif pd.api.types.is_numeric_dtype(s):
                db = float(scalar(engine, f'SELECT COALESCE(SUM("{col}"),0) FROM {t}'))
                if abs(db - float(s.sum())) > 0.01 + 1e-9 * abs(db):
                    problems.append(f"{col}: sum {float(s.sum()):.2f} vs {db:.2f}")
            elif col.endswith("_date"):
                dbr = scalar(engine, f'SELECT MIN("{col}")::text || \'..\' || MAX("{col}")::text FROM {t}')
                sr = f"{s.dropna().astype(str).min()}..{s.dropna().astype(str).max()}"
                if dbr != sr:
                    problems.append(f"{col}: range {sr} vs {dbr}")
        checks.add(cat, f"load fidelity (cleaned CSV == DB rows & column aggregates): {t}", not problems, "; ".join(problems))


# =============================================================================
# ground-truth scoring
# =============================================================================

def drop_keys_by_design(manifest: dict, raw: dict) -> dict:
    """Keys that SHOULD disappear: orders hit by a drop-type issue, and everything hanging off them."""
    orders = {k for inj in manifest["injections"] if inj["issue_id"] in DROP_ISSUES for k in inj["keys"]}
    # an order id is only fully gone if no surviving copy is valid - all copies share the injected cell
    pays = set(raw["payments"].loc[raw["payments"]["order_id"].isin(orders), "payment_id"])
    rets = set(raw["returns"].loc[raw["returns"]["order_id"].isin(orders), "return_id"])
    return {"orders": orders, "payments": pays, "returns": rets}


def score_issues(manifest, raw, clean, detected, expected_drops):
    rows = []
    for inj in manifest["injections"]:
        issue, table, key_col = inj["issue_id"], inj["table"], inj["key_col"]
        c = clean[table]
        status = Counter()
        if inj["kind"] == "cell":
            cidx = c.drop_duplicates(key_col).set_index(key_col)
            for key, orig, corr in zip(inj["keys"], inj["original"], inj["corrupted"]):
                if key not in cidx.index:
                    status["dropped" if issue in DROP_ISSUES else "collateral"] += 1
                    continue
                val, o, k = norm(cidx.at[key, inj["column"]]), norm(orig), norm(corr)
                if issue in DROP_ISSUES:
                    status["unresolved"] += 1
                # Placeholder/imputed cells are NEUTRALISED even if the stand-in happens to equal the
                # true value (e.g. median age 33 matching one customer's real age): that is luck, not recovery.
                elif issue in PLACEHOLDER and val == PLACEHOLDER[issue]:
                    status["neutralized"] += 1
                elif issue in IMPUTED_AGE and isinstance(val, float) and 18 <= val <= 65:
                    status["neutralized"] += 1
                elif same(val, o):
                    status["recovered"] += 1
                elif same(val, k):
                    status["unresolved"] += 1
                else:
                    status["damaged"] += 1
        else:  # duplicate rows
            if issue == "PAY_DUPLICATE_PER_ORDER":
                per_order = c["order_id"].value_counts()
                raw_orders = raw["payments"].set_index("payment_id")["order_id"]
                present = set(c["payment_id"])
                for key in inj["keys"]:
                    if key in present:
                        status["unresolved"] += 1
                    elif per_order.get(raw_orders[key], 0) == 1:
                        status["recovered"] += 1
                    else:
                        status["dropped"] += 1  # whole order was dropped by design
            else:
                counts = c[key_col].value_counts()
                for key in inj["keys"]:
                    n = int(counts.get(key, 0))
                    if n == 1:
                        status["recovered"] += 1
                    elif n > 1:
                        status["unresolved"] += 1
                    elif key in expected_drops.get(table, set()):
                        status["dropped"] += 1
                    else:
                        status["collateral"] += 1
        det = detected.get(issue)
        rows.append({"issue_id": issue, "table": table, "kind": inj["kind"], "intentional": inj["intentional"],
                     "nominal": inj["nominal"], "effective": inj["effective"], "detected": det,
                     "recovered": status["recovered"], "neutralized": status["neutralized"],
                     "dropped": status["dropped"], "collateral": status["collateral"],
                     "unresolved": status["unresolved"], "damaged": status["damaged"], "note": inj.get("note", "")})
    return rows


def fidelity_vs_truth(checks, manifest, truth, clean, expected_drops):
    """No silent record loss, no phantom records, no unexpected value changes."""
    cat = "ground truth"
    unrecoverable = set()
    for inj in manifest["injections"]:
        if inj["issue_id"] in UNRECOVERABLE:
            for k in inj["keys"]:
                unrecoverable.add((inj["table"], k, inj["column"]))
    summary = {}
    for t in TABLES:
        key = PK[t]
        tr, cl = truth[t], clean[t].drop_duplicates(key)
        tkeys, ckeys = set(tr[key]), set(cl[key])
        lost = tkeys - ckeys
        # truth payments include the (unintended) duplicate-per-order rows; those SHOULD vanish
        dup_expected = set()
        if t == "payments":
            dup_expected = {k for inj in manifest["injections"] if inj["issue_id"] == "PAY_DUPLICATE_PER_ORDER" for k in inj["keys"]}
        unexplained = lost - expected_drops.get(t, set()) - dup_expected
        phantom = ckeys - tkeys
        checks.add(cat, f"no unexplained record loss: {t}", not unexplained,
                   f"truth={len(tkeys)} kept={len(tkeys & ckeys)} lost-by-design={len(lost) - len(unexplained)} unexplained={len(unexplained)}")
        checks.add(cat, f"no phantom records: {t}", not phantom, f"phantom={len(phantom)}")
        tt, cc = tr.set_index(key), cl.set_index(key)
        common = tt.index.intersection(cc.index)
        unexpected, expected_diffs, cells = [], 0, 0
        for col in tt.columns:
            tv = tt.loc[common, col].map(norm)
            cv = cc.loc[common, col].map(norm)
            for k, a, b in zip(common, tv, cv):
                cells += 1
                if not same(a, b):
                    if (t, k, col) in unrecoverable:
                        expected_diffs += 1
                    else:
                        unexpected.append((k, col, a, b))
        checks.add(cat, f"no valid value altered (cleaned == truth outside injected cells): {t}",
                   not unexpected, f"cells compared={cells} unexpected diffs={len(unexpected)} "
                                   f"sample={unexpected[:3]}")
        summary[t] = {"truth_rows": len(tkeys), "kept": len(tkeys & ckeys), "lost_by_design": len(lost) - len(unexplained),
                      "unexplained_loss": len(unexplained), "phantom": len(phantom), "cells_compared": cells,
                      "unrecoverable_cells_differing": expected_diffs, "unexpected_diffs": len(unexpected)}
    return summary


def lost_business_value(truth, clean, expected_drops):
    tr = truth["orders"].merge(truth["products"][["product_id", "selling_price"]], on="product_id")
    tr["revenue"] = tr["quantity"].astype(float) * tr["selling_price"].astype(float) * (1 - tr["discount"].astype(float))
    lost = tr[~tr["order_id"].isin(clean["orders"]["order_id"])]
    return {"orders_lost": int(len(lost)), "orders_total": int(len(tr)),
            "revenue_lost": round(float(lost["revenue"].sum()), 2), "revenue_total": round(float(tr["revenue"].sum()), 2)}


# =============================================================================
# main
# =============================================================================

def compare_snapshots(a: dict, b: dict) -> dict:
    diffs = []
    for k in sorted(set(a["files"]) | set(b["files"])):
        if a["files"].get(k) != b["files"].get(k):
            diffs.append(f"file {k}")
    for t in TABLES + ANALYTICS_TABLES:
        x, y = a["db"][t], b["db"][t]
        if x["rows"] != y["rows"]:
            diffs.append(f"{t} row count {x['rows']} vs {y['rows']}")
        if x["row_checksum"] != y["row_checksum"]:
            diffs.append(f"{t} row checksum")
        for col in sorted(set(x["aggregates"]) | set(y["aggregates"])):
            if x["aggregates"].get(col) != y["aggregates"].get(col):
                diffs.append(f"{t}.{col} aggregate {x['aggregates'].get(col)} vs {y['aggregates'].get(col)}")
    if a["cleaning_report"] != b["cleaning_report"]:
        diffs.append("cleaning report text")
    return {"identical": not diffs, "differences": diffs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--keep", action="store_true", help="keep the temp work dirs (default: delete)")
    args = ap.parse_args()

    if docker("info", check=False).returncode != 0:
        sys.exit("Docker is not running. Start Docker Desktop and retry.")

    checks = Checks()
    runs, counts_by_run = [], []
    started = datetime.now()
    for i in range(1, args.runs + 1):
        log(f"\n{'=' * 70}\n RUN {i}: fresh Postgres container -> full pipeline\n{'=' * 70}")
        name, url, engine = start_postgres(f"run{i}")
        try:
            n_tables = scalar(engine, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'")
            checks.add(f"run{i}", "database is empty before the run", n_tables == 0, f"tables={n_tables}")
            try:
                res = run_pipeline(i, url, args.keep)
            except RuntimeError as exc:
                checks.add(f"run{i}", "full pipeline completes without error", False, str(exc)[:400])
                log(f"\nPipeline stage failed; validation cannot continue.\n{exc}")
                sys.exit(1)
            log(f"  pipeline finished in {res['elapsed_s']}s ({res['workdir']})")
            res["files"] = snapshot_files(res["workdir"])
            res["db"] = snapshot_db(engine)
            wd = res["workdir"]
            manifest = json.loads((wd / "data" / "ground_truth" / "manifest.json").read_text(encoding="utf-8"))
            truth = {t: load_str(wd / "data" / "ground_truth" / f"{t}.csv") for t in TABLES}
            res["counts"] = integrity_checks(checks, engine, wd, manifest, truth, i)
            load_fidelity_checks(checks, engine, wd, i)
            res["manifest"] = manifest
            res["truth"] = truth
            res["raw"] = {t: load_str(wd / "data" / "raw" / f"{t}.csv") for t in TABLES}
            res["clean"] = {t: load_str(wd / "data" / "cleaned" / f"{t}.csv") for t in TABLES}
            runs.append(res)
        finally:
            engine.dispose()
            stop_postgres(name)

    # --- reproducibility ----------------------------------------------------
    log(f"\n{'=' * 70}\n RUN-TO-RUN COMPARISON\n{'=' * 70}")
    comparisons = []
    for j in range(1, len(runs)):
        cmp = compare_snapshots(runs[0], runs[j])
        comparisons.append(cmp)
        checks.add("reproducibility", f"run 1 and run {j + 1} produce identical outputs", cmp["identical"],
                   "; ".join(cmp["differences"][:5]))
    committed_raw_same = all(
        (BASE_DIR / "data" / "raw" / f"{t}.csv").exists()
        and sha256_file(BASE_DIR / "data" / "raw" / f"{t}.csv") == runs[0]["files"][f"data/raw/{t}.csv"] for t in TABLES)
    checks.add("reproducibility", "regenerated raw CSVs are byte-identical to the committed data/raw/", committed_raw_same)

    # --- ground-truth scoring (run 1; run 2 is identical if the check above passed) ----------
    r = runs[0]
    log(f"\n{'=' * 70}\n GROUND-TRUTH SCORING\n{'=' * 70}")
    sections = parse_cleaning_report(r["cleaning_report"])
    detected = detected_counts(sections)
    accounting = report_row_accounting(sections)
    for t, a in accounting.items():
        ok = a["raw"] is not None and a["raw"] - a["removed"] == a["cleaned"]
        checks.add("cleaning report", f"row accounting adds up (raw - removed/dropped = cleaned): {t}", ok,
                   f"{a['raw']} - {a['removed']} != {a['cleaned']}")
    for t in TABLES:
        n_csv = len(r["clean"][t])
        checks.add("cleaning report", f"report's cleaned count == rows in cleaned CSV: {t}",
                   accounting.get(t, {}).get("cleaned") == n_csv, f"report={accounting.get(t, {}).get('cleaned')} csv={n_csv}")
        checks.add("cleaning report", f"report's raw count == rows in raw CSV: {t}",
                   accounting.get(t, {}).get("raw") == len(r["raw"][t]), f"report={accounting.get(t, {}).get('raw')} csv={len(r['raw'][t])}")
    checks.add("ground truth", "manifest raw row counts match raw CSVs",
               all(r["manifest"]["raw_row_counts"][t] == len(r["raw"][t]) for t in TABLES))

    drops = drop_keys_by_design(r["manifest"], r["raw"])
    scorecard = score_issues(r["manifest"], r["raw"], r["clean"], detected, drops)
    fidelity = fidelity_vs_truth(checks, r["manifest"], r["truth"], r["clean"], drops)
    value_lost = lost_business_value(r["truth"], r["clean"], drops)

    for row in scorecard:
        ok_detect = row["detected"] == row["effective"] if row["detected"] is not None else False
        checks.add("detection", f"{row['issue_id']}: detected ({row['detected']}) == actually injected ({row['effective']})",
                   ok_detect, severity="error")
        bad = row["unresolved"] + row["damaged"] + row["collateral"]
        checks.add("resolution", f"{row['issue_id']}: all {row['effective']} resolved, none unresolved/damaged/collateral",
                   bad == 0, f"unresolved={row['unresolved']} damaged={row['damaged']} collateral={row['collateral']}")

    # --- age outlier / imputation side effects ------------------------------
    t_age = pd.to_numeric(r["truth"]["customers"]["age"]).astype(float)
    c_age = pd.to_numeric(r["clean"]["customers"]["age"]).astype(float)
    age_effect = {"truth_mean": round(float(t_age.mean()), 2), "clean_mean": round(float(c_age.mean()), 2),
                  "truth_std": round(float(t_age.std()), 2), "clean_std": round(float(c_age.std()), 2)}

    elapsed_total = round((datetime.now() - started).total_seconds())
    results = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "runs": [{"run": i + 1, "elapsed_s": x["elapsed_s"], "db": x["db"], "row_counts": x["counts"],
                  "files_hashed": len(x["files"])} for i, x in enumerate(runs)],
        "comparisons": comparisons, "scorecard": scorecard, "detected": detected, "fidelity": fidelity,
        "value_lost": value_lost, "age_effect": age_effect, "accounting": accounting,
        "checks": checks.items, "elapsed_total_s": elapsed_total,
    }
    REPORT_JSON.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    REPORT_MD.write_text(render_markdown(results, runs), encoding="utf-8")
    log(f"\nWrote {REPORT_MD.relative_to(BASE_DIR)} and {REPORT_JSON.relative_to(BASE_DIR)}")

    if not args.keep:
        for x in runs:
            shutil.rmtree(x["workdir"], ignore_errors=True)
    errors, warnings = checks.failed("error"), checks.failed("warning")
    total = len(checks.items)
    log(f"\n{total - len(errors) - len(warnings)}/{total} checks passed, {len(errors)} errors, {len(warnings)} warnings")
    sys.exit(1 if errors else 0)


# =============================================================================
# report rendering
# =============================================================================

def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=BASE_DIR, capture_output=True,
                              text=True).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def render_markdown(res: dict, runs: list) -> str:
    sc = [s for s in res["scorecard"] if s["intentional"]]
    unintended = [s for s in res["scorecard"] if not s["intentional"]]
    checks = res["checks"]
    n_pass = sum(c["passed"] for c in checks)
    errors = [c for c in checks if not c["passed"] and c["severity"] == "error"]
    warns = [c for c in checks if not c["passed"] and c["severity"] == "warning"]

    inj_total = sum(s["effective"] for s in sc)
    det_total = sum(s["detected"] or 0 for s in sc)
    rec = sum(s["recovered"] for s in sc)
    neu = sum(s["neutralized"] for s in sc)
    drp = sum(s["dropped"] for s in sc)
    bad = sum(s["unresolved"] + s["damaged"] + s["collateral"] for s in sc)
    nominal_total = sum(s["nominal"] for s in sc)
    identical = all(c["identical"] for c in res["comparisons"])
    vl = res["value_lost"]

    L = []
    L.append("# CommerceIQ — Pipeline Validation Report\n")
    L.append(f"_Auto-generated by `src/validate_pipeline.py` on {res['generated'][:10]} at commit `{git_head()}`. "
             f"Re-generate with `venv\\Scripts\\python.exe src\\validate_pipeline.py`. Do not edit by hand._\n")
    L.append("## 1. Verdict\n")
    L.append(md_table(["Measure", "Result"], [
        ["Full-pipeline runs, each on a brand-new empty Postgres 16 container", f"{len(res['runs'])} (wall time {res['runs'][0]['elapsed_s']}s / {res['runs'][-1]['elapsed_s']}s)"],
        ["Run 1 vs run 2: row counts, row-level checksums, column aggregates, output files", "**identical**" if identical else "**DIFFERENT — see §3**"],
        ["Automated checks passed", f"{n_pass} / {len(checks)} ({len(errors)} errors, {len(warns)} warnings)"],
        ["Injected data-quality issues (cells/rows actually corrupted)", f"{inj_total} across {len(sc)} issue types (the generator's own summary claims {nominal_total}; see §2)"],
        ["Detected per the cleaning report", f"{det_total}"],
        ["Recovered to the exact ground-truth value / de-duplicated", f"{rec}"],
        ["Neutralised with a documented placeholder or imputation (true value unrecoverable)", f"{neu}"],
        ["Dropped by design (row logged and removed)", f"{drp}"],
        ["Unresolved + damaged + collateral loss", f"**{bad}**"],
        ["Legitimate records lost without being logged", f"**{sum(f['unexplained_loss'] for f in res['fidelity'].values())}**"],
        ["Valid cells altered by cleaning (outside injected cells)", f"**{sum(f['unexpected_diffs'] for f in res['fidelity'].values())}** of {sum(f['cells_compared'] for f in res['fidelity'].values()):,} compared"],
    ]))
    L.append("")
    L.append(f"Legitimate orders removed *by design and logged* (invalid date / orphan FK): **{vl['orders_lost']} of "
             f"{vl['orders_total']:,}** ({vl['orders_lost'] / vl['orders_total']:.2%}), worth ₹{vl['revenue_lost']:,.2f} of "
             f"₹{vl['revenue_total']:,.2f} gross order value (price × qty × (1−discount), cancelled orders included) ({vl['revenue_lost'] / vl['revenue_total']:.2%}). These were real orders in the "
             f"ground truth whose key/date was corrupted; the cleaner cannot repair them, so it removes and reports them.\n")

    L.append("## 2. Injected issues vs. detected vs. resolved\n")
    L.append("*Nominal* = what the generator's own summary / the docs claim. *Injected* = cells/rows the manifest "
             "shows were **actually changed** (some injector variants are no-ops, so it can be lower). *Detected* = number "
             "in the cleaning report (`reports/decisions_log.md`). The remaining columns are measured independently by "
             "comparing the cleaned output to the pre-injection ground truth in `data/ground_truth/`.\n")
    hdr = ["Issue", "Table", "Nominal", "Injected", "Detected", "Recovered", "Neutralised", "Dropped (by design)", "Unresolved", "Damaged", "Collateral"]
    rows = [[s["issue_id"], s["table"], s["nominal"], s["effective"], "—" if s["detected"] is None else s["detected"],
             s["recovered"], s["neutralized"], s["dropped"], s["unresolved"], s["damaged"], s["collateral"]] for s in sc]
    rows.append(["**TOTAL**", "", f"**{nominal_total}**", f"**{inj_total}**", f"**{det_total}**", f"**{rec}**", f"**{neu}**",
                 f"**{drp}**", f"**{sum(s['unresolved'] for s in sc)}**", f"**{sum(s['damaged'] for s in sc)}**",
                 f"**{sum(s['collateral'] for s in sc)}**"])
    L.append(md_table(hdr, rows))
    L.append("")
    L.append("Column definitions: **Recovered** = cleaned value equals the true pre-injection value (negatives made positive, "
             "casing fixed, missing payment amounts recomputed, duplicates collapsed to one copy). **Neutralised** = the true "
             "value is unknowable from the data, so a documented stand-in was used (`'Unknown'`, or the median age) — the issue "
             "no longer breaks downstream logic, but information is *not* restored. **Dropped** = the row was removed and logged "
             "(expected for invalid dates and orphan keys). **Collateral** = a row lost for a reason other than its own issue.\n")
    for s in sc:
        if s["note"]:
            L.append(f"- `{s['issue_id']}` — {s['note']}.")
    L.append("")
    if unintended:
        L.append("### Defect found by this validation (not an intentional injection)\n")
        for s in unintended:
            L.append(f"- `{s['issue_id']}` ({s['table']}): the generator emits one payment per *order row*, so each of the "
                     f"{s['effective']} duplicated orders also produced a second payment with the same `order_id`. "
                     f"`drop_duplicates()` could not catch them (different `payment_id`). Before the fix, 20 orders were "
                     f"double-counted by any `SUM(amount)`. Now: detected {s['detected']}, removed {s['recovered']}, "
                     f"remaining {s['unresolved']}.")
        L.append("")

    L.append("## 3. Reproducibility — two full runs from a clean database\n")
    a, b = res["runs"][0]["db"], res["runs"][-1]["db"]
    key_aggs = {"orders": "quantity", "payments": "amount", "customers": "age", "returns": "refund_amount",
                "customer_rfm": "monetary", "monthly_revenue_forecast": "forecast_revenue"}
    rows = []
    for t in TABLES + ANALYTICS_TABLES:
        agg = key_aggs.get(t)
        va = a[t]["aggregates"].get(agg, "—") if agg else "—"
        vb = b[t]["aggregates"].get(agg, "—") if agg else "—"
        same_row = a[t]["rows"] == b[t]["rows"] and a[t]["row_checksum"] == b[t]["row_checksum"] and a[t]["aggregates"] == b[t]["aggregates"]
        rows.append([t, a[t]["rows"], b[t]["rows"], f"`{a[t]['row_checksum'][:10]}`", f"`{b[t]['row_checksum'][:10]}`",
                     f"SUM({agg}) = {va}" if agg else "—", "yes" if same_row and va == vb else "**NO**"])
    L.append(md_table(["Table", "Rows run 1", "Rows run 2", "Row checksum (md5) run 1", "run 2", "Aggregate (run 1)", "Identical"], rows))
    L.append("")
    L.append("Row checksum = md5 of every row of the table serialised and ordered by primary key (the wall-clock `computed_at` column is excluded). "
             "Every numeric/boolean/date column additionally has a `SUM` / true-count / `MIN..MAX` aggregate compared "
             "(see `reports/validation_results.json`).\n")
    n_files = res["runs"][0]["files_hashed"]
    L.append(f"Output files compared by SHA-256 across runs: **{n_files}** (raw, ground-truth, cleaned CSVs, Power BI star-schema CSVs, "
             f"forecast PNG, business-insights report with its `Generated <date>` line stripped) — "
             f"{'all identical' if identical else 'differences: ' + '; '.join(res['comparisons'][0]['differences'][:8])}. "
             "The cleaning-report text appended to `decisions_log.md` is also identical.\n")
    for c in checks:
        if c["category"] == "reproducibility" and "committed" in c["name"]:
            L.append(f"Regenerated raw CSVs vs the committed `data/raw/`: **{'byte-identical' if c['passed'] else 'DIFFERENT'}** "
                     "(the generator is fully seeded, so the repo's data can be re-derived at any time).\n")

    L.append("## 4. Integrity assertions on the loaded database\n")
    groups = {}
    for c in checks:
        if c["category"].startswith("run"):
            groups.setdefault(c["name"].split(": ")[0].split(" (")[0], []).append(c)
    rows = []
    for g, items in groups.items():
        rows.append([g, len(items), sum(i["passed"] for i in items), "PASS" if all(i["passed"] for i in items) else
                     ("FAIL" if any(not i["passed"] and i["severity"] == "error" for i in items) else "WARN")])
    L.append(md_table(["Assertion family (evaluated on every run)", "Checks", "Passed", "Status"], rows))
    L.append("")
    L.append("Row counts after load (run 1): " + ", ".join(f"{t}={n:,}" for t, n in res["runs"][0]["row_counts"].items()) + ".\n")
    if warns:
        L.append("### Open warnings (data realism, not integrity)\n")
        for w in sorted({(w["name"], w["detail"]) for w in warns}):
            L.append(f"- {w[0]} — {w[1]}")
        L.append("")
        L.append("These are generator artefacts (`payment_date = order_date + 0..1 day` and `return_date = order_date + 2..14 days` "
                 "are not capped at the dataset's `TODAY`), not cleaning errors. They are left in place deliberately because "
                 "capping them would change the committed dataset; flagged here so the choice is explicit.\n")
    if errors:
        L.append("### Failing checks\n")
        for c in errors:
            L.append(f"- **FAIL** `{c['category']}` {c['name']} — {c['detail']}")
        L.append("")

    L.append("## 5. No silent data loss / no silent value changes\n")
    rows = [[t, f["truth_rows"], f["kept"], f["lost_by_design"], f["unexplained_loss"], f["phantom"],
             f"{f['cells_compared']:,}", f["unrecoverable_cells_differing"], f["unexpected_diffs"]] for t, f in res["fidelity"].items()]
    L.append(md_table(["Table", "Truth rows", "Kept", "Removed by design & logged", "Removed unexplained", "Phantom rows",
                       "Cells compared to truth", "Differ (unrecoverable, expected)", "Differ (unexpected)"], rows))
    L.append("")
    L.append("Method: the cleaned table is joined to the pre-injection truth on the primary key. Any truth record missing from the output "
             "must belong to a drop-by-design issue (or be a payment/return hanging off a dropped order, or an unintended duplicate payment). "
             "Every remaining cell must equal the truth; the only allowed differences are the cells whose true value is "
             "unknowable (missing/outlier age, missing city/brand/device → placeholder).\n")
    ae = res["age_effect"]
    L.append(f"Side effect of median age imputation: mean age {ae['truth_mean']} (truth) → {ae['clean_mean']} (cleaned); "
             f"std {ae['truth_std']} → {ae['clean_std']}. The mean barely moves, the spread shrinks slightly.\n")

    L.append("## 6. Cleaning-report row accounting\n")
    rows = [[t, a_["raw"], a_["removed"], a_["cleaned"], "yes" if a_["raw"] - a_["removed"] == a_["cleaned"] else "**NO**"]
            for t, a_ in res["accounting"].items()]
    L.append(md_table(["Table", "Raw rows", "Removed / dropped (sum of report lines)", "Cleaned rows", "raw − removed = cleaned"], rows))
    L.append("")

    L.append("## 7. Detail: every check\n")
    n_run2 = sum(1 for c in checks if c["category"] == "run2")
    L.append(f"Run 2's {n_run2} integrity checks repeat run 1's and are omitted here (results in `validation_results.json`); "
             f"{sum(1 for c in checks if c['category'] == 'run2' and not c['passed'])} of them did not pass.\n")
    rows = [[c["category"], c["name"], "PASS" if c["passed"] else ("FAIL" if c["severity"] == "error" else "WARN"), c["detail"] or ""]
            for c in checks if c["category"] not in ("run2",)]
    L.append(md_table(["Category", "Check", "Result", "Detail"], rows))
    L.append("")
    L.append("## 8. Method and limits\n")
    L.append("- **Clean database:** each run starts a new `postgres:16` container (`docker run --rm`), asserts it has zero tables, runs "
             "`src/run_all.py` end to end in a temp copy of `src/` + `sql/`, then the container is destroyed. Nothing in the repo "
             "or in the Neon database from `.env` is touched.\n"
             "- **Ground truth** (`data/ground_truth/`) is written by `generate_data.py` *before* any corruption is applied and is never read "
             "by the cleaning code, so the scoring is not circular. Injection bookkeeping draws no random numbers; the raw CSVs remain byte-identical to before it was added.\n"
             "- **'Detected'** is parsed from the report text the cleaner appends to `reports/decisions_log.md`; **'Recovered/Neutralised/…'** "
             "is measured from the output data, not from the report. A mismatch between the two is itself a failed check.\n"
             "- **Not covered:** correctness of the 31 SQL analysis queries, notebooks and dashboard rendering; behaviour on data other than this "
             "seeded synthetic set; the pipeline against a *non-empty* database (the schema file drops and recreates every table, so that path is idempotent by construction but not exercised here).\n")
    return "\n".join(L)


if __name__ == "__main__":
    main()
