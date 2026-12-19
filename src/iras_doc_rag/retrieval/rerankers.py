"""Rerankers reorder the search candidates and keep the best `top_k`.

  NoReranker   keep the search order (Phases 1-2)
  TEIReranker  a cross-encoder served by Hugging Face Text Embeddings Inference, e.g.
               BAAI/bge-reranker-v2-m3 in the `reranker` container (docker-compose.yml)

Why rerank: search scores each chunk without comparing it to the question word by word
(dense search compares two separate vectors; BM25 counts shared words). A cross-encoder
reads the question and the chunk *together* and scores how well the chunk answers the
question. It is too slow to run on every chunk, so it only reorders the top candidates.
"""

import httpx

from iras_doc_rag.models import SearchHit
from iras_doc_rag.settings import get_settings


class NoReranker:
    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
        return hits[:top_k]


class TEIReranker:
    """Reranks with a model served by Text Embeddings Inference (POST /rerank).

    Each chunk is sent as its search text (section path + context + original text), the
    same text the searches used. Chunks longer than the model's limit (8,192 tokens for
    bge-reranker-v2-m3) are cut at the end by the server.
    """

    def __init__(self, url: str | None = None, timeout_seconds: float = 300):
        self.url = (url or get_settings().reranker_url).rstrip("/") + "/rerank"
        self.client = httpx.Client(timeout=timeout_seconds)

    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
        if not hits:
            return []
        response = self.client.post(
            self.url,
            json={"query": query, "texts": [h.chunk.embed_text for h in hits], "truncate": True},
        )
        response.raise_for_status()
        # Response: [{"index": i, "score": s}, ...], best first. Scores are 0..1.
        ranked = sorted(response.json(), key=lambda r: r["score"], reverse=True)
        return [SearchHit(chunk=hits[r["index"]].chunk, score=r["score"]) for r in ranked[:top_k]]
