"""Baseline chunker: fixed-size recursive character splitting, one page at a time.

Splitting page by page means every chunk belongs to exactly one page, so citations
and the golden-set page labels stay exact. It knows nothing about headings or tables,
which is the point of a naive baseline.
"""

import re

from langchain_text_splitters import RecursiveCharacterTextSplitter

from iras_doc_rag.models import Chunk, ParsedDocument, chunk_for


def _clean(text: str) -> str:
    """Drop PyPDF's whitespace-only lines and trailing spaces; keep real line breaks."""
    lines = (line.rstrip() for line in text.splitlines())
    text = "\n".join(line for line in lines if line.strip())
    return re.sub(r"[ \t]{2,}", " ", text).strip()


class RecursiveChunker:
    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 150):
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ". ", " ", ""],
        )

    def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        chunks: list[Chunk] = []
        for page in doc.pages:
            text = _clean(page.text)
            if not text:
                continue
            for piece in self.splitter.split_text(text):
                chunks.append(
                    chunk_for(
                        doc.source,
                        piece,
                        page_start=page.page_number,
                        page_end=page.page_number,
                        chunk_index=len(chunks),
                    )
                )
        return chunks
