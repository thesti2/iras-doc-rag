"""Reciprocal rank fusion (RRF): merge ranked result lists into one.

Dense and BM25 scores are on different scales (cosine similarity vs. an unbounded BM25
score), so they can't be added directly. RRF uses only each chunk's *rank* in each list:

    score(chunk) = sum over lists of  1 / (k + rank)        (rank starts at 1)

A chunk near the top of both lists beats one at the top of only one list. `k` (60 in the
original paper) dampens the gap between the first few ranks, so one list can't dominate.
"""

from iras_doc_rag.models import SearchHit


def reciprocal_rank_fusion(
    ranked_lists: list[list[SearchHit]], k: int = 60, limit: int | None = None
) -> list[SearchHit]:
    scores: dict[str, float] = {}
    chunks: dict[str, SearchHit] = {}
    for hits in ranked_lists:
        for rank, hit in enumerate(hits, start=1):
            chunk_id = hit.chunk.chunk_id
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
            chunks.setdefault(chunk_id, hit)
    # Ties (same fused score) keep the order in which chunks were first seen.
    order = sorted(scores, key=lambda cid: scores[cid], reverse=True)
    fused = [SearchHit(chunk=chunks[cid].chunk, score=scores[cid]) for cid in order]
    return fused[:limit] if limit is not None else fused
