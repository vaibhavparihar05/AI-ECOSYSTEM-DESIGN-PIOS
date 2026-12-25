"""Hybrid lexical search over notes and tasks, pure Python.

Two TF-IDF/cosine signals are combined:

- word TF-IDF (weight 0.65): exact-token relevance, as before.
- character 3-5-gram TF-IDF (weight 0.35): n-grams over the joined token
  stream, so partial/morphological variants still rank — "springboot"
  matches "Spring Boot", "applying" matches "apply".

This is honestly *hybrid lexical* search, not semantic embeddings: no
external API keys, no network calls, works offline on personal data. The
`rank()` interface is deliberately small so a real embedding model (e.g.
sentence-transformers or ChromaDB, as in the PIOS v0.2 prototype) can
replace the internals later without API changes. True embeddings remain
roadmap.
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

WORD_WEIGHT = 0.65
CHAR_WEIGHT = 0.35
# A hit supported only by character overlap must clear this bar, so a
# shared suffix ("-ing") alone does not surface unrelated documents.
CHAR_ONLY_MIN = 0.08


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def _char_ngrams(tokens: list[str]) -> list[str]:
    """Character 3-5-grams over the joined tokens.

    Joining first means cross-word forms match too: the query token
    "springboot" shares most n-grams with the document tokens
    "spring" + "boot".
    """
    joined = "".join(tokens)
    if len(joined) < 3:
        return [joined] if joined else []
    grams: list[str] = []
    for size in (3, 4, 5):
        grams.extend(joined[i:i + size] for i in range(len(joined) - size + 1))
    return grams


def _cosines(query_features: list[str],
             doc_features: list[list[str]]) -> list[float]:
    """TF-IDF cosine of the query against each document's feature list."""
    n = len(doc_features)
    df: Counter = Counter()
    for feats in doc_features:
        df.update(set(feats))

    def vector(feats: list[str]) -> dict[str, float]:
        counts = Counter(feats)
        return {
            t: (1 + math.log(c)) * (math.log((n + 1) / (df.get(t, 0) + 1)) + 1)
            for t, c in counts.items()
        }

    q_vec = vector(query_features)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
    scores = []
    for feats in doc_features:
        if not feats:
            scores.append(0.0)
            continue
        d_vec = vector(feats)
        dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
        if dot <= 0:
            scores.append(0.0)
            continue
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        scores.append(dot / (q_norm * d_norm))
    return scores


def rank(query: str, documents: list[dict]) -> list[dict]:
    """documents: [{kind, id, title, text}] -> hits sorted by score desc.

    Each hit carries the combined `score` plus additive `word_score` /
    `char_score` breakdown fields.
    """
    q_tokens = _tokens(query)
    if not q_tokens or not documents:
        return []
    doc_tokens = [_tokens(d["title"] + " " + d["text"]) for d in documents]
    word_scores = _cosines(q_tokens, doc_tokens)
    char_scores = _cosines(_char_ngrams(q_tokens),
                            [_char_ngrams(toks) for toks in doc_tokens])

    hits = []
    for doc, word_score, char_score in zip(documents, word_scores, char_scores):
        if word_score <= 0 and char_score < CHAR_ONLY_MIN:
            continue
        score = WORD_WEIGHT * word_score + CHAR_WEIGHT * char_score
        if score <= 0:
            continue
        snippet = (doc["text"] or doc["title"]).strip().replace("\n", " ")[:160]
        hits.append({
            "kind": doc["kind"], "id": doc["id"], "title": doc["title"],
            "snippet": snippet, "score": round(score, 4),
            "word_score": round(word_score, 4),
            "char_score": round(char_score, 4),
        })
    return sorted(hits, key=lambda h: h["score"], reverse=True)
