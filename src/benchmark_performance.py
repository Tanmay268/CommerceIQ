"""
Database + dashboard performance benchmark.

Measures, at several data volumes (default 1x = the real dataset, 10x, 50x):
  1. INDEXES - the same query on the same data under three index configurations
     (primary keys only / the indexes in sql/00_schema.sql / schema + candidate indexes), using
     EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON): execution time (median/min/max of repeated warm runs),
     buffer hits/reads, and the plan actually chosen (did the planner use the index?). An index is
     reported as helping only if the difference exceeds 10% AND the run ranges do not overlap.
  2. DASHBOARD PAGES - cold-load and warm-cache render time of the four Streamlit pages
     (streamlit.testing AppTest, in-process), a filter-change round trip, and process memory.
  3. IN-MEMORY vs SQL-SIDE FILTERING - the shipped design (cached DataFrames filtered in pandas)
     against the experimental design on branch experiment/sql-side-filters (filters and
     aggregations pushed into PostgreSQL): correctness first, then single-session latency,
     memory, and N concurrent sessions (p50 / p95 / p99, throughput, error rate, CPU and memory of
     the app process and of the database container).

Everything runs on throw-away Docker Postgres containers; each measurement that cares about memory
runs in its own subprocess. Results: reports/performance_benchmark.md / .json.

Usage:
    venv\\Scripts\\python.exe src\\benchmark_performance.py --exp-dir <worktree of experiment/sql-side-filters>
        [--scales 1 10 50] [--duration 10] [--threads 1 4 16] [--quick]
"""

import argparse
import importlib.util
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://none:none@127.0.0.1:1/none")  # never reach .env's real DB

import numpy as np
import pandas as pd
import psutil
from sqlalchemy import create_engine, event, text

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
DASH_DIR = BASE_DIR / "dashboard"
REPORT_MD = BASE_DIR / "reports" / "performance_benchmark.md"
REPORT_JSON = BASE_DIR / "reports" / "performance_benchmark.json"
for p in (SRC_DIR,):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

PAGES = [("Home.py", "Executive"), ("pages/1_Customer_Analytics.py", "Customer Analytics"),
         ("pages/2_Product_Analytics.py", "Product Analytics"), ("pages/3_Marketing_Funnel.py", "Marketing & Funnel")]
EMPTY_FILTERS = {"date_range": (), "states": [], "categories": [], "products": [], "rfm_segments": [],
                 "membership_tiers": [], "channels": [], "devices": []}


# =============================================================================
# shared helpers
# =============================================================================

def pct(values, q):
    return float(np.percentile(values, q)) if len(values) else float("nan")


def rss_mb():
    return psutil.Process().memory_info().rss / 2**20


def emit(obj):
    print("RESULT_JSON:" + json.dumps(obj, default=str), flush=True)


