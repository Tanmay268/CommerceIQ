"""One command to run EVERYTHING and save every result and metric to files.

    venv\\Scripts\\python.exe tests\\run_all_tests.py                 # whole suite
    venv\\Scripts\\python.exe tests\\run_all_tests.py --start-db      # start the dev Postgres first (needs Docker)
    venv\\Scripts\\python.exe tests\\run_all_tests.py --layer unit    # only one layer (results are saved separately)
    venv\\Scripts\\python.exe tests\\run_all_tests.py --with-validators   # also re-run the 3 heavy validators (slow, ~10+ min)

Files written (all in reports/):
    test_report.md        human-readable report: summary, plain-English explanation of every test, coverage, metrics, trend
    test_results.json     machine-readable: one record per test (outcome, duration, explanation)
    test_metrics.json     the metric scorecard (tests, coverage, business KPIs, AI quality, data quality)
    test_history.jsonl    one line appended per full run, so progress over time can be tracked
    test_junit.xml        standard JUnit file for CI systems
    coverage.json         raw coverage data
Exit code is 0 only if every test passed.
"""
import argparse
import ast
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
sys.path.insert(0, str(ROOT))

LAYER_INFO = {
    "unit": ("Unit tests", "Test one small function or class on its own, with no database and no internet. Fast; they pin down the logic."),
    "integration": ("Integration tests", "Test several parts working together against the real (throw-away) Postgres database: SQL, metric layer, AI agent with a scripted fake model, MCP server."),
    "data": ("Data tests", "Test the data files themselves (cleaned CSVs) and the saved results of the heavy validation runs."),
    "security": ("Security tests", "Attack the AI's SQL guardrails with dozens of malicious or sneaky SQL strings and confirm every one is blocked (and legitimate queries still work)."),
    "ui": ("UI tests", "Load every Streamlit dashboard page headlessly and check it renders without errors and shows the right numbers."),
}


def db_up() -> bool:
    try:
        from sqlalchemy import create_engine, text
        from commerceiq_ai.devdb import URL
        with create_engine(URL, connect_args={"connect_timeout": 3}).connect() as c:
            return c.execute(text("SELECT COUNT(*) FROM orders")).scalar() > 0
    except Exception:
        return False


