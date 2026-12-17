"""Rerankers reorder the search candidates and keep the best `top_k`.

Phase 1 uses `NoReranker` (keep the search order). Phase 3 adds BGE-reranker-v2-m3.
"""

from iras_doc_rag.models import SearchHit


class NoReranker:
    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
        return hits[:top_k]