def load_module_from(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def scenario_pool(engine, n=40, seed=7):
    """Filter combinations a user could plausibly click through (same pool for both designs)."""
    rng = random.Random(seed)
    with engine.connect() as c:
        states = [r[0] for r in c.execute(text("SELECT DISTINCT state FROM customers ORDER BY 1"))]
        cats = [r[0] for r in c.execute(text("SELECT DISTINCT category FROM products ORDER BY 1"))]
        prods = [r[0] for r in c.execute(text("SELECT product_name FROM products ORDER BY product_id LIMIT 200"))]
        tiers = [r[0] for r in c.execute(text("SELECT DISTINCT customer_segment FROM customers ORDER BY 1"))]
        segs = [r[0] for r in c.execute(text("SELECT DISTINCT rfm_segment FROM customer_rfm ORDER BY 1"))]
        lo, hi = c.execute(text("SELECT MIN(order_date), MAX(order_date) FROM orders")).one()
    pool = [dict(EMPTY_FILTERS)]
    for _ in range(n - 1):
        f = dict(EMPTY_FILTERS)
        kind = rng.choice(["state", "category", "tier", "rfm", "product", "window", "window+state", "state+category", "window+category"])
        if "window" in kind:
            start = lo + timedelta(days=rng.randint(0, (hi - lo).days - 30))
            f["date_range"] = (start, min(hi, start + timedelta(days=rng.choice([14, 30, 90]))))
        if "state" in kind:
            f["states"] = rng.sample(states, rng.choice([1, 2]))
        if "category" in kind:
            f["categories"] = [rng.choice(cats)]
        if kind == "tier":
            f["membership_tiers"] = [rng.choice(tiers)]
        if kind == "rfm":
            f["rfm_segments"] = [rng.choice(segs)]
        if kind == "product":
            f["products"] = [rng.choice(prods)]
        pool.append(f)
    return pool


# =============================================================================
# worker: dashboard pages (AppTest)
# =============================================================================

def worker_pages(url, backend, exp_dir, repeats):
    os.environ["DATABASE_URL"] = url
    dash = Path(exp_dir) / "dashboard" if backend == "sql" else DASH_DIR
    sys.path.insert(0, str(dash))
    sys.path.insert(0, str(dash.parent / "src"))
    import warnings
    warnings.filterwarnings("ignore")
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    pages = [("Home_sql.py", "Executive (SQL-side)")] if backend == "sql" else PAGES
    base = rss_mb()
    out = {"backend": backend, "baseline_rss_mb": base, "pages": []}
    for rel, label in pages:
        st.cache_data.clear()
        st.cache_resource.clear()
        t = time.perf_counter()
        at = AppTest.from_file(str(dash / rel), default_timeout=900).run()
        cold = time.perf_counter() - t
        err = [e.value for e in at.exception][:1]
        rss_cold = rss_mb()
        warm = []
        for _ in range(repeats):
            t = time.perf_counter()
            at.run()
            warm.append(time.perf_counter() - t)
        row = {"page": label, "cold_s": cold, "warm_s": warm, "warm_median_s": statistics.median(warm),
               "rss_after_cold_mb": rss_cold, "rss_after_warm_mb": rss_mb(), "error": err}
        # filter change on the Executive page: choose a state, then another (warm cache)
        if label.startswith("Executive") and not err:
            ms = [m for m in at.sidebar.multiselect if m.label == "State"]
            if ms:
                options = list(ms[0].options)
                times = []
                for i in range(repeats):
                    ms[0].set_value([options[i % len(options)]])
                    t = time.perf_counter()
                    at.run()
                    times.append(time.perf_counter() - t)
                    ms = [m for m in at.sidebar.multiselect if m.label == "State"]
                row["filter_change_s"] = times
                row["filter_change_median_s"] = statistics.median(times)
        out["pages"].append(row)
    emit(out)


# =============================================================================
# worker: correctness + single-session breakdown
# =============================================================================

def worker_verify(url, exp_dir, scale):
    os.environ["DATABASE_URL"] = url
    sys.path.insert(0, str(DASH_DIR))
    import kpis, queries as dq
    sqlb = load_module_from(Path(exp_dir) / "dashboard" / "sql_backend.py", "sql_backend")
    engine = create_engine(url)
    pool = scenario_pool(engine, n=25)

    t = time.perf_counter()
    with engine.connect() as c:
        sales, returns, sessions = dq.fact_sales_df(c), dq.returns_df(c), dq.sessions_df(c)
    load_s = time.perf_counter() - t
    mem_mb = sum(df.memory_usage(deep=True).sum() for df in (sales, returns, sessions)) / 2**20

    stmts = []
    @event.listens_for(engine, "before_cursor_execute")
    def _b(conn, cur, stmt, params, ctx, many):
        ctx._t0 = time.perf_counter()
    @event.listens_for(engine, "after_cursor_execute")
    def _a(conn, cur, stmt, params, ctx, many):
        stmts.append((stmt.split("FROM")[0][:60].replace("\n", " "), (time.perf_counter() - ctx._t0) * 1000))

    mismatches, checked = [], 0
    for i, f in enumerate(pool):
        mem_sales = dq.apply_sales_filters(sales, f)
        done = mem_sales[mem_sales["order_status"] != "Cancelled"]
        if done.empty:
            continue
        a = kpis.executive_kpis(done, returns)
        ch = kpis.executive_charts(done)
        with engine.connect() as c:
            b = sqlb.executive_view(c, f)
        checked += 1
        for key in ("revenue", "profit", "orders", "customers", "aov", "return_rate", "returned_orders", "refunds", "net_revenue"):
            if abs(float(a[key]) - float(b["kpis"][key])) > 0.01 + 1e-9 * abs(float(a[key])):
                mismatches.append((i, key, float(a[key]), float(b["kpis"][key])))
        for name, kcol, top in (("monthly", "month", False), ("by_category", "category", False), ("top_products", "product_name", True), ("by_state", "state", True)):
            x, y = ch[name], b["charts"][name]
            if top:       # ties at the top-10 cut can legitimately differ in WHICH tied item is shown: compare values
                ok = np.allclose(np.sort(x["revenue"].to_numpy())[::-1], np.sort(y["revenue"].to_numpy())[::-1], atol=0.01)
            else:
                m = x.merge(y, on=kcol, how="outer", suffixes=("_mem", "_sql"))
                ok = len(x) == len(y) and np.allclose(m["revenue_mem"], m["revenue_sql"], atol=0.01)
            if not ok:
                mismatches.append((i, name, len(x), len(y)))

    # per-statement client-observed time for the default (unfiltered) view, warm
    stmts.clear()
    with engine.connect() as c:
        sqlb.executive_view(c, dict(EMPTY_FILTERS))
    stmts.clear()
    runs = []
    for _ in range(5):
        with engine.connect() as c:
            sqlb.executive_view(c, dict(EMPTY_FILTERS))
        runs.append(list(stmts)); stmts.clear()
    per_stmt = [statistics.median(r[i][1] for r in runs) for i in range(len(runs[0]))]
    labels = [s for s, _ in runs[0]]
    emit({"scale": scale, "scenarios_checked": checked, "mismatches": mismatches, "inmemory_load_s": load_s,
          "inmemory_frames_mb": mem_mb, "rows": {"sales": len(sales), "sessions": len(sessions)},
          "sql_statement_ms_default_view": dict(zip([f"{i+1}. {l}" for i, l in enumerate(labels)], per_stmt)),
          "sql_default_view_total_ms": sum(per_stmt)})


# =============================================================================
# worker: concurrent sessions
# =============================================================================

def worker_concurrent(url, mode, exp_dir, threads, duration, scale):
    os.environ["DATABASE_URL"] = url
    sys.path.insert(0, str(DASH_DIR))
    import kpis, queries as dq
    engine = create_engine(url, pool_size=max(threads, 1), max_overflow=0)
    pool = scenario_pool(engine, n=40)
    proc = psutil.Process()
    base_rss = rss_mb()
    load_s = 0.0
    if mode == "inmemory":
        t = time.perf_counter()
        with engine.connect() as c:
            sales, returns = dq.fact_sales_df(c), dq.returns_df(c)
            dq.sessions_df(c)   # Home.py loads it too (kept for filter options)
        load_s = time.perf_counter() - t

        def op(f):
            s = dq.apply_sales_filters(sales, f)
            done = s[s["order_status"] != "Cancelled"]
            if done.empty:
                return
            kpis.executive_kpis(done, returns)
            kpis.executive_charts(done)
    else:
        sqlb = load_module_from(Path(exp_dir) / "dashboard" / "sql_backend.py", "sql_backend")

        def op(f):
            with engine.connect() as c:
                sqlb.executive_view(c, f)
    loaded_rss = rss_mb()
    for f in pool[:3]:
        op(f)                                  # warm-up

    lat, errors, stop = [], [0], threading.Event()
    lock = threading.Lock()
    cpu_samples = []

    def sampler():
        proc.cpu_percent(None)
        while not stop.is_set():
            time.sleep(0.5)
            cpu_samples.append((proc.cpu_percent(None), rss_mb()))

    def session(seed):
        rng = random.Random(seed)
        mine = []
        while not stop.is_set():
            f = rng.choice(pool)
            t = time.perf_counter()
            try:
                op(f)
                mine.append(time.perf_counter() - t)
            except Exception:
                with lock:
                    errors[0] += 1
        with lock:
            lat.extend(mine)

    ts = [threading.Thread(target=session, args=(i,)) for i in range(threads)]
    th_s = threading.Thread(target=sampler)
    t0 = time.perf_counter()
    th_s.start()
    for t in ts:
        t.start()
    time.sleep(duration)
    stop.set()
    for t in ts:
        t.join()
    wall = time.perf_counter() - t0
    th_s.join()
    n_ok = len(lat)
    emit({"mode": mode, "scale": scale, "threads": threads, "duration_s": wall, "ok_ops": n_ok, "errors": errors[0],
          "error_rate_pct": 100 * errors[0] / max(1, n_ok + errors[0]), "throughput_ops_s": n_ok / wall,
          "p50_ms": pct(lat, 50) * 1000, "p95_ms": pct(lat, 95) * 1000, "p99_ms": pct(lat, 99) * 1000,
          "max_ms": max(lat) * 1000 if lat else None, "load_s": load_s, "rss_base_mb": base_rss, "rss_loaded_mb": loaded_rss,
          "rss_peak_mb": max((r for _, r in cpu_samples), default=loaded_rss),
          "app_cpu_pct_mean": statistics.mean(c for c, _ in cpu_samples) if cpu_samples else None,
          "app_cpu_pct_max": max((c for c, _ in cpu_samples), default=None)})


# =============================================================================
# orchestrator: indexes
# =============================================================================

CANDIDATES = [
    "CREATE INDEX cand_orders_status_date ON orders(order_status, order_date)",
    "CREATE INDEX cand_orders_cust_date ON orders(customer_id, order_date) INCLUDE (product_id, quantity, discount)",
    "CREATE INDEX cand_sessions_date_channel ON website_sessions(session_date, channel) INCLUDE (purchased, added_to_cart)",
]


def schema_indexes():
    ddl = [l.strip().rstrip(";") for l in (BASE_DIR / "sql" / "00_schema.sql").read_text(encoding="utf-8").splitlines()
           if l.strip().upper().startswith("CREATE INDEX")]
    names = [d.split()[2] for d in ddl]
    return ddl, names


def index_queries(conn, repo_queries):
    cust = conn.execute(text("SELECT customer_id FROM orders GROUP BY 1 ORDER BY COUNT(*) DESC, 1 OFFSET 50 LIMIT 1")).scalar()
    q = {name: repo_queries[n] for name, n in [
        ("Q1 monthly revenue (full scan)", 1), ("Q5 revenue by category", 5), ("Q6 top states (3-way join)", 6),
        ("Q7 repeat-customer rate", 7), ("Q10 cohort retention", 10), ("Q17 return rate by product", 17),
        ("Q23 channel conversion (sessions)", 23), ("Q28 funnel (sessions)", 28)]}
    q["S1 revenue, one month (selective)"] = (
        "SELECT SUM(o.quantity * p.selling_price * (1 - o.discount)) FROM orders o JOIN products p ON p.product_id = o.product_id "
        "WHERE o.order_status <> 'Cancelled' AND o.order_date >= DATE '2026-03-01' AND o.order_date < DATE '2026-04-01'")
    q["S2 one customer's orders (selective)"] = (
        f"SELECT o.order_id, o.order_date, p.product_name, o.quantity FROM orders o JOIN products p ON p.product_id = o.product_id "
        f"WHERE o.customer_id = '{cust}' ORDER BY o.order_date")
    q["S3 sessions, one week by channel (selective)"] = (
        "SELECT channel, COUNT(*), SUM(purchased::int) FROM website_sessions WHERE session_date BETWEEN DATE '2026-03-01' AND DATE '2026-03-07' GROUP BY channel")
    q["S4 payments for one order (selective)"] = "SELECT * FROM payments WHERE order_id = (SELECT order_id FROM orders OFFSET 1000 LIMIT 1)"
    q["L dashboard loader (fact_sales join)"] = (
        "SELECT o.order_id, o.order_date, o.quantity, o.discount, p.product_name, p.category, c.state, "
        "o.quantity * p.selling_price * (1 - o.discount) AS revenue FROM orders o JOIN products p ON p.product_id = o.product_id "
        "JOIN customers c ON c.customer_id = o.customer_id LEFT JOIN customer_rfm r ON r.customer_id = c.customer_id")
    return q


def walk(plan, acc):
    node = plan["Node Type"]
    rel = plan.get("Relation Name")
    if rel:
        acc["scans"].append(f"{node} on {rel}" + (f" using {plan['Index Name']}" if plan.get("Index Name") else ""))
    if plan.get("Index Name"):
        acc["indexes"].add(plan["Index Name"])
    for ch in plan.get("Plans", []):
        walk(ch, acc)


def explain(conn, sql, runs):
    def one():
        doc = conn.execute(text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql)).scalar()
        d = doc[0] if isinstance(doc, list) else json.loads(doc)[0]
        return d
    first = one()                                   # warm-up (not counted)
    if first["Execution Time"] > 3000:
        runs = min(runs, 3)
    results = [one() for _ in range(runs)]
    acc = {"scans": [], "indexes": set()}
    walk(results[-1]["Plan"], acc)
    ex = [r["Execution Time"] for r in results]
    top = results[-1]["Plan"]
    return {"median_ms": statistics.median(ex), "min_ms": min(ex), "max_ms": max(ex), "runs": len(ex),
            "planning_ms": statistics.median(r["Planning Time"] for r in results),
            "shared_hit": top.get("Shared Hit Blocks", 0), "shared_read": top.get("Shared Read Blocks", 0),
            "scans": sorted(set(acc["scans"])), "indexes_used": sorted(acc["indexes"])}


