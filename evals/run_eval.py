"""Run the golden set against the agent. Resumable; writes reports/ai_eval_<config>__<model>.json

    python -m evals.run_eval --config full            # governed metrics + docs (default agent)
    python -m evals.run_eval --config sql_only        # ablation: schema + free-form SQL only
    python -m evals.run_eval --config full --ids kpi_revenue,kpi_orders
Runs against the throw-away dev database (python -m commerceiq_ai.devdb up), never the real one.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

from commerceiq_ai import devdb
from commerceiq_ai.agent import CONFIGS, Agent
from commerceiq_ai.llm import LLM
from commerceiq_ai.rag import DocIndex

from .golden import build_cases
from .scoring import score_execution, score_text, ungrounded_numbers

OUT_DIR = Path(__file__).resolve().parent.parent / "reports"


def run_case(agent: Agent, case: dict) -> dict:
    ans = agent.ask(case["question"])
    sc = score_text(case["expect"], ans.text)
    exec_ok = score_execution(case["expect"], ans.results) if case["group"] != "docs" else None
    return {
        "id": case["id"], "group": case["group"], "split": case["split"], "question": case["question"], "answer": ans.text,
        "correct": sc["correct"], "exec_correct": exec_ok, "checks": sc,
        "ungrounded": ungrounded_numbers(ans.text, case["question"], ans.results) if case["group"] != "docs" else [],
        "tools": [s.tool for s in ans.steps], "tool_errors": sum(1 for s in ans.steps if not s.ok),
        "used_metric_layer": any(s.tool == "query_metric" and s.ok for s in ans.steps),
        "used_docs": any(s.tool == "search_docs" for s in ans.steps),
        "doc_hit": (case["docs"] in ans.doc_sources) if case.get("docs") else None,
        "sql": [s.sql for s in ans.steps if s.sql][-1:] , "seconds": round(ans.seconds, 1),
        "prompt_tokens": ans.usage.prompt_tokens, "completion_tokens": ans.usage.completion_tokens,
        "llm_calls": ans.usage.llm_calls, "error": ans.error, "blocked_by": ans.blocked_by,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="full", choices=list(CONFIGS))
    ap.add_argument("--ids", default="")
    ap.add_argument("--groups", default="")
    ap.add_argument("--split", default="all", choices=["all", "dev", "heldout"])
    ap.add_argument("--tag", default="", help="suffix for the output file, e.g. v1 / v2")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--model", default=None)
    ap.add_argument("--db", default=devdb.URL)
    a = ap.parse_args()
    if a.db != devdb.URL:
        sys.exit("Refusing to evaluate against a database other than the throw-away dev DB.")

    llm = LLM() if not a.model else LLM(__import__("commerceiq_ai.config", fromlist=["x"]).load_llm_config(model=a.model))
    docs = DocIndex(llm) if "search_docs" in CONFIGS[a.config]["tools"] else None
    agent = Agent(llm, a.db, docs, config=a.config, trace=False)
    cases = build_cases(a.split)
    if a.ids:
        cases = [c for c in cases if c["id"] in a.ids.split(",")]
    if a.groups:
        cases = [c for c in cases if c["group"] in a.groups.split(",")]
    if a.limit:
        cases = cases[:a.limit]

    safe_model = re.sub(r"[^\w.-]+", "_", llm.cfg.model)
    out_file = OUT_DIR / f"ai_eval_{a.config}__{safe_model}{'__' + a.tag if a.tag else ''}.json"
    done = {}
    if out_file.exists():
        done = {r["id"]: r for r in json.loads(out_file.read_text(encoding="utf-8"))["results"]}
    results = dict(done)
    t0 = time.time()
    for i, case in enumerate(cases, 1):
        if case["id"] in done:
            continue
        r = run_case(agent, case)
        results[case["id"]] = r
        flag = "PASS" if r["correct"] else "FAIL"
        print(f"[{i}/{len(cases)}] {flag} {case['id']:<24} {r['seconds']:>5.1f}s tools={r['tools']} {'ERR '+r['error'] if r['error'] else ''}", flush=True)
        out_file.write_text(json.dumps({"config": a.config, "model": llm.cfg.model, "provider": llm.cfg.provider,
                                        "tag": a.tag, "results": list(results.values())}, indent=1, default=str), encoding="utf-8")
    ok = sum(r["correct"] for r in results.values())
    print(f"\n{a.config} / {llm.cfg.model}: {ok}/{len(results)} correct, {time.time() - t0:.0f}s this run")


if __name__ == "__main__":
    main()
