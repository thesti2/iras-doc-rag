"""Retriever: search the store for candidates, then rerank down to the final top_k."""

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import Embedder, Reranker, VectorStore
from iras_doc_rag.models import SearchHit
from iras_doc_rag.registry import build


class Retriever:
    def __init__(
        self,
        index_name: str,
        store: VectorStore,
        embedder: Embedder,
        reranker: Reranker,
        candidates: int = 30,
        top_k: int = 5,
        latest_only: bool = True,
    ):
        self.index_name = index_name
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.candidates = candidates
        self.top_k = top_k
        self.latest_only = latest_only

    @classmethod
    def from_config(cls, cfg: PipelineConfig) -> Retriever:
        return cls(
            index_name=cfg.name,
            store=build("store", cfg.store, dimensions=cfg.embedder.params.get("dimensions", 1536)),
            embedder=build("embedder", cfg.embedder),
            reranker=build("reranker", cfg.reranker),
            candidates=cfg.retriever.candidates,
            top_k=cfg.retriever.top_k,
            latest_only=cfg.retriever.latest_only,
        )

    def retrieve(
        self, query: str, top_k: int | None = None, source_ids: list[str] | None = None
    ) -> list[SearchHit]:
        top_k = top_k or self.top_k
        candidates = self.store.dense_search(
            self.index_name,
            self.embedder.embed_query(query),
            limit=max(self.candidates, top_k),
            latest_only=self.latest_only,
            source_ids=source_ids,
        )
        return self.reranker.rerank(query, candidates, top_k)