def verdict(a, b):
    """Compare config b against a for one query. Differences <10% or overlapping ranges = noise."""
    ratio = b["median_ms"] / a["median_ms"] if a["median_ms"] else 1.0
    separated = b["max_ms"] < a["min_ms"] or b["min_ms"] > a["max_ms"]
    plan_changed = a["indexes_used"] != b["indexes_used"]
    if abs(ratio - 1) > 0.10 and separated:
        word = f"{(1 - ratio) * 100:.0f}% faster" if ratio < 1 else f"{(ratio - 1) * 100:.0f}% slower"
    else:
        word = "no measurable difference"
    return {"ratio": ratio, "verdict": word, "plan_changed": plan_changed}


def run_index_experiment(url, repo_queries, runs):
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    ddl, names = schema_indexes()
    configs = {"pk only": [], "schema indexes": ddl, "schema + candidates": ddl + CANDIDATES}
    out = {"configs": {}, "index_sizes_mb": {}}
    with engine.connect() as conn:
        queries = index_queries(conn, repo_queries)
        for cfg, creates in configs.items():
            for n in names + ["cand_orders_status_date", "cand_orders_cust_date", "cand_sessions_date_channel"]:
                conn.execute(text(f"DROP INDEX IF EXISTS {n}"))
            t = time.perf_counter()
            for d in creates:
                conn.execute(text(d))
            build_s = time.perf_counter() - t
            conn.execute(text("ANALYZE"))
            sizes = {r[0]: r[1] / 2**20 for r in conn.execute(text(
                "SELECT indexrelid::regclass::text, pg_relation_size(indexrelid) FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid "
                "WHERE c.relnamespace='public'::regnamespace AND NOT i.indisprimary"))}
            out["index_sizes_mb"][cfg] = {"total": sum(sizes.values()), "build_s": build_s, "per_index": sizes}
            out["configs"][cfg] = {qn: explain(conn, sql, runs) for qn, sql in queries.items()}
        # leave the schema indexes in place
        for n in names + ["cand_orders_status_date", "cand_orders_cust_date", "cand_sessions_date_channel"]:
            conn.execute(text(f"DROP INDEX IF EXISTS {n}"))
        for d in ddl:
            conn.execute(text(d))
        conn.execute(text("ANALYZE"))
    engine.dispose()
    cmp = {}
    for qn in out["configs"]["pk only"]:
        cmp[qn] = {"schema_vs_none": verdict(out["configs"]["pk only"][qn], out["configs"]["schema indexes"][qn]),
                   "candidates_vs_schema": verdict(out["configs"]["schema indexes"][qn], out["configs"]["schema + candidates"][qn])}
    out["comparison"] = cmp
    return out


