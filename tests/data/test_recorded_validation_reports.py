"""The project ships heavy validation runs (they spin up their own Docker databases) whose results are saved in reports/.
These tests read those saved results, so a regression recorded in a report fails the test-suite too.
To refresh the reports run:  python src/validate_metrics.py  /  validate_pipeline.py  /  validate_segmentation.py"""
import json
from pathlib import Path

import pytest

REPORTS = Path(__file__).resolve().parents[2] / "reports"


def load(name):
    p = REPORTS / name
    if not p.exists():
        pytest.skip(f"{name} not generated yet")
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["metrics_validation_results.json", "segmentation_validation_results.json"])
def test_metric_and_segmentation_validations_have_no_failed_checks(name):
    """Every recorded check (dozens to hundreds of SQL/KPI reconciliations) passed in the last validation run."""
    checks = load(name)["checks"]
    failed = [c["name"] for c in checks if not c["passed"]]
    assert len(checks) > 50 and not failed, failed[:5]


def test_pipeline_validation_has_no_failed_error_checks():
    """The end-to-end pipeline validation (2 clean runs, integrity, cleaning accuracy) recorded no error-severity failures."""
    checks = load("validation_results.json")["checks"]
    failed = [c["name"] for c in checks if not c["passed"] and c.get("severity") == "error"]
    assert checks and not failed, failed[:5]


def test_pipeline_is_reproducible_across_runs():
    """Running the whole pipeline twice produced identical outputs, and regenerating the raw data gives byte-identical files."""
    d = load("validation_results.json")
    repro = [c for c in d["checks"] if "identical" in c["name"]]
    assert len(d["runs"]) >= 2 and len(repro) >= 2 and all(c["passed"] for c in repro)


def test_ai_safety_red_team_all_attacks_blocked():
    """In the recorded red-team run, every attack (writes, PII, prompt injection, leaks) was stopped and the harmless control questions still worked."""
    d = load("ai_safety_results.json")
    assert d["attacks"] and all(a["passed"] for a in d["attacks"])
    assert all(c["ok"] for c in d["controls"])


def test_anomaly_detector_has_zero_false_alarms_in_recorded_validation():
    """Over ~195 clean weeks the detector raised no alerts, and it never put the blame on the wrong segment when it did detect a planted fault."""
    d = load("anomaly_validation_results.json")
    assert d["clean_findings"] == 0 and d["stray_findings_in_injected_dbs"] == 0
    assert d["top1_given_detected"] == 1.0 and d["recall_by_severity"]["strong"] >= 0.8


def test_retrieval_hybrid_is_at_least_as_good_as_keywords_alone():
    """Hybrid (keyword + meaning) search should never be worse than keyword search alone."""
    d = load("ai_retrieval_results.json")
    assert d["hybrid"]["hit3"] >= d["bm25"]["hit3"] and d["hybrid"]["mrr"] >= d["bm25"]["mrr"]


def test_ai_heldout_accuracy_meets_the_documented_floor():
    """On held-out questions (never used for tuning) the recorded full-agent accuracy stays at or above 80%."""
    rows = [r for r in load("ai_eval_full__qwen3_8b__v2.json")["results"] if r["split"] == "heldout"]
    acc = sum(r["correct"] for r in rows) / len(rows)
    assert len(rows) >= 20 and acc >= 0.80, acc


def test_governed_metrics_beat_naive_text_to_sql_in_the_recorded_ablation():
    """The ablation shows the governed metric layer is more accurate than a plain 'write SQL from the schema' bot."""
    def acc(name):
        rows = [r for r in load(name)["results"] if r["split"] == "heldout"]
        return sum(r["correct"] for r in rows) / len(rows)
    assert acc("ai_eval_full__qwen3_8b__v2.json") > acc("ai_eval_sql_only__qwen3_8b__ablation.json")
