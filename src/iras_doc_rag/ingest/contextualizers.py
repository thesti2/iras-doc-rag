"""Contextual retrieval: add LLM-written context to each chunk before embedding.

Phase 1 uses `NoContextualizer` (chunks are embedded as-is). Phase 2 adds the LLM version.
"""

from iras_doc_rag.models import Chunk, ParsedDocument


class NoContextualizer:
    def contextualize(self, doc: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]:
        return chunks
