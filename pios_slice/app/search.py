"""Hybrid lexical + local LSA-embedding search over notes and tasks.

Three signals are combined, all pure Python / standard library:

- word TF-IDF (65% of the lexical score): exact-token relevance.
- character 3-5-gram TF-IDF (35% of the lexical score): n-grams over the
  joined token stream, so partial/morphological variants still rank —
  "springboot" matches "Spring Boot", "applying" matches "apply".
- local LSA embeddings (30% of the final score when the corpus is large
  enough): the word TF-IDF matrix is factorised with a truncated SVD
  (power iteration with deflation on the document Gram matrix), giving
  each document a low-dimensional latent vector. Terms that co-occur in
  the user's own notes end up close, so a query can rank a document that
  shares no exact token with it (e.g. "automobile" finding a note that
  only says "car", once both words appear together elsewhere).

Honest labelling: these are *local LSA embeddings* (latent semantic
analysis, 1990s information retrieval), **not transformer embeddings**.
There is no pretrained model, no download, no external API key and no
network call; the latent space is learned from the user's own corpus at
query time, so it only knows synonyms the corpus itself demonstrates.
A transformer model (e.g. sentence-transformers, as in the PIOS v0.2
prototype) remains roadmap behind the same small `rank()` interface.

On a tiny corpus (fewer than 4 documents) LSA has nothing to learn, so
ranking falls back to the hybrid lexical score alone.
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
# Final score = LEXICAL_WEIGHT * hybrid lexical + EMBEDDING_WEIGHT * LSA,
# when LSA is active; otherwise the lexical score alone.
LEXICAL_WEIGHT = 0.70
EMBEDDING_WEIGHT = 0.30
# A hit supported only by character overlap must clear this bar, so a
# shared suffix ("-ing") alone does not surface unrelated documents.
CHAR_ONLY_MIN = 0.08
# Same idea for embedding-only hits (no shared token at all): latent
# similarity must be clearly positive before it surfaces a document.
EMBEDDING_ONLY_MIN = 0.20
# Below this many documents LSA cannot learn co-occurrence structure.
LSA_MIN_DOCS = 4
LSA_MAX_DIMS = 16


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


def _tfidf_vectors(doc_features: list[list[str]]):
    """Return (doc TF-IDF vectors, vectoriser) using corpus IDF weights."""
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

    return [vector(feats) for feats in doc_features], vector


def _cosines(query_features: list[str],
             doc_features: list[list[str]]) -> list[float]:
    """TF-IDF cosine of the query against each document's feature list."""
    doc_vecs, vector = _tfidf_vectors(doc_features)
    q_vec = vector(query_features)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
    scores = []
    for d_vec in doc_vecs:
        if not d_vec:
            scores.append(0.0)
            continue
        dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
        if dot <= 0:
            scores.append(0.0)
            continue
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        scores.append(dot / (q_norm * d_norm))
    return scores


