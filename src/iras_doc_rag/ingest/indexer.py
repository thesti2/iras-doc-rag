"""Ingestion pipeline: parse -> chunk -> contextualize -> embed -> store.

Intermediate results are written to disk so each stage can be inspected:
  data/parsed/<parser>/<source id>.json     page text from the parser
  data/chunks/<config name>/<source id>.jsonl  chunks with all metadata
"""

import json
from dataclasses import asdict
from pathlib import Path

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.models import Chunk, ParsedDocument
from iras_doc_rag.registry import build
from iras_doc_rag.settings import DATA_DIR
from iras_doc_rag.sources import load_sources


def _save_parsed(doc: ParsedDocument) -> None:
    out = DATA_DIR / "parsed" / doc.parser / f"{doc.source.id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    pages = [asdict(p) for p in doc.pages]
    out.write_text(json.dumps({"source_id": doc.source.id, "pages": pages}, indent=1))


def _save_chunks(config_name: str, source_id: str, chunks: list[Chunk]) -> None:
    out = DATA_DIR / "chunks" / config_name / f"{source_id}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")


def build_chunks(cfg: PipelineConfig) -> list[Chunk]:
    """Parse and chunk every guide in sources.yaml (no embedding, no database)."""
    parser = build("parser", cfg.parser)
    chunker = build("chunker", cfg.chunker)
    contextualizer = build("contextualizer", cfg.contextualizer)

    all_chunks: list[Chunk] = []
    for source in load_sources(cfg.path(cfg.sources)):
        pdf: Path = source.raw_path
        if not pdf.exists():
            raise FileNotFoundError(f"{pdf} is missing. Run scripts/download_sources.py first.")
        doc = parser.parse(source, pdf)
        _save_parsed(doc)
        chunks = contextualizer.contextualize(doc, chunker.chunk(doc))
        _save_chunks(cfg.index, source.id, chunks)
        print(f"{source.id}: {len(doc.pages)} pages -> {len(chunks)} chunks")
        all_chunks.extend(chunks)
    return all_chunks


def ingest(cfg: PipelineConfig) -> int:
    """Run the full ingestion for one config and replace its index in the store."""
    chunks = build_chunks(cfg)
    embedder = build("embedder", cfg.embedder)
    store = build("store", cfg.store, dimensions=embedder.dimensions)
    store.setup()
    vectors = embedder.embed_documents([c.embed_text for c in chunks])
    store.replace_index(cfg.index, chunks, vectors)
    print(f"Indexed {len(chunks)} chunks into index '{cfg.index}'.")
    return len(chunks)
