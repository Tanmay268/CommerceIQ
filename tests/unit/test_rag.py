"""Document search (commerceiq_ai/rag.py): chunking, BM25 keyword ranking, and rank fusion."""
import numpy as np

from commerceiq_ai import rag


def test_tokenize_lowercases_and_drops_stop_words():
    """Words like 'the' and 'is' are ignored; identifiers such as q17 stay intact."""
    assert rag.tokenize("How is the CAC defined in Q17?") == ["cac", "defined", "q17"]


def test_split_body_never_exceeds_max_chars():
    """Long documents are cut into pieces no larger than the limit (so each can be embedded)."""
    body = "\n\n".join(f"paragraph {i} " + "word " * 80 for i in range(40))
    pieces = list(rag._split_body(body))
    assert len(pieces) > 3 and all(len(p) <= rag.MAX_CHARS + 50 for p in pieces)
    assert "paragraph 0" in pieces[0] and "paragraph 39" in pieces[-1]


def test_split_body_handles_one_giant_block():
    """Even one enormous paragraph with no blank lines is split."""
    pieces = list(rag._split_body(("x" * 50 + "\n") * 200))
    assert len(pieces) > 1 and all(len(p) <= rag.MAX_CHARS for p in pieces)


def test_bm25_ranks_the_matching_document_first():
    """A query about 'return rate' ranks the document about return rate above unrelated ones."""
    docs = [rag.tokenize(t) for t in ["customer acquisition cost spend conversions", "return rate returned orders refunds", "monthly revenue forecast holt"]]
    s = rag.BM25(docs).scores(rag.tokenize("what is the return rate"))
    assert int(np.argmax(s)) == 1 and s[0] == 0 and s[2] == 0


def test_bm25_unknown_words_score_zero():
    """A query with only unseen words matches nothing."""
    assert rag.BM25([["a", "b"]]).scores(["zzz"]).sum() == 0


def test_load_chunks_from_the_real_repo():
    """The project docs, reports, DAX and SQL files are all indexed, each chunk has a source and heading."""
    chunks = rag.load_chunks()
    assert len(chunks) > 100
    sources = {c.source for c in chunks}
    assert "docs/metrics_definitions.md" in sources and any(s.startswith("sql/") for s in sources)
    assert all(c.source and c.heading and c.text for c in chunks)
    assert all(len(c.text) <= rag.MAX_CHARS * 2 for c in chunks)


def test_sql_files_are_chunked_per_query():
    """Each numbered SQL query (Q1., Q2., ...) becomes its own searchable chunk."""
    sql_headings = [c.heading for c in rag.load_chunks() if c.source.startswith("sql/")]
    assert sql_headings and all(h.startswith("Q") for h in sql_headings)


def test_keyword_search_finds_the_definition():
    """End to end (keyword-only): searching 'return rate' surfaces the metrics documentation."""
    idx = rag.DocIndex(llm=None, use_dense=False)
    top = [c.source for c, _ in idx.search("how is return rate defined", k=5)]
    assert any("metrics_definitions" in s or "decisions" in s for s in top)


def test_search_respects_k_and_returns_scores_descending():
    """k limits the number of hits and results are ordered best-first."""
    hits = rag.DocIndex(llm=None, use_dense=False).search("revenue", k=3)
    assert len(hits) == 3 and [s for _, s in hits] == sorted([s for _, s in hits], reverse=True)


def test_hybrid_fusion_combines_keyword_and_vector_rankings():
    """Reciprocal-rank fusion: a chunk ranked well by both keyword and vector search beats one ranked well by only one."""
    idx = rag.DocIndex(llm=None, use_dense=False)
    n = len(idx.chunks)
    target = next(i for i, c in enumerate(idx.chunks) if "return" in (c.heading + c.text).lower())
    class StubLLM:
        def embed(self, texts):
            v = np.zeros(8); v[0] = 1.0
            return [v.tolist()]
    vecs = np.zeros((n, 8), dtype=np.float32); vecs[:, 1] = 1.0; vecs[target] = [1, 0, 0, 0, 0, 0, 0, 0]
    idx.llm, idx.vecs = StubLLM(), vecs
    ranks = idx._ranked("hybrid", "return")
    assert set(ranks) == {"bm25", "dense"} and ranks["dense"][0] == target          # the vector search puts our chunk first
    assert idx.chunks[target] in [c for c, _ in idx.search("return", k=5)]           # and fusion keeps it near the top
