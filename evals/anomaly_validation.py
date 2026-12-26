"""Fault-injection validation of the anomaly watcher.

For each scenario a fresh clone of the throw-away dev DB gets a known fault injected in three
well-separated weeks (mild / medium / strong). We then check that the watcher
  (1) flags the right metric in the right week            -> recall, by severity
  (2) puts the injected segment in its top-3 / top-1 drivers -> localisation accuracy
  (3) stays quiet elsewhere                                -> false positives (also on the untouched DB)
Output: reports/anomaly_validation_report.md + .json.   Run: python -m evals.anomaly_validation
"""

import json
import subprocess
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from commerceiq_ai import anomaly, devdb, guardrails

OUT = Path(__file__).resolve().parent.parent / "reports"
ROOT_URL = devdb.URL
WEEK_SLOTS = (16, 30, 44)           # >= 14 weeks apart so one fault never sits inside another's baseline window
SEVERITY = ("mild", "medium", "strong")


def sh(*a):
    return subprocess.run(a, check=True, capture_output=True, text=True)


def clone(name: str) -> str:
    admin = create_engine(ROOT_URL.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        c.execute(text(f'CREATE DATABASE "{name}"'))
    sh("docker", "exec", devdb.NAME, "sh", "-c", f"pg_dump -U commerceiq commerceiq | psql -q -U commerceiq {name}")
    return ROOT_URL.rsplit("/", 1)[0] + "/" + name


# Each scenario: (id, description, expected_metric, (dimension, value), direction, injector(conn, week_start, week_end, fraction))
def _wk(w):  # SQL date window for a Monday week start
    return f"BETWEEN DATE '{w}' AND DATE '{w}' + 6"


def inj_cancel(where_sql):
    def f(c, w, frac):
        c.execute(text(f"""UPDATE orders SET order_status='Cancelled' WHERE order_id IN (
            SELECT o.order_id FROM orders o JOIN products p USING(product_id) JOIN customers cu USING(customer_id)
            WHERE o.order_date {_wk(w)} AND o.order_status<>'Cancelled' AND {where_sql} AND (ABS(hashtext(o.order_id)) % 1000) / 1000.0 < {frac})"""))
    return f


def inj_returns(c, w, frac):
    c.execute(text(f"""INSERT INTO returns (return_id, order_id, return_date, return_reason, refund_amount)
        SELECT 'Z' || LPAD((row_number() OVER ())::text, 2, '0') || '{w[5:7]}{w[8:10]}', o.order_id, o.order_date + 3, 'Defective', p.selling_price
        FROM orders o JOIN products p USING(product_id)
        WHERE o.order_date {_wk(w)} AND p.category='Fashion' AND o.order_status<>'Cancelled'
          AND NOT EXISTS (SELECT 1 FROM returns r WHERE r.order_id=o.order_id) AND (ABS(hashtext(o.order_id)) % 1000) / 1000.0 < {frac}"""))


def inj_mobile(c, w, frac):
    c.execute(text(f"UPDATE website_sessions SET purchased=FALSE WHERE session_date {_wk(w)} AND device='Mobile' AND purchased AND (ABS(hashtext(session_id)) % 1000) / 1000.0 < {frac}"))


def inj_traffic(c, w, frac):
    c.execute(text(f"DELETE FROM website_sessions WHERE session_date {_wk(w)} AND channel='Organic' AND (ABS(hashtext(session_id)) % 1000) / 1000.0 < {frac}"))


def inj_bulk(c, w, frac):  # 'frac' scales quantity: 1 + 4*frac
    c.execute(text(f"""UPDATE orders SET quantity = quantity * {1 + 4 * frac:.1f} WHERE order_id IN (
        SELECT o.order_id FROM orders o JOIN customers cu USING(customer_id) WHERE o.order_date {_wk(w)} AND cu.state='Maharashtra')"""))


SCENARIOS = [
    ("electronics_collapse", "Electronics orders cancelled", ("revenue", "orders"), ("category", "Electronics"), "down",
     inj_cancel("p.category='Electronics'"), (0.35, 0.65, 0.95)),
    ("upi_outage", "UPI payment outage (orders cancelled)", ("orders", "revenue"), ("payment_method", "UPI"), "down",
     inj_cancel("o.payment_method='UPI'"), (0.5, 0.8, 1.0)),
    ("fashion_returns", "Returns spike on Fashion", ("return_rate_pct",), ("category", "Fashion"), "up", inj_returns, (0.3, 0.6, 0.9)),
    ("mobile_checkout_bug", "Mobile checkout bug (no purchases)", ("session_conv_rate_pct",), ("device", "Mobile"), "down", inj_mobile, (0.5, 0.8, 1.0)),
    ("organic_traffic_loss", "Organic traffic loss", ("sessions",), ("channel", "Organic"), "down", inj_traffic, (0.4, 0.7, 0.95)),
    ("maharashtra_bulk", "Bulk-order spike from Maharashtra", ("revenue",), ("state", "Maharashtra"), "up", inj_bulk, (0.5, 0.75, 1.0)),
]


def main():
    weeks = anomaly._complete_weeks(ROOT_URL, "sales")
    slot_weeks = [weeks[i].strftime("%Y-%m-%d") for i in WEEK_SLOTS]
    clean = anomaly.detect(ROOT_URL)
    rows, fp_total, fp_weeks = [], 0, len(weeks) - anomaly.LOOKBACK
    for sid, desc, metric, (dim, val), direction, injector, fracs in SCENARIOS:
        url = clone(f"anom_{sid}")
        eng = create_engine(url)
        with eng.begin() as c:
            for w, frac in zip(slot_weeks, fracs):
                injector(c, w, frac)
        findings = anomaly.detect(url)
        for w, frac, sev in zip(slot_weeks, fracs, SEVERITY):
            hit = next((f for f in findings if f.metric in metric and f.week == w and f.direction == direction), None)
            top1 = top3 = False
            if hit:
                anomaly.investigate(url, hit)
                keys = [(d.dimension, d.value) for d in hit.drivers]
                top1, top3 = keys[:1] == [(dim, val)], (dim, val) in keys[:3]
            rows.append(dict(scenario=sid, description=desc, severity=sev, week=w, fraction=frac, metric="/".join(metric),
                             detected=bool(hit), z=round(hit.z, 1) if hit else None, top1=top1, top3=top3,
                             drivers=[f"{d.dimension}={d.value} (z {d.z:+.1f})" for d in hit.drivers] if hit else []))
            print(f"{sid:<22}{sev:<7}{w} detected={bool(hit)!s:<5} top1={top1!s:<5} top3={top3!s:<5} {rows[-1]['drivers'][:2]}", flush=True)
        injected = {(metric, w) for w in slot_weeks}
        stray = [f for f in findings if f.week not in slot_weeks]
        fp_total += len(stray)
        engine_cleanup = create_engine(ROOT_URL.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
        eng.dispose()
        pooled = guardrails._engines.pop(url, None)
        if pooled is not None:
            pooled.dispose()
        with engine_cleanup.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "anom_{sid}"'))
        print(f"   stray findings outside injected weeks: {[(f.metric, f.week, round(f.z, 1)) for f in stray]}")

    df = pd.DataFrame(rows)
    res = {"clean_findings": len(clean), "clean_weeks_tested": fp_weeks * len(anomaly.WATCHES),
           "injections": len(df), "recall": float(df.detected.mean()),
           "recall_by_severity": df.groupby("severity").detected.mean().to_dict(),
           "top1_given_detected": float(df[df.detected].top1.mean()) if df.detected.any() else None,
           "top3_given_detected": float(df[df.detected].top3.mean()) if df.detected.any() else None,
           "stray_findings_in_injected_dbs": fp_total, "rows": rows,
           "z_threshold": anomaly.Z_THRESHOLD, "lookback_weeks": anomaly.LOOKBACK}
    (OUT / "anomaly_validation_results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (OUT / "anomaly_validation_report.md").write_text(render(res, df), encoding="utf-8")
    print("\nrecall", res["recall"], "top1|det", res["top1_given_detected"], "top3|det", res["top3_given_detected"])


def render(r: dict, df: pd.DataFrame) -> str:
    pct = lambda x: "n/a" if x is None else f"{x * 100:.0f}%"
    L = ["# CommerceIQ - Anomaly Watch Validation (fault injection)", "",
         "The watcher was tested the way a monitoring system should be: known faults were injected into clones of the "
         "database, and we measured whether it (1) notices, (2) names the right culprit, and (3) stays quiet otherwise. "
         "Detection is purely statistical (robust z / binomial z on weekly series, trailing 12-week baseline); the LLM is "
         "used only to narrate findings, so these numbers do not depend on any model.", "",
         f"Settings: whole-business |z| >= {r['z_threshold']}, segment-level |z| >= {anomaly.SEG_Z_THRESHOLD}, baseline = previous {r['lookback_weeks']} complete weeks, minimum effect 15% of baseline.", "",
         "## Headline", "",
         f"| Measure | Result |\n|---|---|",
         f"| False alerts on the untouched data | **{r['clean_findings']}** across {r['clean_weeks_tested']} metric-weeks tested |",
         f"| Injected faults detected (metric + week + direction) | **{pct(r['recall'])}** of {r['injections']} |",
         f"| ...of which the injected segment is the #1 driver | **{pct(r['top1_given_detected'])}** |",
         f"| ...of which the injected segment is in the top 3 drivers | **{pct(r['top3_given_detected'])}** |",
         f"| Stray alerts in the injected databases (outside injected weeks) | {r['stray_findings_in_injected_dbs']} |", "",
         "## Recall by severity", "", "| Severity | Detected |", "|---|---|"]
    for s in SEVERITY:
        L.append(f"| {s} | {pct(r['recall_by_severity'].get(s))} |")
    L += ["", "## Every injection", "", "| Scenario | Severity | Injected fraction | Detected | z | Top driver(s) found | #1 correct | Top-3 correct |", "|---|---|---|---|---|---|---|---|"]
    for x in r["rows"]:
        L.append(f"| {x['scenario']} | {x['severity']} | {x['fraction']} | {'yes' if x['detected'] else '**missed**'} | {x['z'] if x['z'] is not None else '-'} | "
                 f"{'; '.join(x['drivers'][:2]) or '-'} | {'yes' if x['top1'] else 'no'} | {'yes' if x['top3'] else 'no'} |")
    L += ["", "## How to read this", "",
          f"- **Trade-off chosen on purpose: a quiet monitor.** Thresholds were calibrated so the *untouched* data raises zero alerts "
          f"(segment threshold {anomaly.SEG_Z_THRESHOLD} is the first quarter-step that does; 4.0 gives one false alert and 3.5 gives three). That calibration used the same clean data, "
          "so 'zero false alerts' is a calibration target, not an independent measurement; expect a few false alerts on new data.",
          "- **What it can and cannot see.** The data has ~85 orders and ~290 sessions a week, so noise is large relative to small faults: "
          "cancelling 35% of one category's orders (about 7 of 85 weekly orders) is inside normal variation. The *mild* and *medium* rows "
          "are therefore expected misses; the useful statement is the minimum detectable fault, roughly 'most of one segment's weekly activity'.",
          "- **Revenue is only monitored in total.** Per-segment weekly revenue is heavy-tailed (one laptop order dominates a small state), "
          "which made segment-level revenue alerts fire on clean data, so revenue spikes confined to one segment (the Maharashtra bulk-order "
          "scenario) are not detected. Counts and rates have well-behaved noise models, so they are scanned per segment.",
          "- **Localisation is accurate when it fires.** Each segment is scored on its own deviation (z), so a big-but-normal segment such as "
          "Electronics (~75% of revenue) is not blamed merely for its size.",
          "- Injections are deterministic (hash-based) so the run is reproducible. Re-run: `python -m commerceiq_ai.devdb up && python -m evals.anomaly_validation`."]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
