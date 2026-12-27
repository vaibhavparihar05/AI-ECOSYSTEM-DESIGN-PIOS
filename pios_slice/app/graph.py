"""Knowledge graph over notes, tasks, and tags (read-only).

GET /graph derives a small graph from the memory that already
exists — it stores nothing new and creates/moves/executes nothing:

- Nodes: every note, every task, and every distinct tag
  (case-insensitive; the first-seen spelling is the label).
- ``tagged`` edges: item -> tag.
- ``shared_tag`` edges: item <-> item sharing at least one tag,
  weighted by how many tags they share, labelled with those tags.
  A tag attached to almost everything (over 60% of items, in a
  corpus of 5+) carries no linking information — the demo seed's
  ``demo`` tag would otherwise hairball the graph — so ubiquitous
  tags still get tagged edges to their tag node but do not create
  shared-tag edges (the same intuition as IDF down-weighting).
- ``similar`` edges: item <-> item whose pairwise similarity (the
  exact hybrid lexical + local LSA-embedding recipe search uses,
  see app/search.py pairwise_similarities) clears a threshold,
  with the word/char/embedding breakdown attached.
- ``mentions`` edges: item -> item when one's text mentions the
  other's title — either as a plain phrase ("revise Spring Boot
  interview prep") or wikilink-style ("[[Spring Boot interview
  prep]]"). Titles shorter than 4 characters never match (too
  ambiguous), and an item never mentions itself.

Honest limits: this is a derived view, not a stored knowledge base.
Similarity is the same local LSA/lexical signal as search (not
transformer embeddings, no pretrained model), so edges only reflect
vocabulary your own corpus demonstrates; mention detection is
exact-title matching, not entity recognition — paraphrases and
pronouns do not link. Pairwise similarity is O(n^2), so the item
count is capped (most recent first) and truncation is reported.
"""
from __future__ import annotations

import re

from .search import pairwise_similarities

DEFAULT_THRESHOLD = 0.25
DEFAULT_LIMIT = 100
MAX_LIMIT = 500
# Titles below this length are too ambiguous to mention-match
# ("SQL" inside unrelated words/sentences would fabricate links).
MIN_MENTION_TITLE = 4

_WIKILINK = re.compile(r"\[\[([^\[\]]+)\]\]")


