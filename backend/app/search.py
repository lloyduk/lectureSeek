"""Hybrid search: semantic search and keyword search, merged into one ranking.

Semantic search finds the same meaning in other words. Keyword search finds the exact words,
such as names, that semantic search can blur.
"""

from uuid import UUID

from app import db, embeddings

CANDIDATES = 20  # taken from each search
RRF_K = 60  # the standard value. Not tuned: our question set is far too small for that.


def semantic(query: str, lecture_id: UUID | None = None, limit: int = CANDIDATES) -> list[dict]:
    return db.search_by_meaning(embeddings.embed_query(query), lecture_id, limit)


def keyword(query: str, lecture_id: UUID | None = None, limit: int = CANDIDATES) -> list[dict]:
    return db.search_by_words(query, lecture_id, limit)


def hybrid(query: str, lecture_id: UUID | None = None, limit: int = CANDIDATES) -> list[dict]:
    return fuse([semantic(query, lecture_id), keyword(query, lecture_id)])[:limit]


def fuse(rankings: list[list[dict]]) -> list[dict]:
    """Reciprocal rank fusion: each list gives a chunk 1 / (60 + its rank), added up.

    Only ranks are used, because the scores of the two searches are not comparable. On a tie,
    the chunk found first stays first, so the earlier list wins.
    """
    chunks, scores = {}, {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, 1):
            key = (chunk["lecture_id"], chunk["position"])
            chunks.setdefault(key, chunk)
            scores[key] = scores.get(key, 0) + 1 / (RRF_K + rank)
    best_first = sorted(scores, key=scores.get, reverse=True)
    return [{**chunks[key], "score": scores[key]} for key in best_first]
