"""pytest plugin that records every test result and writes reports/test_results.json.

It is only active when COMMERCEIQ_RECORD=1 (set by tests/run_all_tests.py), so a quick
`pytest -k something` never overwrites the official full-run results.

For each test it stores: layer (unit / integration / ...), file, outcome, duration, and the
plain-English explanation taken from the test's docstring.
"""
import json
import os
import platform
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("COMMERCEIQ_RESULTS", ROOT / "reports" / "test_results.json"))
ENABLED = os.environ.get("COMMERCEIQ_RECORD") == "1"
LAYERS = ("unit", "integration", "data", "security", "ui")

_records, _meta, _t0 = {}, {}, [0.0]


def pytest_sessionstart(session):
    _t0[0] = time.time()


def pytest_collection_modifyitems(items):
    for item in items:
        parts = Path(str(item.fspath)).relative_to(ROOT / "tests").parts
        layer = parts[0] if parts[0] in LAYERS else "other"
        if layer in LAYERS:
            item.add_marker(layer)                      # tests/unit/* -> @pytest.mark.unit, etc.
        doc = (getattr(item.obj, "__doc__", None) or "").strip()
        _meta[item.nodeid] = {"layer": layer, "file": "/".join(parts), "doc": " ".join(doc.split())}


def pytest_runtest_logreport(report):
    if not ENABLED:
        return
    failed_setup = report.when == "setup" and report.outcome != "passed"
    if report.when != "call" and not failed_setup and not (report.when == "teardown" and report.failed):
        return
    rec = _records.setdefault(report.nodeid, {"duration_s": 0.0})
    rec["duration_s"] = round(rec["duration_s"] + report.duration, 4)
    if report.when == "teardown":
        rec["outcome"] = "error"
    else:
        rec["outcome"] = "error" if failed_setup and report.failed else report.outcome
    if report.outcome != "passed":
        longrepr = report.longrepr
        if isinstance(longrepr, tuple):                     # skip reason
            rec["message"] = str(longrepr[-1])
        else:
            rec["message"] = str(getattr(getattr(longrepr, "reprcrash", None), "message", longrepr))[:600]


def pytest_sessionfinish(session, exitstatus):
    if not ENABLED:
        return
    tests = []
    for nodeid, rec in _records.items():
        m = _meta.get(nodeid, {"layer": "other", "file": nodeid.split("::")[0], "doc": ""})
        tests.append({"id": nodeid, **m, **rec})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "wall_seconds": round(time.time() - _t0[0], 2),
        "exit_status": int(exitstatus),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "tests": sorted(tests, key=lambda t: t["id"]),
    }, indent=1), encoding="utf-8")
