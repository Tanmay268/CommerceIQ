"""Hybrid retrieval over the project's own documentation (definitions, decisions, validation reports,
DAX measures, SQL). BM25 (exact terms like 'CAC', 'Q17') + dense embeddings (meaning), fused with
reciprocal-rank fusion. Embeddings come from a free local model (nomic-embed-text via Ollama) and are
cached on disk; if the embedding server is down it degrades to BM25-only instead of failing."""

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import ROOT

SOURCES = ["README.md", "docs/*.md", "reports/*.md", "powerbi/dax_measures.md", "sql/0[1-5]_*.sql"]
INDEX_DIR = ROOT / "data" / "ai_index"
MAX_CHARS = 1100
_TOKEN = re.compile(r"[a-z0-9_]+")
_STOP = set("the a an of to in and or is are for on with by as at it this that be from how what which".split())


@dataclass
class Chunk:
    source: str
    heading: str
    text: str

    @property
    def embed_text(self) -> str:
        return f"{self.source} > {self.heading}\n{self.text}"[:1800]


def tokenize(s: str) -> list:
    return [t for t in _TOKEN.findall(s.lower()) if t not in _STOP]


def _split_body(body: str):
    buf = ""
    for para in re.split(r"\n\s*\n|\n(?=\|)", body):
        if len(buf) + len(para) > MAX_CHARS and buf:
            yield buf.strip()
            buf = ""
        while len(para) > MAX_CHARS:                      # very long block: hard split on line boundaries
            cut = para.rfind("\n", 0, MAX_CHARS) or MAX_CHARS
            yield para[:cut].strip()
            para = para[cut:]
        buf += para + "\n\n"
    if buf.strip():
        yield buf.strip()


def load_chunks() -> list:
    chunks = []
    for pattern in SOURCES:
        for path in sorted(ROOT.glob(pattern)):
            rel = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".sql":
                parts = re.split(r"(?m)^(?=-- Q\d+\.)", text)
                for p in parts:
                    m = re.match(r"-- (Q\d+\.[^\n]*)", p)
                    if m:
                        chunks.append(Chunk(rel, m.group(1).strip(), p.strip()[:MAX_CHARS * 2]))
                continue
            heading_stack, body = [], []
            def flush():
                b = "\n".join(body).strip()
                if b:
                    for piece in _split_body(b):
                        chunks.append(Chunk(rel, " > ".join(heading_stack) or path.stem, piece))
                body.clear()
            in_code = False
            for line in text.splitlines():
                if line.lstrip().startswith("```"):
                    in_code = not in_code
                m = None if in_code else re.match(r"^(#{1,4})\s+(.*)", line)
                if m:
                    flush()
                    level = len(m.group(1))
                    del heading_stack[level - 1:]
                    heading_stack.append(m.group(2).strip())
                else:
                    body.append(line)
            flush()
    return chunks


class BM25:
    def __init__(self, docs: list, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype=float)
        self.avg = self.len.mean() or 1.0
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: list) -> np.ndarray:
        out = np.zeros(len(self.tf))
        for t in set(query):
            if t not in self.idf:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t, 0)
                if f:
                    out[i] += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return out


class DocIndex:
    def __init__(self, llm=None, use_dense: bool = True):
        self.chunks = load_chunks()
        self.bm25 = BM25([tokenize(c.heading + " " + c.text) for c in self.chunks])
        self.llm, self.vecs = llm, None
        if use_dense and llm is not None:
            self.vecs = self._load_or_build_vectors()

    def _load_or_build_vectors(self):
        key = hashlib.sha256(("|".join(c.embed_text for c in self.chunks) + self.llm.cfg.embed_model).encode()).hexdigest()[:16]
        f = INDEX_DIR / f"vectors_{key}.npy"
        if f.exists():
            return np.load(f)
        try:
            v = np.array(self.llm.embed([c.embed_text for c in self.chunks]), dtype=np.float32)
        except Exception as e:  # embedding server unavailable -> BM25 only
            print(f"[rag] dense embeddings unavailable ({type(e).__name__}); using BM25 only")
            return None
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        for old in INDEX_DIR.glob("vectors_*.npy"):
            old.unlink()
        np.save(f, v)
        return v

    def _ranked(self, mode: str, query: str) -> dict:
        ranks = {}
        if mode in ("bm25", "hybrid"):
            s = self.bm25.scores(tokenize(query))
            ranks["bm25"] = [i for i in np.argsort(-s)[:30] if s[i] > 0]
        if mode in ("dense", "hybrid") and self.vecs is not None:
            q = np.array(self.llm.embed([query])[0], dtype=np.float32)
            q /= np.linalg.norm(q) + 1e-9
            ranks["dense"] = list(np.argsort(-(self.vecs @ q))[:30])
        return ranks

    def search(self, query: str, k: int = 4, mode: str = "hybrid") -> list:
        ranks = self._ranked(mode, query)
        fused = Counter()
        for lst in ranks.values():
            for r, i in enumerate(lst):
                fused[int(i)] += 1.0 / (60 + r + 1)          # reciprocal rank fusion
        return [(self.chunks[i], score) for i, score in fused.most_common(k)]
