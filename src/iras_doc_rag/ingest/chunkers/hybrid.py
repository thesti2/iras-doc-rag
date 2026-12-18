"""Hierarchy-aware chunks with Docling's HybridChunker, keeping every table whole.

HybridChunker walks the DoclingDocument tree, so a chunk never mixes two sections:
  1. one piece per document item (paragraph, list, table), labelled with the headings
     above it (-> `section_path`, e.g. ["5 GST InvoiceNow Requirement",
     "Businesses Excluded ..."]); heading levels come from the guides' numbering
     (see heading_levels.py), because Docling marks every PDF heading as level 1
  2. pieces larger than `max_tokens` are split; small neighbours under the same
     headings are merged up to `max_tokens`

Tables are written into chunk text as Markdown tables (one line per row, cells in their
original order), not Docling's default "column = value" sentences, so chunk text stays
the guide's own wording and can be quoted exactly.

HybridChunker would also split a large table into several row groups. CLAUDE.md asks
for tables to be kept whole, so those row groups are joined back into one chunk (up to
the embedding model's input limit). Tokens are counted with the embedding model's own
tokenizer, so `max_tokens` means the same thing as for text-embedding-3-small.

Requires the parser to be "docling" (it reads ParsedDocument.native, a DoclingDocument).
"""

import tiktoken
from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.openai import OpenAITokenizer
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer
from docling_core.types.doc import TableItem

from iras_doc_rag.ingest.chunkers.heading_levels import with_heading_levels
from iras_doc_rag.models import Chunk, ParsedDocument, chunk_for

# text-embedding-3-small accepts up to 8,191 tokens; keep a margin for the section path
# and LLM context that are embedded together with the chunk text.
EMBEDDING_INPUT_LIMIT = 7500


class MarkdownTableSerializerProvider(ChunkingSerializerProvider):
    """Docling's chunking serializer, with tables as Markdown instead of triplets."""

    def get_serializer(self, doc):
        return ChunkingDocSerializer(doc=doc, table_serializer=MarkdownTableSerializer())


class HybridDoclingChunker:
    name = "hybrid"

    def __init__(self, max_tokens: int = 512, keep_tables_whole: bool = True):
        self.max_tokens = max_tokens
        self.keep_tables_whole = keep_tables_whole
        self.encoding = tiktoken.get_encoding("cl100k_base")  # text-embedding-3-* tokenizer
        self.chunker = HybridChunker(
            tokenizer=OpenAITokenizer(tokenizer=self.encoding, max_tokens=max_tokens),
            merge_peers=True,
            serializer_provider=MarkdownTableSerializerProvider(),
            # Row groups of a split table are joined again below; repeating the header
            # in every group would duplicate it inside the joined chunk.
            repeat_table_header=not keep_tables_whole,
        )

    def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        if doc.native is None:
            raise ValueError("The hybrid chunker needs `parser: {name: docling}` in the config.")
        pieces = [
            {
                "text": c.text,
                "headings": c.meta.headings or [],
                "items": c.meta.doc_items,
                "tables": {i.self_ref for i in c.meta.doc_items if isinstance(i, TableItem)},
            }
            for c in self.chunker.chunk(dl_doc=with_heading_levels(doc.native))
            if c.text.strip()
        ]
        if self.keep_tables_whole:
            pieces = self._join_split_tables(pieces)

        chunks = []
        for piece in pieces:
            pages = sorted({p.page_no for item in piece["items"] for p in item.prov})
            chunks.append(
                chunk_for(
                    doc.source,
                    text=piece["text"],
                    page_start=pages[0],
                    page_end=pages[-1],
                    chunk_index=len(chunks),
                    section_path=list(piece["headings"]),
                )
            )
        return chunks

    def _join_split_tables(self, pieces: list[dict]) -> list[dict]:
        """Merge consecutive pieces that hold parts of the same table into one piece."""
        joined: list[dict] = []
        for piece in pieces:
            previous = joined[-1] if joined else None
            same_table = previous is not None and previous["tables"] & piece["tables"]
            if same_table:
                text = previous["text"] + "\n" + piece["text"]
                if len(self.encoding.encode(text)) <= EMBEDDING_INPUT_LIMIT:
                    previous["text"] = text
                    previous["items"] = previous["items"] + [
                        i for i in piece["items"] if i not in previous["items"]
                    ]
                    previous["tables"] = previous["tables"] | piece["tables"]
                    continue
                # Too big to embed as one chunk: leave this part as its own chunk.
            joined.append(dict(piece))
        return joined