# =============================================================================
# orchestrator: subprocess workers + docker stats
# =============================================================================

def run_worker(args_list, container=None, timeout=1800):
    """Run this file as a worker subprocess; optionally sample docker stats of `container` meanwhile."""
    stats, stop = [], threading.Event()

    def sample():
        while not stop.is_set():
            r = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}|{{.MemUsage}}", container],
                               capture_output=True, text=True)
            try:
                cpu, mem = r.stdout.strip().split("|")
                stats.append((float(cpu.strip("%")), float(mem.split("/")[0].strip().replace("MiB", "").replace("GiB", "")) *
                              (1024 if "GiB" in mem.split("/")[0] else 1)))
            except Exception:
                pass

    th = threading.Thread(target=sample) if container else None
    if th:
        th.start()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(Path(__file__)), *args_list], capture_output=True, text=True, env=env,
                          encoding="utf-8", errors="replace", timeout=timeout)
    stop.set()
    if th:
        th.join()
    line = next((l for l in proc.stdout.splitlines() if l.startswith("RESULT_JSON:")), None)
    if proc.returncode != 0 or not line:
        raise RuntimeError(f"worker {args_list[:2]} failed (exit {proc.returncode}):\n{proc.stderr[-1500:]}\n{proc.stdout[-500:]}")
    res = json.loads(line[len("RESULT_JSON:"):])
    if stats:
        res["db_cpu_pct_mean"] = statistics.mean(c for c, _ in stats)
        res["db_cpu_pct_max"] = max(c for c, _ in stats)
        res["db_mem_mb_max"] = max(m for _, m in stats)
        res["db_stat_samples"] = len(stats)
    return res


