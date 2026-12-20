"""Data objects passed between pipeline stages: source -> parsed document -> chunk -> hit."""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from iras_doc_rag.settings import DATA_DIR


@dataclass(frozen=True)
class SourceDoc:
    """One guide, as described in data/sources.yaml."""

    id: str
    title: str
    url: str
    edition: str | None
    published_date: str | None
    tax_type: str
    is_latest: bool
    notes: str = ""

    @property
    def raw_path(self) -> Path:
        return DATA_DIR / "raw" / f"{self.id}.pdf"


@dataclass
class ParsedPage:
    page_number: int  # 1-based, as printed by a PDF viewer
    text: str


@dataclass
class ParsedDocument:
    source: SourceDoc
    parser: str
    pages: list[ParsedPage]
    # Parser-specific object (e.g. a DoclingDocument) for chunkers that need structure.
    native: Any = None


@dataclass
class Chunk:
    """A piece of a guide that gets embedded and searched.

    `text` is always the original guide text, so answers can quote it exactly.
    `context` is optional LLM-written background (contextual retrieval, Phase 2); it is
    added to what gets embedded but never replaces the original text.
    """

    chunk_id: str
    source_id: str
    title: str
    edition: str | None
    published_date: str | None
    tax_type: str
    is_latest: bool
    page_start: int
    page_end: int
    chunk_index: int
    text: str
    section_path: list[str] = field(default_factory=list)
    context: str | None = None

    @property
    def embed_text(self) -> str:
        """What gets embedded and searched: section path and context (when present),
        then the original text. With neither (e.g. the PyPDF baseline) it is just the text.
        """
        parts = []
        if self.section_path:
            parts.append(" > ".join(self.section_path))
        if self.context:
            parts.append(self.context)
        parts.append(self.text)
        return "\n\n".join(parts)

    @property
    def pages(self) -> range:
        return range(self.page_start, self.page_end + 1)


def make_chunk_id(source_id: str, page_start: int, text: str) -> str:
    """Stable ID from the chunk's own source text (never its LLM context).

    The same parser + chunker always produce the same IDs, so runs that only change
    contextualization, search mode or reranking can be compared chunk by chunk.
    """
    digest = hashlib.sha256(f"{source_id}|{page_start}|{text}".encode()).hexdigest()
    return digest[:16]


def chunk_for(
    source: SourceDoc,
    text: str,
    page_start: int,
    page_end: int,
    chunk_index: int,
    section_path: list[str] | None = None,
) -> Chunk:
    """Build a Chunk with all source metadata filled in."""
    return Chunk(
        chunk_id=make_chunk_id(source.id, page_start, text),
        source_id=source.id,
        title=source.title,
        edition=source.edition,
        published_date=source.published_date,
        tax_type=source.tax_type,
        is_latest=source.is_latest,
        page_start=page_start,
        page_end=page_end,
        chunk_index=chunk_index,
        text=text,
        section_path=section_path or [],
    )


@dataclass(frozen=True)
class SearchFilter:
    """Metadata filter applied to every search (dense and BM25 alike).

    Unset fields don't filter. Dates are ISO strings ("2026-01-01"), inclusive.
    """

    latest_only: bool = True  # only chunks from guides marked is_latest
    source_ids: tuple[str, ...] = ()  # only these guides
    tax_types: tuple[str, ...] = ()  # e.g. ("gst",)
    published_from: str | None = None
    published_to: str | None = None


@dataclass
class SearchHit:
    chunk: Chunk
    score: float  # higher is better (cosine similarity, or reranker score later)


@dataclass
class Citation:
    source_id: str
    title: str
    page_start: int
    page_end: int
    section: str = ""
    marker: int = 0  # the [n] used for this source in the answer text
    # Editions of one guide share a title, so the edition tells them apart in citations.
    edition: str | None = None
    is_latest: bool = True

    def label(self) -> str:
        pages = (
            f"p. {self.page_start}"
            if self.page_start == self.page_end
            else f"pp. {self.page_start}-{self.page_end}"
        )
        section = f", {self.section}" if self.section else ""
        edition = (
            f" ({self.edition}{'' if self.is_latest else ', superseded'})" if self.edition else ""
        )
        return f"{self.title}{edition}{section}, {pages}"


@dataclass
class Answer:
    question: str
    text: str
    citations: list[Citation]
    hits: list[SearchHit]
    found: bool  # False when the guides don't contain the answer
    # Set by the agent (Phase 4); the single-step pipeline leaves the defaults.
    route: str = "retrieve"  # retrieve | direct | clarify
    grounded: bool | None = None  # grounding check result; None = not checked
    disclaimer: str = ""  # kept apart from `text` so evals judge only the answer itself
    steps: list[str] = field(default_factory=list)  # what the agent did, one line per step
    usage: dict[str, int] = field(default_factory=dict)  # billed AWS units (aws/pipeline.py)