def _normalised(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm == 0:
        return {}
    return {t: v / norm for t, v in vec.items()}


def _top_eigenpairs(gram: list[list[float]], dims: int):
    """Top eigenpairs of a symmetric PSD matrix, power iteration + deflation.

    Deterministic initial vectors keep results reproducible run to run.
    Returns [(eigenvalue, unit eigenvector), ...], largest first.
    """
    n = len(gram)
    work = [row[:] for row in gram]
    pairs: list[tuple[float, list[float]]] = []
    for _ in range(dims):
        # Deterministic, non-symmetric start; orthogonalise against the
        # eigenvectors already found so deflation stays clean.
        vec = [1.0 / (i + 2) for i in range(n)]
        for _, prev in pairs:
            dot = sum(a * b for a, b in zip(vec, prev))
            vec = [a - dot * b for a, b in zip(vec, prev)]
        norm = math.sqrt(sum(v * v for v in vec))
        if norm < 1e-12:
            break
        vec = [v / norm for v in vec]
        eigenvalue = 0.0
        for _ in range(200):
            nxt = [sum(work[i][j] * vec[j] for j in range(n)) for i in range(n)]
            norm = math.sqrt(sum(v * v for v in nxt))
            if norm < 1e-12:
                break
            nxt = [v / norm for v in nxt]
            if sum(a * b for a, b in zip(nxt, vec)) < 0:
                nxt = [-v for v in nxt]
            shift = max(abs(a - b) for a, b in zip(nxt, vec))
            vec = nxt
            if shift < 1e-10:
                break
        eigenvalue = sum(
            vec[i] * sum(work[i][j] * vec[j] for j in range(n))
            for i in range(n))
        if eigenvalue < 1e-10:
            break
        pairs.append((eigenvalue, vec))
        for i in range(n):
            for j in range(n):
                work[i][j] -= eigenvalue * vec[i] * vec[j]
    return pairs


def _lsa_factor(doc_tokens: list[list[str]]):
    """Truncated-SVD factorisation of the corpus, or None if LSA is
    not applicable (tiny corpus/vocabulary, degenerate factorisation).

    Returns (eigenpairs, normalised TF-IDF columns, vectoriser, vocab).
    """
    n = len(doc_tokens)
    if n < LSA_MIN_DOCS:
        return None
    doc_vecs, vector = _tfidf_vectors(doc_tokens)
    vocab = set()
    for vec in doc_vecs:
        vocab.update(vec)
    if len(vocab) < LSA_MIN_DOCS:
        return None
    # L2-normalised TF-IDF columns: the Gram matrix is then the document
    # cosine matrix, and its eigendecomposition is the truncated SVD of
    # the term-document matrix (A = U S Vt, Gram = V S^2 Vt).
    cols = [_normalised(vec) for vec in doc_vecs]
    gram = [[sum(cols[i].get(t, 0.0) * cols[j].get(t, 0.0)
                  for t in cols[i].keys() & cols[j].keys())
             for j in range(n)] for i in range(n)]
    # Aggressive truncation is the point: keeping only ~n/3 latent
    # dimensions forces co-occurring terms to share dimensions, which is
    # what lets synonyms match. Keeping every dimension would just
    # reproduce exact TF-IDF cosine.
    dims = max(2, min(LSA_MAX_DIMS, n - 1, len(vocab) - 1, n // 3))
    pairs = _top_eigenpairs(gram, dims)
    if not pairs:
        return None
    return pairs, cols, vector, vocab


def _lsa_cosines(query_tokens: list[str],
                 doc_tokens: list[list[str]]) -> list[float] | None:
    """Local LSA-embedding cosine of the query against each document.

    Returns None when LSA is not applicable (tiny corpus, no in-vocabulary
    query term, degenerate factorisation) so the caller falls back to
    lexical ranking alone. Scores are clamped to [0, 1].
    """
    n = len(doc_tokens)
    factor = _lsa_factor(doc_tokens)
    if factor is None:
        return None
    pairs, cols, vector, vocab = factor
    q_vec = _normalised({t: w for t, w in vector(query_tokens).items()
                          if t in vocab})
    if not q_vec:
        return None
    # Fold the query into latent space: q_hat = S^-1 U^T q, where each
    # left singular vector is u = A v / sigma. Document embeddings are
    # the V coordinates, matching that fold-in scaling.
    q_hat: list[float] = []
    for eigenvalue, vec in pairs:
        sigma = math.sqrt(eigenvalue)
        u_dot_q = sum(
            q_vec.get(t, 0.0) * sum(cols[d].get(t, 0.0) * vec[d]
                                     for d in range(n))
            for t in q_vec) / sigma
        q_hat.append(u_dot_q / sigma)
    q_norm = math.sqrt(sum(v * v for v in q_hat))
    if q_norm < 1e-12:
        return None
    scores = []
    for d in range(n):
        doc_emb = [vec[d] for _, vec in pairs]
        d_norm = math.sqrt(sum(v * v for v in doc_emb))
        if d_norm < 1e-12:
            scores.append(0.0)
            continue
        cosine = sum(a * b for a, b in zip(q_hat, doc_emb)) / (q_norm * d_norm)
        scores.append(min(1.0, max(0.0, cosine)))
    return scores


def rank(query: str, documents: list[dict]) -> list[dict]:
    """documents: [{kind, id, title, text}] -> hits sorted by score desc.

    Each hit carries the combined `score` plus additive `word_score` /
    `char_score` / `embedding_score` breakdown fields. When local LSA
    embeddings are active (corpus of 4+ documents) the score is
    0.70 * (0.65 * word + 0.35 * char) + 0.30 * embedding; on a smaller
    corpus it is the hybrid lexical score alone and `embedding_score`
    is 0.
    """
    q_tokens = _tokens(query)
    if not q_tokens or not documents:
        return []
    doc_tokens = [_tokens(d["title"] + " " + d["text"]) for d in documents]
    word_scores = _cosines(q_tokens, doc_tokens)
    char_scores = _cosines(_char_ngrams(q_tokens),
                            [_char_ngrams(toks) for toks in doc_tokens])
    embedding_scores = _lsa_cosines(q_tokens, doc_tokens)

    hits = []
    for i, doc in enumerate(documents):
        word_score, char_score = word_scores[i], char_scores[i]
        embedding_score = embedding_scores[i] if embedding_scores else 0.0
        lexical = WORD_WEIGHT * word_score + CHAR_WEIGHT * char_score
        if embedding_scores is None:
            if word_score <= 0 and char_score < CHAR_ONLY_MIN:
                continue
            score = lexical
        else:
            if (word_score <= 0 and char_score < CHAR_ONLY_MIN
                    and embedding_score < EMBEDDING_ONLY_MIN):
                continue
            score = LEXICAL_WEIGHT * lexical + EMBEDDING_WEIGHT * embedding_score
        if score <= 0:
            continue
        snippet = (doc["text"] or doc["title"]).strip().replace("\n", " ")[:160]
        hits.append({
            "kind": doc["kind"], "id": doc["id"], "title": doc["title"],
            "snippet": snippet, "score": round(score, 4),
            "word_score": round(word_score, 4),
            "char_score": round(char_score, 4),
            "embedding_score": round(embedding_score, 4),
        })
    return sorted(hits, key=lambda h: h["score"], reverse=True)


def pairwise_similarities(documents: list[dict]) -> list[dict]:
    """Pairwise similarity between documents (knowledge-graph edges).

    documents: [{kind, id, title, text}] as in rank(). Returns one
    entry per pair (i < j, indexes into `documents`) whose combined
    score is positive, with the same score recipe as search:
    0.70 * (0.65 * word + 0.35 * char) + 0.30 * LSA embedding when
    the corpus is large enough for LSA, otherwise the hybrid lexical
    score alone with embedding_score 0. Word/char components are
    TF-IDF cosines between the two documents (corpus IDF); the
    embedding component is the cosine between their local LSA
    document vectors, clamped to [0, 1] exactly as in rank().

    This is O(n^2) in the number of documents — fine at personal
    memory scale, and callers cap n (see app/graph.py).
    """
    n = len(documents)
    if n < 2:
        return []
    doc_tokens = [_tokens(d["title"] + " " + d["text"]) for d in documents]
    word_vecs, _ = _tfidf_vectors(doc_tokens)
    char_vecs, _ = _tfidf_vectors([_char_ngrams(t) for t in doc_tokens])
    word_cols = [_normalised(v) for v in word_vecs]
    char_cols = [_normalised(v) for v in char_vecs]

    factor = _lsa_factor(doc_tokens)
    embeddings: list[list[float]] | None = None
    if factor is not None:
        pairs = factor[0]
        embeddings = [[vec[d] for _, vec in pairs] for d in range(n)]

    def cosine(a: dict, b: dict) -> float:
        if not a or not b:
            return 0.0
        return sum(a[t] * b.get(t, 0.0) for t in a.keys() & b.keys())

    results = []
    for i in range(n):
        for j in range(i + 1, n):
            word_score = cosine(word_cols[i], word_cols[j])
            char_score = cosine(char_cols[i], char_cols[j])
            lexical = WORD_WEIGHT * word_score + CHAR_WEIGHT * char_score
            if embeddings is None:
                embedding_score = 0.0
                score = lexical
            else:
                a, b = embeddings[i], embeddings[j]
                a_norm = math.sqrt(sum(v * v for v in a))
                b_norm = math.sqrt(sum(v * v for v in b))
                if a_norm < 1e-12 or b_norm < 1e-12:
                    embedding_score = 0.0
                else:
                    raw = (sum(x * y for x, y in zip(a, b))
                           / (a_norm * b_norm))
                    embedding_score = min(1.0, max(0.0, raw))
                score = (LEXICAL_WEIGHT * lexical
                         + EMBEDDING_WEIGHT * embedding_score)
            if score <= 0:
                continue
            results.append({
                "i": i, "j": j,
                "score": round(score, 4),
                "word_score": round(word_score, 4),
                "char_score": round(char_score, 4),
                "embedding_score": round(embedding_score, 4),
            })
    return results
