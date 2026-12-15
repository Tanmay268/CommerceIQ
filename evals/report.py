"""Merge reports/ai_eval_*.json into reports/ai_eval_report.md.   python -m evals.report"""

import json
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "reports"
GROUPS = ["kpi", "breakdown", "time", "marketing", "docs"]


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def pct(k, n):
    if n == 0:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{k / n * 100:.0f}% ({k}/{n}; 95% CI {lo * 100:.0f}-{hi * 100:.0f}%)"


def split_of(r):
    return r.get("split") or ("heldout" if r["id"].startswith("h_") else "dev")


def load_runs():
    runs = {}
    for f in sorted(OUT.glob("ai_eval_*__*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        tag = d.get("tag") or (f.stem.split("__")[2] if f.stem.count("__") >= 2 else "")
        runs[f.stem] = dict(config=d["config"], model=d["model"], tag=tag, results=d["results"], file=f.name)
    return runs


def stats(rs):
    n = len(rs)
    non_docs = [r for r in rs if r["group"] != "docs"]
    docs = [r for r in rs if r["group"] == "docs"]
    steps = sum(len(r["tools"]) for r in rs)
    errs = sum(r["tool_errors"] for r in rs)
    return dict(
        n=n, correct=sum(r["correct"] for r in rs),
        exec_k=sum(1 for r in non_docs if r["exec_correct"]), exec_n=len(non_docs),
        halluc_k=sum(1 for r in non_docs if r["ungrounded"]), halluc_n=len(non_docs),
        metric_layer=sum(1 for r in rs if r["used_metric_layer"]),
        doc_hit_k=sum(1 for r in docs if r.get("doc_hit")), doc_n=len(docs),
        sec=sum(r["seconds"] for r in rs) / max(n, 1), tok=sum(r["prompt_tokens"] + r["completion_tokens"] for r in rs) / max(n, 1),
        calls=steps / max(n, 1), err_rate=errs / max(steps, 1), model_errors=sum(1 for r in rs if r["error"]),
        by_group={g: (sum(r["correct"] for r in rs if r["group"] == g), sum(1 for r in rs if r["group"] == g)) for g in GROUPS})


def row(label, st):
    return (f"| {label} | {pct(st['correct'], st['n'])} | {pct(st['exec_k'], st['exec_n'])} | {pct(st['halluc_k'], st['halluc_n'])} | "
            f"{st['sec']:.0f}s | {st['tok']:.0f} | {st['calls']:.1f} | {st['err_rate'] * 100:.0f}% |")


HEAD = "| Run | Answer accuracy | Tool result contained the truth | Answers with an ungrounded number | Avg latency | Avg tokens | Tool calls / q | Tool-call error rate |\n|---|---|---|---|---|---|---|---|"


def main():
    runs = load_runs()
    L = ["# CommerceIQ - AI Analyst Evaluation", "",
         "Every expected answer is computed independently with pandas from `data/cleaned/*.csv` (no SQL, no metric layer), so a wrong agent answer cannot be "
         "'confirmed' by the same bug. Scoring is strict: counts must match exactly; other numbers within 0.2% (or one-decimal rounding for small values); "
         "K/M/L/Cr suffixes and ₹/commas are parsed. **Answer accuracy** judges the final text; **tool result contained the truth** judges the data the agent "
         "retrieved, independent of wording; **ungrounded number** flags answers quoting a figure that appears in no tool result (a hallucination proxy).", ""]
    for name, r in runs.items():
        pass
    main_run = next((k for k, r in runs.items() if r["config"] == "full" and r["tag"] == "v2"), None)
    v1 = next((k for k, r in runs.items() if r["config"] == "full" and r["tag"] == "v1"), None)

    if main_run:
        rs = runs[main_run]["results"]
        held = [r for r in rs if split_of(r) == "heldout"]
        dev = [r for r in rs if split_of(r) == "dev"]
        L += [f"Model: `{runs[main_run]['model']}` (free, local, CPU-only laptop). Temperature 0, single run.", "",
              "## Headline: held-out questions", "",
              "These 21 questions were written *before* the final prompt was evaluated and never used for tuning, so this is the number to quote.", "",
              HEAD, row("**full agent** (governed metrics + docs + SQL fallback), held-out", stats(held)), ""]
        L += ["### By question type (held-out)", "", "| Type | Accuracy |", "|---|---|"]
        for g in GROUPS:
            k, n = stats(held)["by_group"][g]
            if n:
                L.append(f"| {g} | {pct(k, n)} |")
        L += [""]
        if v1:
            L += ["## Eval-driven improvement on the dev set (48 questions)", "",
                  "v1 failures on this set showed the 8B model mis-scoping questions (adding date filters, grouping a single total by month/state, excluding "
                  "'partial' months because the prompt mentioned them). v2 changed the prompt rules (default to the whole range, group only when a breakdown "
                  "is asked, never drop partial months) and tool descriptions. **Caveat: v2 was tuned on these same questions, so its dev score is optimistic; "
                  "use the held-out table above for an unbiased number.**", "", HEAD,
                  row("v1 prompt, dev", stats(runs[v1]["results"])), row("v2 prompt, dev", stats(dev)), ""]
        ab = [(k, r) for k, r in runs.items() if r["tag"] == "ablation"]
        if ab:
            L += ["## Ablation: what does the governed metric layer buy? (held-out questions)", "",
                  "Same model, same questions, different tool access. `sql_only` is a naive text-to-SQL bot given only the schema; `sql_docs` adds documentation search "
                  "but no governed metrics.", "", HEAD, row("**full** (metrics + docs + SQL)", stats(held))]
            for k, r in ab:
                sub = [x for x in r["results"] if split_of(x) == "heldout"]
                L.append(row({"sql_docs": "SQL + docs (no metric layer)", "sql_only": "SQL only (schema, no metric layer, no docs)"}.get(r["config"], r["config"]), stats(sub)))
            L += ["", "Docs questions cannot be answered by `sql_only` (no search tool) and count as failures there; compare the non-docs columns for a like-for-like view.", ""]
        L += ["## Retrieval (RAG) quality", ""]
        rp = OUT / "ai_retrieval_report.md"
        L += [(rp.read_text(encoding="utf-8").split("\n", 1)[1] if rp.exists() else "_Run `python -m evals.retrieval_eval`._"), ""]
        L += ["## Every miss in the main run", "", "| Question | Expected | Agent answered | Tools |", "|---|---|---|---|"]
        from .golden import build_cases
        exp = {c["id"]: c["expect"] for c in build_cases()}
        for r in rs:
            if not r["correct"]:
                e = exp.get(r["id"], {})
                want = ", ".join([f"{x:,.2f}" for x in e.get("numbers", [])] + e.get("entities", []) + [s[0] for s in e.get("any_of", [])])
                L.append(f"| {r['question']} | {want} | {r['answer'][:150].replace('|', '/')} | {', '.join(r['tools']) or '-'} |")
        L += [""]
    L += ["## Method and caveats", "",
          f"- Runs: {', '.join(f'`{r['file']}`' for r in runs.values())}.",
          "- n is small (tens of questions), single run at temperature 0; confidence intervals are Wilson 95% and are wide. Treat differences under ~15 points as noise.",
          "- The v2 *dev* latency average is inflated: the machine slept for a few hours during that run, so per-question latency there is unreliable. The held-out and ablation rows were measured without interruption and are the representative figures.",
          "- A tool-call error rate of 25-38% means the model often sent an invalid request (bad filter value, wrong dimension) and recovered after the error message; self-correction is part of why accuracy holds up.",
          "- A 8B model on CPU takes 20-60 s per answer; latency/token columns are for that setup, not for a hosted model.",
          "- Re-run: `python -m commerceiq_ai.devdb up`, then `python -m evals.run_eval --config full --tag v2`, then `python -m evals.report`.", ""]
    (OUT / "ai_eval_report.md").write_text("\n".join(L), encoding="utf-8")
    print("wrote reports/ai_eval_report.md")


if __name__ == "__main__":
    main()
