"""Semantic-ish search over notes and tasks, pure Python.

TF-IDF + cosine similarity: no external API keys, no network calls, works
offline on personal data. The `rank()` interface is deliberately small so a
real embedding model (e.g. sentence-transformers or ChromaDB, as in the
PIOS v0.2 prototype) can replace the internals later without API changes.
"""
from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with",
    "is", "are", "i", "my", "me", "it", "this", "that", "at", "by", "be",
}


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def rank(query: str, documents: list[dict]) -> list[dict]:
    """documents: [{kind, id, title, text}] -> hits sorted by score desc."""
    q_tokens = _tokens(query)
    if not q_tokens or not documents:
        return []
    doc_tokens = [_tokens(d["title"] + " " + d["text"]) for d in documents]
    n = len(documents)
    df: Counter = Counter()
    for toks in doc_tokens:
        df.update(set(toks))

    def vector(toks: list[str]) -> dict[str, float]:
        counts = Counter(toks)
        return {
            t: (1 + math.log(c)) * (math.log((n + 1) / (df.get(t, 0) + 1)) + 1)
            for t, c in counts.items()
        }

    q_vec = vector(q_tokens)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
    hits = []
    for doc, toks in zip(documents, doc_tokens):
        if not toks:
            continue
        d_vec = vector(toks)
        dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
        if dot <= 0:
            continue
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        score = dot / (q_norm * d_norm)
        snippet = (doc["text"] or doc["title"]).strip().replace("\n", " ")[:160]
        hits.append({
            "kind": doc["kind"], "id": doc["id"], "title": doc["title"],
            "snippet": snippet, "score": round(score, 4),
        })
    return sorted(hits, key=lambda h: h["score"], reverse=True)
