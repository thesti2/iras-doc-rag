"""Retrieval metrics over labelled sources.

A question has one or more labelled sources; each source is satisfied by any chunk in
its relevant set. `retrieved` is the ranked list of chunk IDs a run returned.

  recall@k  share of the question's sources found in the top k
  MRR       1 / rank of the first retrieved chunk that satisfies any source (0 if none)
  nDCG@k    rewards finding sources early; a position scores 1 if it satisfies a source
            not already satisfied higher up (so duplicates of one source don't count twice)
"""

import math
from collections.abc import Sequence


def _covered(chunk_id: str, relevant: Sequence[set[str]]) -> set[int]:
    return {i for i, ids in enumerate(relevant) if chunk_id in ids}


def recall_at_k(retrieved: Sequence[str], relevant: Sequence[set[str]], k: int) -> float:
    if not relevant:
        return 0.0
    found: set[int] = set()
    for chunk_id in retrieved[:k]:
        found |= _covered(chunk_id, relevant)
    return len(found) / len(relevant)


def reciprocal_rank(retrieved: Sequence[str], relevant: Sequence[set[str]], k: int) -> float:
    for rank, chunk_id in enumerate(retrieved[:k], start=1):
        if _covered(chunk_id, relevant):
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], relevant: Sequence[set[str]], k: int) -> float:
    if not relevant:
        return 0.0
    found: set[int] = set()
    dcg = 0.0
    for rank, chunk_id in enumerate(retrieved[:k], start=1):
        new = _covered(chunk_id, relevant) - found
        if new:
            dcg += 1.0 / math.log2(rank + 1)
            found |= new
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal
