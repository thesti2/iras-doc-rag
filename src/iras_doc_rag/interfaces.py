"""The contracts every swappable component must follow.

A new parser, chunker, store, etc. only needs to implement the matching Protocol below
and be listed in `registry.py`; nothing else in the pipeline has to change.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from iras_doc_rag.models import (
    Answer,
    Chunk,
    ParsedDocument,
    SearchFilter,
    SearchHit,
    SourceDoc,
)


class Parser(Protocol):
    """Turns one PDF into page-level text (and optionally a richer native document)."""

    name: str

    def parse(self, source: SourceDoc, pdf_path: Path) -> ParsedDocument: ...


class Chunker(Protocol):
    """Splits a parsed document into chunks with metadata and stable IDs."""

    def chunk(self, doc: ParsedDocument) -> list[Chunk]: ...


class Contextualizer(Protocol):
    """Optionally adds LLM-written context to each chunk (contextual retrieval)."""

    def contextualize(self, doc: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]: ...


class Embedder(Protocol):
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class VectorStore(Protocol):
    """Stores chunks + vectors, grouped by an index name (one per pipeline config)."""

    def setup(self) -> None: ...

    def replace_index(
        self, index_name: str, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]
    ) -> None: ...

    def dense_search(
        self, index_name: str, query_vector: Sequence[float], limit: int, filters: SearchFilter
    ) -> list[SearchHit]:
        """Nearest chunks to the query vector (semantic search)."""
        ...

    def bm25_search(
        self, index_name: str, query: str, limit: int, filters: SearchFilter
    ) -> list[SearchHit]:
        """Best keyword matches for the query text (BM25)."""
        ...

    def get_chunk(self, index_name: str, source_id: str, chunk_index: int) -> Chunk | None:
        """One chunk by its position in a guide, or None if there is no such chunk."""
        ...

    def all_chunks(self, index_name: str) -> list[Chunk]: ...


class Reranker(Protocol):
    """Reorders candidate hits and keeps the best `top_k`."""

    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]: ...


class RAGPipeline(Protocol):
    """Answers a question from the indexed guides (BaselineRAG or the LangGraph agent)."""

    def answer(
        self,
        question: str,
        history: list[dict] | None = None,
        filters: SearchFilter | None = None,
    ) -> Answer:
        """`history`: earlier turns. `filters`: replaces the config's metadata filter."""
        ...