def machine_info():
    vm = psutil.virtual_memory()
    return {"cpu": platform.processor(), "logical_cpus": psutil.cpu_count(), "physical_cpus": psutil.cpu_count(logical=False),
            "ram_gb": round(vm.total / 2**30, 1), "ram_free_gb_at_start": round(vm.available / 2**30, 1),
            "os": platform.platform(), "python": platform.python_version(),
            "docker_mem_gb": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", choices=["pages", "verify", "concurrent"])
    ap.add_argument("--url"); ap.add_argument("--backend", default="inmemory"); ap.add_argument("--exp-dir")
    ap.add_argument("--repeats", type=int, default=5); ap.add_argument("--mode", default="inmemory")
    ap.add_argument("--threads", type=int, nargs="+", default=[1, 4, 16]); ap.add_argument("--duration", type=float, default=10)
    ap.add_argument("--scale", type=int, default=1); ap.add_argument("--scales", type=int, nargs="+", default=[1, 10, 50])
    ap.add_argument("--index-runs", type=int, default=7); ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()

    if a.worker == "pages":
        return worker_pages(a.url, a.backend, a.exp_dir, a.repeats)
    if a.worker == "verify":
        return worker_verify(a.url, a.exp_dir, a.scale)
    if a.worker == "concurrent":
        return worker_concurrent(a.url, a.mode, a.exp_dir, a.threads[0], a.duration, a.scale)

    from validate_pipeline import docker, start_postgres, stop_postgres
    import benchmark_data
    from validate_metrics import load_queries
    if docker("info", check=False).returncode != 0:
        sys.exit("Docker is not running.")
    if not a.exp_dir or not (Path(a.exp_dir) / "dashboard" / "sql_backend.py").exists():
        sys.exit("--exp-dir must point at a checkout of branch experiment/sql-side-filters")
    if a.quick:
        a.scales, a.duration, a.threads, a.index_runs, a.repeats = [1, 10], 4, [1, 4], 3, 3

    repo_queries = load_queries()
    started = datetime.now()
    name, url, root = start_postgres("bench")
    results = {"machine": machine_info(), "scales": {}, "args": {"scales": a.scales, "duration": a.duration, "threads": a.threads}}
    try:
        results["postgres"] = {"version": root.connect().execute(text("SHOW server_version")).scalar(),
                               "shared_buffers": root.connect().execute(text("SHOW shared_buffers")).scalar(),
                               "work_mem": root.connect().execute(text("SHOW work_mem")).scalar(),
                               "config": "stock postgres:16 defaults"}
        for sc in a.scales:
            print(f"\n=== scale {sc}x ===", flush=True)
            with root.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.execute(text(f"DROP DATABASE IF EXISTS s{sc}"))
                c.execute(text(f"CREATE DATABASE s{sc}"))
            surl = root.url.set(database=f"s{sc}").render_as_string(hide_password=False)
            t = time.perf_counter()
            counts = benchmark_data.build_database(surl, sc)
            R = {"rows": counts, "build_s": time.perf_counter() - t}
            print("  indexes ...", flush=True)
            R["indexes"] = run_index_experiment(surl, repo_queries, a.index_runs)
            print("  correctness + single-session ...", flush=True)
            R["verify"] = run_worker(["--worker", "verify", "--url", surl, "--exp-dir", a.exp_dir, "--scale", str(sc)])
            print("  dashboard pages (in-memory design) ...", flush=True)
            R["pages_inmemory"] = run_worker(["--worker", "pages", "--url", surl, "--backend", "inmemory", "--repeats", str(a.repeats)])
            print("  dashboard page (SQL-side design) ...", flush=True)
            R["pages_sql"] = run_worker(["--worker", "pages", "--url", surl, "--backend", "sql", "--exp-dir", a.exp_dir, "--repeats", str(a.repeats)])
            R["concurrency"] = []
            for mode in ("inmemory", "sql"):
                for th in a.threads:
                    print(f"  concurrency {mode} x{th} ...", flush=True)
                    R["concurrency"].append(run_worker(["--worker", "concurrent", "--url", surl, "--mode", mode, "--exp-dir", a.exp_dir,
                                                        "--threads", str(th), "--duration", str(a.duration), "--scale", str(sc)], container=name))
            results["scales"][str(sc)] = R
            # free memory between scales
            with root.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.execute(text(f"DROP DATABASE IF EXISTS s{sc}"))
    finally:
        root.dispose()
        stop_postgres(name)
    results["elapsed_min"] = round((datetime.now() - started).total_seconds() / 60, 1)
    results["generated"] = datetime.now().isoformat(timespec="seconds")
    REPORT_JSON.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    import benchmark_report
    REPORT_MD.write_text(benchmark_report.render(results), encoding="utf-8")
    print(f"\nWrote {REPORT_MD.relative_to(BASE_DIR)} ({results['elapsed_min']} min)")


if __name__ == "__main__":
    main()
