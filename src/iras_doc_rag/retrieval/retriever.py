"""Retriever: search the store for candidates, then rerank down to the final top_k.

    question
      ├─ dense   embed the question, nearest chunks by cosine similarity ┐
      ├─ bm25    keyword match on the question text                     ├─ mode
      └─ hybrid  both (fetch_k each), merged with RRF                    ┘
                 -> `candidates` hits (30)
    reranker     reorders the candidates, keeps `top_k` (5)
                 with fuse_reranker, its order is combined with the search order (RRF)

Every search applies the same metadata filter (latest editions only, guides, tax types,
dates), from the config's `retriever` block unless a caller passes its own.
"""

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import Embedder, Reranker, VectorStore
from iras_doc_rag.models import Chunk, SearchFilter, SearchHit
from iras_doc_rag.registry import build
from iras_doc_rag.retrieval.fusion import reciprocal_rank_fusion


class Retriever:
    def __init__(
        self,
        index_name: str,
        store: VectorStore,
        embedder: Embedder,
        reranker: Reranker,
        mode: str = "dense",
        candidates: int = 30,
        top_k: int = 5,
        fetch_k: int = 50,
        rrf_k: int = 60,
        fuse_reranker: bool = False,
        filters: SearchFilter | None = None,
    ):
        self.index_name = index_name
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.mode = mode
        self.candidates = candidates
        self.top_k = top_k
        self.fetch_k = fetch_k
        self.rrf_k = rrf_k
        self.fuse_reranker = fuse_reranker
        self.filters = filters or SearchFilter()  # default: latest editions only

    @classmethod
    def from_config(cls, cfg: PipelineConfig) -> Retriever:
        r = cfg.retriever
        return cls(
            index_name=cfg.index,
            store=build("store", cfg.store, dimensions=cfg.embedder.params.get("dimensions", 1536)),
            embedder=build("embedder", cfg.embedder),
            reranker=build("reranker", cfg.reranker),
            mode=r.mode,
            candidates=r.candidates,
            top_k=r.top_k,
            fetch_k=r.fetch_k,
            rrf_k=r.rrf_k,
            fuse_reranker=r.fuse_reranker,
            filters=r.filters(),
        )

    def retrieve(
        self, query: str, top_k: int | None = None, filters: SearchFilter | None = None
    ) -> list[SearchHit]:
        top_k = top_k or self.top_k
        candidates = self.search(query, max(self.candidates, top_k), filters)
        if not self.fuse_reranker:
            return self.reranker.rerank(query, candidates, top_k)
        # When many candidates look alike, the reranker scores them all close to 1 and its
        # order is nearly random. Counting the search order as a second vote evens that out.
        reranked = self.reranker.rerank(query, candidates, len(candidates))
        return reciprocal_rank_fusion([candidates, reranked], k=self.rrf_k, limit=top_k)

    def search(
        self, query: str, limit: int, filters: SearchFilter | None = None
    ) -> list[SearchHit]:
        """Candidates before reranking, best first."""
        filters = filters or self.filters
        if self.mode == "dense":
            return self._dense(query, limit, filters)
        if self.mode == "bm25":
            return self.store.bm25_search(self.index_name, query, limit, filters)
        if self.mode == "hybrid":
            per_search = max(self.fetch_k, limit)
            dense = self._dense(query, per_search, filters)
            keyword = self.store.bm25_search(self.index_name, query, per_search, filters)
            return reciprocal_rank_fusion([dense, keyword], k=self.rrf_k, limit=limit)
        raise ValueError(f"Unknown retriever mode '{self.mode}' (dense, bm25 or hybrid)")

    def lead_in(self, chunk: Chunk) -> Chunk | None:
        """The chunk just before this one, if it belongs to the same section.

        Chunkers split long sections, so a list or definition can end up without the rule
        it belongs to. The rule is usually the chunk before it, and often ranks low in the
        search because it doesn't contain the question's words.
        """
        previous = self.store.get_chunk(self.index_name, chunk.source_id, chunk.chunk_index - 1)
        if previous is None or not chunk.section_path:
            return None
        return previous if previous.section_path[:1] == chunk.section_path[:1] else None

    def _dense(self, query: str, limit: int, filters: SearchFilter) -> list[SearchHit]:
        vector = self.embedder.embed_query(query)
        return self.store.dense_search(self.index_name, vector, limit, filters)