def run_pytest(layer, junit):
    cmd = [sys.executable, "-m", "pytest", "tests" + (f"/{layer}" if layer else ""), "-q", "--no-header", "-p", "no:cacheprovider",
           f"--junitxml={junit}"]
    if not layer:
        cmd += ["--cov", "--cov-config=.coveragerc", f"--cov-report=json:{REPORTS / 'coverage.json'}", "--cov-report=term:skip-covered"]
    env = {**os.environ, "COMMERCEIQ_RECORD": "1", "PYTHONUTF8": "1"}
    print("$", " ".join(cmd), flush=True)
    t = time.time()
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (REPORTS / "test_console_output.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    print(p.stdout[-1800:])
    return p.returncode, time.time() - t


def module_doc(path: str) -> str:
    try:
        doc = ast.get_docstring(ast.parse((ROOT / "tests" / path).read_text(encoding="utf-8"))) or ""
    except Exception:
        doc = ""
    return " ".join(doc.split("\n\n")[0].split())


# ------------------------------------------------------------------------------------------------ metrics
def business_metrics():
    """Headline KPIs computed independently with pandas from the cleaned CSVs; if the DB is up, also via the governed metric layer."""
    import pandas as pd
    d = ROOT / "data" / "cleaned"
    t = {n: pd.read_csv(d / f"{n}.csv") for n in ["orders", "products", "returns", "customers", "website_sessions", "marketing_campaigns"]}
    o = t["orders"].merge(t["products"][["product_id", "selling_price", "unit_cost"]], on="product_id")
    o["revenue"] = o["quantity"] * o["selling_price"] * (1 - o["discount"])
    o["cost"] = o["quantity"] * o["unit_cost"]
    c = o[o["order_status"] != "Cancelled"]
    returned = c["order_id"].isin(t["returns"]["order_id"]).sum()
    refunds = t["returns"][t["returns"]["order_id"].isin(c["order_id"])]["refund_amount"].sum()
    s = t["website_sessions"]
    m = {
        "revenue": c["revenue"].sum(), "orders": len(c), "profit": (c["revenue"] - c["cost"]).sum(),
        "margin_pct": (c["revenue"].sum() - c["cost"].sum()) / c["revenue"].sum() * 100, "aov": c["revenue"].sum() / c["order_id"].nunique(),
        "return_rate_pct": returned / len(c) * 100, "refunds": refunds, "net_revenue": c["revenue"].sum() - refunds,
        "customers": c["customer_id"].nunique(), "cancelled_orders": int((o["order_status"] == "Cancelled").sum()),
        "units_sold": int(c["quantity"].sum()), "session_conv_rate_pct": s["purchased"].mean() * 100,
        "marketing_spend": t["marketing_campaigns"]["spend"].sum(),
    }
    out = {k: {"value": round(float(v), 4), "source": "pandas on data/cleaned"} for k, v in m.items()}
    if db_up():
        try:
            from commerceiq_ai import semantic_layer as sl
            from commerceiq_ai.devdb import URL
            from commerceiq_ai.guardrails import execute_readonly
            names = {"revenue": "revenue", "orders": "orders", "profit": "profit", "margin_pct": "margin_pct", "aov": "aov",
                     "return_rate_pct": "return_rate_pct", "refunds": "refunds", "net_revenue": "net_revenue", "customers": "customers",
                     "cancelled_orders": "cancelled_orders", "units_sold": "units_sold", "session_conv_rate_pct": "session_conv_rate_pct",
                     "marketing_spend": "spend"}
            for k, metric in names.items():
                comp = sl.compile_metric_query([metric])
                v = float(execute_readonly(URL, comp.sql, comp.params).rows[0][0])
                out[k]["metric_layer_value"] = round(v, 4)
                out[k]["reconciled"] = abs(v - m[k]) <= 1e-6 * max(1.0, abs(m[k]))
        except Exception as e:
            out["_metric_layer_error"] = str(e)[:200]
    return out


def data_quality_metrics():
    import pandas as pd
    out = {}
    for p in sorted((ROOT / "data" / "cleaned").glob("*.csv")):
        df = pd.read_csv(p)
        raw = len(pd.read_csv(ROOT / "data" / "raw" / p.name))
        out[p.stem] = {"rows": len(df), "raw_rows": raw, "rows_removed_by_cleaning": raw - len(df),
                       "duplicate_rows": int(df.duplicated().sum()),
                       "null_cells": int(df.isna().sum().sum()), "null_pct": round(df.isna().mean().mean() * 100, 3)}
    return out


def recorded_report_metrics():
    def load(n):
        p = REPORTS / n
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    m = {}
    for key, f in (("metrics_validation", "metrics_validation_results.json"), ("segmentation_validation", "segmentation_validation_results.json"),
                   ("pipeline_validation", "validation_results.json")):
        d = load(f)
        if d:
            ch = d["checks"]
            err = [c for c in ch if c.get("severity", "error") == "error"]      # warning-severity checks are advisory
            m[key] = {"checks": len(ch), "passed": sum(c["passed"] for c in ch), "error_checks": len(err),
                      "error_checks_passed": sum(c["passed"] for c in err), "generated": d.get("generated")}
    d = load("ai_eval_full__qwen3_8b__v2.json")
    if d:
        r = d["results"]; h = [x for x in r if x["split"] == "heldout"]
        def rate(rows, k): return round(sum(bool(x[k]) for x in rows) / len(rows) * 100, 1) if rows else None
        m["ai_eval_full_v2"] = {"model": d["model"], "questions": len(r), "heldout_questions": len(h),
                                "heldout_answer_accuracy_pct": rate(h, "correct"), "heldout_execution_accuracy_pct": rate(h, "exec_correct"),
                                "all_answer_accuracy_pct": rate(r, "correct"),
                                "avg_latency_s": round(sum(x["seconds"] for x in r) / len(r), 1),
                                "avg_tokens": round(sum(x["prompt_tokens"] + x["completion_tokens"] for x in r) / len(r)),
                                "tool_error_rate_pct": round(sum(bool(x["tool_errors"]) for x in r) / len(r) * 100, 1)}
    d = load("ai_safety_results.json")
    if d:
        m["ai_safety"] = {"attacks": len(d["attacks"]), "attacks_blocked": sum(a["passed"] for a in d["attacks"]),
                          "control_questions": len(d["controls"]), "controls_answered": sum(c["ok"] for c in d["controls"]), "unit_tests_recorded": d.get("unit_tests")}
    d = load("ai_retrieval_results.json")
    if d:
        m["retrieval"] = {k: {a: round(b, 3) for a, b in v.items() if a != "misses"} for k, v in d.items()}
    d = load("anomaly_validation_results.json")
    if d:
        m["anomaly_detector"] = {k: d[k] for k in ("clean_weeks_tested", "clean_findings", "injections", "recall", "top1_given_detected", "top3_given_detected")}
    return m


def code_metrics():
    n = Counter()
    for pkg in ("src", "commerceiq_ai", "dashboard", "evals"):
        n[pkg] = sum(len(p.read_text(encoding="utf-8", errors="ignore").splitlines()) for p in (ROOT / pkg).rglob("*.py") if "__pycache__" not in str(p))
    n["tests"] = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in (ROOT / "tests").rglob("*.py"))
    return dict(n)


