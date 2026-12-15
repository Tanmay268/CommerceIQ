"""Retrieval quality of the doc search: BM25 vs dense vs hybrid (RRF). Cheap, deterministic, no chat LLM.
    python -m evals.retrieval_eval  ->  reports/ai_retrieval_report.md"""

import json
from pathlib import Path

from commerceiq_ai.llm import LLM
from commerceiq_ai.rag import DocIndex

OUT = Path(__file__).resolve().parent.parent / "reports"

# (query, acceptable source files, optional heading keyword that must appear in the retrieved chunk's heading or text)
CASES = [
    ("how is customer acquisition cost calculated", ["docs/metrics_definitions.md", "sql/04_marketing_analysis.sql"], "cac"),
    ("why is ROAS only a proxy", ["docs/metrics_definitions.md"], "roas"),
    ("what counts as a completed order", ["docs/metrics_definitions.md"], "completed"),
    ("definition of repeat purchase rate", ["docs/metrics_definitions.md"], "repeat"),
    ("how are churn risk tiers defined", ["docs/metrics_definitions.md"], "risk"),
    ("which query computes signup month cohort retention", ["sql/02_customer_analysis.sql", "sql/05_advanced_analysis.sql"], "cohort"),
    ("why did the dashboard and SQL disagree on revenue", ["reports/metrics_validation_report.md"], "discrepanc"),
    ("how do RFM scores handle ties", ["docs/metrics_definitions.md", "reports/segmentation_validation_report.md"], "tie"),
    ("what is the dax measure for return rate", ["powerbi/dax_measures.md"], "return"),
    ("how was the revenue forecast backtested", ["reports/forecast_backtest.md"], "backtest"),
    ("why is the last month of revenue lower", ["docs/metrics_definitions.md"], "partial"),
    ("session conversion funnel stages", ["docs/metrics_definitions.md", "sql/04_marketing_analysis.sql"], "funnel"),
    ("which data cleaning issues were injected and detected", ["reports/validation_report.md", "reports/decisions_log.md"], "inject"),
    ("how does the page load performance scale with data size", ["reports/performance_benchmark.md"], "scal"),
    ("what is the net revenue definition", ["docs/metrics_definitions.md"], "net revenue"),
    ("which products have highest margin sql", ["sql/03_product_analysis.sql"], "margin"),
    ("why was PostgreSQL chosen over SQLite", ["docs/decisions.md", "reports/decisions_log.md"], "postgres"),
    ("customer lifetime value definition", ["docs/metrics_definitions.md"], "clv"),
    ("marketing channel ctr and spend query", ["sql/04_marketing_analysis.sql"], "ctr"),
    ("what is the star schema for power bi", ["powerbi/dax_measures.md", "docs/architecture.md"], "star"),
]


def evaluate(idx, mode, k=3):
    hit1 = hit3 = rr = 0.0
    misses = []
    for q, srcs, kw in CASES:
        res = idx.search(q, k=k, mode=mode)
        ranks = [i for i, (c, _) in enumerate(res) if c.source in srcs and kw in (c.heading + " " + c.text).lower()]
        if ranks:
            hit3 += 1
            hit1 += ranks[0] == 0
            rr += 1 / (ranks[0] + 1)
        else:
            misses.append(q)
    n = len(CASES)
    return dict(hit1=hit1 / n, hit3=hit3 / n, mrr=rr / n, misses=misses)


def main():
    idx = DocIndex(LLM())
    res = {m: evaluate(idx, m) for m in (["bm25", "dense", "hybrid"] if idx.vecs is not None else ["bm25"])}
    L = ["# CommerceIQ - Retrieval evaluation", "",
         f"{len(CASES)} questions over {len(idx.chunks)} chunks of the project's own documentation. A hit means the right file *and* a chunk that actually contains the key term "
         "(source-only matching would overstate quality). Matching is deliberately strict: only the listed files count, so a retrieved chunk from another document "
         "that also answers the question is scored as a miss; read these as lower bounds.", "",
         "| Retriever | Hit@1 | Hit@3 | MRR@3 |", "|---|---|---|---|"]
    for m, r in res.items():
        L.append(f"| {m}{' (BM25 + embeddings, RRF)' if m == 'hybrid' else ''} | {r['hit1'] * 100:.0f}% | {r['hit3'] * 100:.0f}% | {r['mrr']:.2f} |")
    for m, r in res.items():
        if r["misses"]:
            L += ["", f"Misses ({m}): " + "; ".join(r["misses"])]
    (OUT / "ai_retrieval_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    (OUT / "ai_retrieval_results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
