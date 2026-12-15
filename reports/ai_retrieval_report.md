# CommerceIQ - Retrieval evaluation

20 questions over 467 chunks of the project's own documentation. A hit means the right file *and* a chunk that actually contains the key term (source-only matching would overstate quality). Matching is deliberately strict: only the listed files count, so a retrieved chunk from another document that also answers the question is scored as a miss; read these as lower bounds.

| Retriever | Hit@1 | Hit@3 | MRR@3 |
|---|---|---|---|
| bm25 | 40% | 55% | 0.46 |
| dense | 50% | 75% | 0.62 |
| hybrid (BM25 + embeddings, RRF) | 50% | 85% | 0.66 |

Misses (bm25): why is ROAS only a proxy; how are churn risk tiers defined; why did the dashboard and SQL disagree on revenue; how was the revenue forecast backtested; session conversion funnel stages; how does the page load performance scale with data size; which products have highest margin sql; customer lifetime value definition; marketing channel ctr and spend query

Misses (dense): why is ROAS only a proxy; definition of repeat purchase rate; how do RFM scores handle ties; session conversion funnel stages; how does the page load performance scale with data size

Misses (hybrid): why is ROAS only a proxy; how do RFM scores handle ties; session conversion funnel stages