def _normalise(text: str) -> str:
    """Lowercase, collapse non-alphanumerics to single spaces."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _mentions(text: str, title: str) -> bool:
    """True if `text` mentions `title` as a wikilink or plain phrase.

    Matching is on normalised text with word boundaries, so
    punctuation/case differences still link but a title buried
    inside a longer word does not.
    """
    wanted = _normalise(title)
    if len(wanted) < MIN_MENTION_TITLE:
        return False
    for linked in _WIKILINK.findall(text):
        if _normalise(linked) == wanted:
            return True
    haystack = " " + _normalise(text) + " "
    return f" {wanted} " in haystack


def build_graph(notes: list[dict], tasks: list[dict],
                threshold: float = DEFAULT_THRESHOLD,
                limit: int = DEFAULT_LIMIT) -> dict:
    """Derive the knowledge graph. Read-only; deterministic ordering.

    When the combined note+task count exceeds `limit`, the most
    recently created `limit` items are kept (by `created_at`, ties
    broken deterministically) and `truncated` reports that some
    items were left out rather than silently dropping them.
    """
    items = (
        [{"kind": "note", "ref_id": n["id"], "label": n["title"],
          "text": n["body"], "tags": list(n["tags"]), "status": None,
          "created_at": n.get("created_at") or ""}
         for n in notes]
        + [{"kind": "task", "ref_id": t["id"], "label": t["title"],
            "text": t["detail"], "tags": list(t["tags"]),
            "status": t["status"],
            "created_at": t.get("created_at") or ""}
           for t in tasks]
    )
    total_items = len(items)
    truncated = total_items > limit
    if truncated:
        by_recency = sorted(
            items,
            key=lambda it: (it["created_at"], it["kind"], it["ref_id"]),
            reverse=True)
        keep = {id(it) for it in by_recency[:limit]}
        items = [it for it in items if id(it) in keep]
    for item in items:
        item["node_id"] = f"{item['kind']}:{item['ref_id']}"

    # Tag nodes: case-insensitive identity, first-seen label.
    tag_labels: dict[str, str] = {}
    for item in items:
        for tag in item["tags"]:
            tag_labels.setdefault(tag.lower(), tag)

    edges: list[dict] = []

    def add_edge(source: str, target: str, edge_type: str,
                 weight: float, label: str, **extra) -> None:
        edge = {"source": source, "target": target, "type": edge_type,
                "weight": weight, "label": label,
                "score": None, "word_score": None, "char_score": None,
                "embedding_score": None}
        edge.update(extra)
        edges.append(edge)

    # tagged + shared_tag
    for item in items:
        for tag in item["tags"]:
            add_edge(item["node_id"], f"tag:{tag.lower()}", "tagged",
                     1, tag_labels[tag.lower()])
    tag_frequency: dict[str, int] = {}
    for item in items:
        for key in {t.lower() for t in item["tags"]}:
            tag_frequency[key] = tag_frequency.get(key, 0) + 1
    ubiquitous = (
        {key for key, freq in tag_frequency.items()
         if freq > 0.6 * len(items)}
        if len(items) >= 5 else set()
    )
    for i, a in enumerate(items):
        a_tags = {t.lower() for t in a["tags"]} - ubiquitous
        if not a_tags:
            continue
        for b in items[i + 1:]:
            shared = sorted(
                a_tags & ({t.lower() for t in b["tags"]} - ubiquitous))
            if shared:
                add_edge(a["node_id"], b["node_id"], "shared_tag",
                         len(shared),
                         ", ".join(tag_labels[t] for t in shared))

    # similar (same scoring recipe as search; threshold is the gate)
    docs = [{"kind": it["kind"], "id": it["ref_id"], "title": it["label"],
             "text": it["text"] + " " + " ".join(it["tags"])}
            for it in items]
    for pair in pairwise_similarities(docs):
        if pair["score"] < threshold:
            continue
        a, b = items[pair["i"]], items[pair["j"]]
        add_edge(a["node_id"], b["node_id"], "similar",
                 pair["score"], f"similarity {pair['score']:.3f}",
                 score=pair["score"], word_score=pair["word_score"],
                 char_score=pair["char_score"],
                 embedding_score=pair["embedding_score"])

    # mentions (directed: source text mentions target's title)
    for source in items:
        text = source["label"] + " " + source["text"]
        for target in items:
            if target is source:
                continue
            if _mentions(text, target["label"]):
                add_edge(source["node_id"], target["node_id"], "mentions",
                         1, f"mentions “{target['label']}”")

    # Deterministic edge order, then node degrees from final edges.
    edges.sort(key=lambda e: (e["type"], e["source"], e["target"]))
    degree: dict[str, int] = {}
    for edge in edges:
        degree[edge["source"]] = degree.get(edge["source"], 0) + 1
        degree[edge["target"]] = degree.get(edge["target"], 0) + 1

    nodes = [
        {"id": it["node_id"], "kind": it["kind"], "ref_id": it["ref_id"],
         "label": it["label"], "tags": it["tags"], "status": it["status"],
         "degree": degree.get(it["node_id"], 0)}
        for it in items
    ] + [
        {"id": f"tag:{key}", "kind": "tag", "ref_id": None,
         "label": tag_labels[key], "tags": [], "status": None,
         "degree": degree.get(f"tag:{key}", 0)}
        for key in sorted(tag_labels)
    ]

    def count(kind: str) -> int:
        return sum(1 for nd in nodes if nd["kind"] == kind)

    def edge_count(edge_type: str) -> int:
        return sum(1 for e in edges if e["type"] == edge_type)

    return {
        "threshold": threshold,
        "limit": limit,
        "truncated": truncated,
        "nodes": nodes,
        "edges": edges,
        "summary": {
            "notes": count("note"),
            "tasks": count("task"),
            "tags": count("tag"),
            "nodes": len(nodes),
            "edges": len(edges),
            "tagged_edges": edge_count("tagged"),
            "shared_tag_edges": edge_count("shared_tag"),
            "similar_edges": edge_count("similar"),
            "mention_edges": edge_count("mentions"),
            "isolated_nodes": sum(1 for nd in nodes if nd["degree"] == 0),
            "total_items": total_items,
        },
        "note": (
            "Derived view of existing memory, read-only: nothing is "
            "stored, created, or executed. Similarity uses the same "
            "hybrid lexical + local LSA-embedding scoring as search "
            "(not transformer embeddings); mentions are exact-title "
            "matches (plain phrase or [[wikilink]]), not entity "
            "recognition."
        ),
    }