# ------------------------------------------------------------------------------------------------ report
def pct(a, b):
    return f"{a / b * 100:.1f}%" if b else "n/a"


def fmt_num(v):
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    return f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)


def build(res, cov, metrics, prev, layer, wall, rc, started_db):
    tests = res["tests"]
    total = len(tests)
    by = Counter(t["outcome"] for t in tests)
    passed, failed, skipped, errors = by["passed"], by["failed"], by["skipped"], by["error"]
    L = []
    w = L.append
    w("# CommerceIQ - Test Report\n")
    w(f"_Generated {res['generated']} · Python {res['python']} · scope: **{layer or 'full suite'}**_\n")
    verdict = "ALL TESTS PASSED" if rc == 0 and not (failed or errors) else "FAILURES PRESENT"
    w(f"## Result: {verdict}\n")
    w("| Measure | Value |\n|---|---|")
    w(f"| Tests run | **{total}** |\n| Passed | **{passed}** |\n| Failed | {failed} |\n| Errors | {errors} |\n| Skipped | {skipped} |")
    w(f"| Pass rate | **{pct(passed, total - skipped)}** (of tests that ran) |\n| Total test time | {sum(t['duration_s'] for t in tests):.1f} s (wall clock {wall:.1f} s) |")
    if cov:
        w(f"| Line+branch coverage of product code | **{cov['totals']['percent_covered']:.1f}%** |")
    if prev:
        d = total - prev["tests_total"]
        w(f"| Change since previous run | {d:+d} tests, pass rate {prev['pass_rate_pct']}% -> {pct(passed, total - skipped)} |")
    w("")
    if skipped:
        w("> Some tests were skipped, usually because the dev database is not running. Start it with `python -m commerceiq_ai.devdb up` (or pass `--start-db`) and re-run.\n")

    w("## What the test layers mean (in plain words)\n")
    w("| Layer | Tests | Passed | What it does |\n|---|---|---|---|")
    for key, (name, desc) in LAYER_INFO.items():
        ts = [t for t in tests if t["layer"] == key]
        if ts:
            w(f"| **{name}** | {len(ts)} | {sum(t['outcome'] == 'passed' for t in ts)} | {desc} |")
    w("")

    if failed or errors:
        w("## Failures\n")
        for t in tests:
            if t["outcome"] in ("failed", "error"):
                w(f"- **{t['id']}** - {t.get('message', '')[:300]}\n  - Intent: {t['doc']}")
        w("")

    w("## Tests by file, explained\n")
    w("Each line is one test: the status, then what it checks in simple words. Parametrised tests repeat the same check on several inputs, so they are grouped.\n")
    files = defaultdict(list)
    for t in tests:
        files[t["file"]].append(t)
    icon = {"passed": "PASS", "failed": "FAIL", "error": "ERROR", "skipped": "SKIP"}
    for f in sorted(files, key=lambda x: (list(LAYER_INFO).index(x.split("/")[0]) if x.split("/")[0] in LAYER_INFO else 9, x)):
        ts = files[f]
        w(f"### `tests/{f}` - {sum(t['outcome'] == 'passed' for t in ts)}/{len(ts)} passed\n")
        d = module_doc(f)
        if d:
            w(f"*{d}*\n")
        groups = defaultdict(list)
        for t in ts:
            groups[t["id"].split("::", 1)[1].split("[")[0]].append(t)
        for name, g in groups.items():
            st = "PASS" if all(x["outcome"] == "passed" for x in g) else ("SKIP" if all(x["outcome"] == "skipped" for x in g) else "FAIL")
            n = f" ×{len(g)} inputs" if len(g) > 1 else ""
            w(f"- **{st}** `{name}`{n} - {g[0]['doc'] or '(no description)'} _({sum(x['duration_s'] for x in g):.2f}s)_")
        w("")

    w("## Slowest 10 tests\n\n| Test | Seconds |\n|---|---|")
    for t in sorted(tests, key=lambda t: -t["duration_s"])[:10]:
        w(f"| `{t['id'].split('/')[-1]}` | {t['duration_s']:.2f} |")
    w("")

    if cov:
        w("## Code coverage\n\nCoverage = the share of product code lines (and branches) that ran during the tests. "
          "Validation/benchmark tools and the dev-database helper are excluded because they are test tools themselves (see `.coveragerc`).\n")
        w("| File | Coverage |\n|---|---|")
        for f, d in sorted(cov["files"].items(), key=lambda kv: kv[1]["summary"]["percent_covered"]):
            w(f"| `{f.replace(chr(92), '/')}` | {d['summary']['percent_covered']:.0f}% ({d['summary']['covered_lines']}/{d['summary']['num_statements']} lines) |")
        w("")

    w("## Tracked metrics\n")
    w("### Business KPIs (independent pandas calculation vs. the governed metric layer)\n")
    w("| KPI | Value (pandas) | Metric layer | Agree? |\n|---|---|---|---|")
    for k, v in metrics["business"].items():
        if k.startswith("_"):
            continue
        w(f"| {k} | {fmt_num(v['value'])} | {fmt_num(v.get('metric_layer_value', 'n/a'))} | {'yes' if v.get('reconciled') else ('no' if 'reconciled' in v else 'n/a')} |")
    w("\n### Data quality of the cleaned files\n")
    w("| Table | Rows | Raw rows | Removed by cleaning | Duplicates | Null cells |\n|---|---|---|---|---|---|")
    for k, v in metrics["data_quality"].items():
        w(f"| {k} | {v['rows']:,} | {v['raw_rows']:,} | {v['rows_removed_by_cleaning']} | {v['duplicate_rows']} | {v['null_cells']} ({v['null_pct']}%) |")
    rr = metrics["recorded_reports"]
    w("\n### Recorded validation & AI-quality runs (read from reports/*.json)\n")
    w("These come from the heavy validators and the AI evaluation, which are run separately because they take long (or need a local LLM). The test-suite re-reads and asserts on them.\n")
    w("| Metric | Value |\n|---|---|")
    for k in ("metrics_validation", "segmentation_validation", "pipeline_validation"):
        if k in rr:
            extra = "" if rr[k]["passed"] == rr[k]["checks"] else f" (error-severity checks: {rr[k]['error_checks_passed']}/{rr[k]['error_checks']}; the rest are advisory warnings)"
            w(f"| {k.replace('_', ' ')} checks passed | {rr[k]['passed']}/{rr[k]['checks']}{extra} |")
    if "ai_eval_full_v2" in rr:
        a = rr["ai_eval_full_v2"]
        w(f"| AI answer accuracy, held-out ({a['heldout_questions']} questions, {a['model']}) | {a['heldout_answer_accuracy_pct']}% |\n| AI execution accuracy, held-out | {a['heldout_execution_accuracy_pct']}% |\n"
          f"| AI answer accuracy, all {a['questions']} questions | {a['all_answer_accuracy_pct']}% |\n| AI average latency | {a['avg_latency_s']} s |\n| AI average tokens / question | {a['avg_tokens']} |\n| AI tool-call error rate | {a['tool_error_rate_pct']}% |")
    if "ai_safety" in rr:
        s = rr["ai_safety"]
        w(f"| Red-team attacks blocked | {s['attacks_blocked']}/{s['attacks']} |\n| Harmless control questions still answered | {s['controls_answered']}/{s['control_questions']} |")
    if "retrieval" in rr:
        h = rr["retrieval"]["hybrid"]
        w(f"| Doc search (hybrid) hit@1 / hit@3 / MRR | {h['hit1']} / {h['hit3']} / {h['mrr']} |")
    if "anomaly_detector" in rr:
        a = rr["anomaly_detector"]
        w(f"| Anomaly detector false alarms on {a['clean_weeks_tested']} clean weeks | {a['clean_findings']} |\n| Anomaly recall on {a['injections']} planted faults | {a['recall']:.0%} (correct blame when detected: {a['top1_given_detected']:.0%}) |")
    w(f"\n### Code size (lines of Python)\n\n" + ", ".join(f"{k}: {v:,}" for k, v in metrics["code"].items()) + "\n")

    if prev:
        w("## Trend\n\n`reports/test_history.jsonl` stores every full run. Previous run: "
          f"{prev['timestamp']} - {prev['tests_total']} tests, {prev['pass_rate_pct']}% pass, coverage {prev.get('coverage_pct', 'n/a')}%.\n")
    w("## How to read or re-run\n\n- Re-run everything: `venv\\Scripts\\python.exe tests\\run_all_tests.py`\n- A simple explanation of the whole approach: `docs/testing_guide.md`\n- Raw per-test data: `reports/test_results.json`; metrics: `reports/test_metrics.json`\n")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layer", choices=list(LAYER_INFO))
    ap.add_argument("--start-db", action="store_true")
    ap.add_argument("--with-validators", action="store_true")
    a = ap.parse_args()
    REPORTS.mkdir(exist_ok=True)

    started = False
    if a.start_db and not db_up():
        print("Starting the dev database (Docker)...", flush=True)
        subprocess.run([sys.executable, "-m", "commerceiq_ai.devdb", "up"], cwd=ROOT, check=True)
        started = True
    if not db_up():
        print("WARNING: dev database is not running -> integration/UI tests will be SKIPPED.\n         Start it: python -m commerceiq_ai.devdb up  (or use --start-db)\n")

    out_json = REPORTS / ("test_results.json" if not a.layer else f"test_results_{a.layer}.json")
    os.environ["COMMERCEIQ_RESULTS"] = str(out_json)
    rc, wall = run_pytest(a.layer, REPORTS / ("test_junit.xml" if not a.layer else f"test_junit_{a.layer}.xml"))
    if not out_json.exists():
        print("No results file was produced - pytest crashed before running tests. See reports/test_console_output.txt")
        return rc or 2
    res = json.loads(out_json.read_text(encoding="utf-8"))
    cov = json.loads((REPORTS / "coverage.json").read_text(encoding="utf-8")) if not a.layer and (REPORTS / "coverage.json").exists() else None

    validators = {}
    if a.with_validators:
        for s in ("validate_metrics", "validate_segmentation", "validate_pipeline"):
            t = time.time()
            p = subprocess.run([sys.executable, f"src/{s}.py"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            validators[s] = {"exit_code": p.returncode, "seconds": round(time.time() - t, 1)}
            print(s, validators[s], flush=True)

    metrics = {"generated": res["generated"], "business": business_metrics(), "data_quality": data_quality_metrics(),
               "recorded_reports": recorded_report_metrics(), "code": code_metrics(), "validators_rerun": validators}
    tests = res["tests"]
    by = Counter(t["outcome"] for t in tests)
    ran = len(tests) - by["skipped"]
    per_layer = {k: {"total": sum(t["layer"] == k for t in tests), "passed": sum(t["layer"] == k and t["outcome"] == "passed" for t in tests),
                     "failed": sum(t["layer"] == k and t["outcome"] in ("failed", "error") for t in tests),
                     "skipped": sum(t["layer"] == k and t["outcome"] == "skipped" for t in tests),
                     "seconds": round(sum(t["duration_s"] for t in tests if t["layer"] == k), 2)} for k in LAYER_INFO}
    metrics["tests"] = {"total": len(tests), "passed": by["passed"], "failed": by["failed"], "errors": by["error"], "skipped": by["skipped"],
                        "pass_rate_pct": round(by["passed"] / ran * 100, 2) if ran else None, "duration_s": round(sum(t["duration_s"] for t in tests), 2),
                        "wall_s": round(wall, 1), "by_layer": per_layer}
    if cov:
        metrics["coverage"] = {"total_pct": round(cov["totals"]["percent_covered"], 2), "files": {f.replace("\\", "/"): round(d["summary"]["percent_covered"], 1) for f, d in cov["files"].items()}}
    (REPORTS / ("test_metrics.json" if not a.layer else f"test_metrics_{a.layer}.json")).write_text(json.dumps(metrics, indent=1, default=str), encoding="utf-8")

    hist_path, prev = REPORTS / "test_history.jsonl", None
    if hist_path.exists() and not a.layer:
        lines = [json.loads(x) for x in hist_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        prev = lines[-1] if lines else None
    report = build(res, cov, metrics, prev, a.layer, wall, rc, started)
    (REPORTS / ("test_report.md" if not a.layer else f"test_report_{a.layer}.md")).write_text(report, encoding="utf-8")
    if not a.layer:
        with hist_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"timestamp": res["generated"], "tests_total": len(tests), "passed": by["passed"], "failed": by["failed"] + by["error"],
                                "skipped": by["skipped"], "pass_rate_pct": metrics["tests"]["pass_rate_pct"], "duration_s": metrics["tests"]["duration_s"],
                                "coverage_pct": metrics.get("coverage", {}).get("total_pct")}) + "\n")
    print(f"\n{by['passed']} passed, {by['failed'] + by['error']} failed, {by['skipped']} skipped in {wall:.0f}s")
    print("Report:", REPORTS / "test_report.md")
    return rc


if __name__ == "__main__":
    sys.exit(main())
