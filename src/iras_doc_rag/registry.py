"""Maps config names to implementations, e.g. `parser: {name: pypdf}` -> PyPDFParser.

Implementations are referenced as "module:ClassName" strings and imported only when
used, so heavy optional dependencies (Docling, torch, ...) never load unless selected.

To add an option: implement the Protocol from `interfaces.py`, then add one line here.
"""

import importlib
from typing import Any

from iras_doc_rag.config import ComponentConfig

COMPONENTS: dict[str, dict[str, str]] = {
    "parser": {
        "pypdf": "iras_doc_rag.ingest.parsers.pypdf_parser:PyPDFParser",
        "docling": "iras_doc_rag.ingest.parsers.docling_parser:DoclingParser",
    },
    "chunker": {
        "recursive": "iras_doc_rag.ingest.chunkers.recursive:RecursiveChunker",
        "hybrid": "iras_doc_rag.ingest.chunkers.hybrid:HybridDoclingChunker",
    },
    "contextualizer": {
        "none": "iras_doc_rag.ingest.contextualizers:NoContextualizer",
        "llm": "iras_doc_rag.ingest.contextualizers:LLMContextualizer",
    },
    "embedder": {
        "openai": "iras_doc_rag.ingest.embeddings:OpenAIEmbedder",
    },
    "store": {
        "paradedb": "iras_doc_rag.retrieval.stores.paradedb:ParadeDBStore",
    },
    "reranker": {
        "none": "iras_doc_rag.retrieval.rerankers:NoReranker",
        "bge": "iras_doc_rag.retrieval.rerankers:TEIReranker",  # bge-reranker-v2-m3 container
    },
}


def build(kind: str, cfg: ComponentConfig, **extra: Any) -> Any:
    """Instantiate the `kind` component named in `cfg`, passing its params and `extra`."""
    try:
        target = COMPONENTS[kind][cfg.name]
    except KeyError:
        options = ", ".join(COMPONENTS.get(kind, {})) or "none"
        raise ValueError(f"Unknown {kind} '{cfg.name}'. Available: {options}") from None
    module_name, class_name = target.split(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    return cls(**cfg.params, **extra)
