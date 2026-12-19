"""Loading eval: recall@k with and without contextual chunks.

Compares indexes that differ only in the contextualizer (e.g. `docling` vs
`docling_context`). Each question is searched once per index with a deep top-k, and
recall is read off at several cut-offs, strict and lenient, so the report shows where
the LLM-written context moves a source into (or out of) the top k.

Results: src/iras_doc_rag/eval/results/context/recall_at_k.{json,md}
"""

import json
from datetime import UTC, datetime
from statistics import mean

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.eval.golden import load_golden_set
from iras_doc_rag.eval.matching import map_labels
from iras_doc_rag.eval.metrics import recall_at_k
from iras_doc_rag.eval.retrieval_eval import MODES, RESULTS_DIR, query_for
from iras_doc_rag.retrieval.retriever import Retriever
from iras_doc_rag.sources import load_sources

CUTOFFS = (1, 3, 5, 10, 20)
CONTEXT_RESULTS_DIR = RESULTS_DIR / "context"


def recall_curve(cfg: PipelineConfig) -> dict:
    """Mean recall at each cut-off, overall and per question type, for one index."""
    known = {s.id for s in load_sources(cfg.path(cfg.sources))}
    items = [i for i in load_golden_set(cfg.path(cfg.eval.golden_set), known) if i.in_scope]
    retriever = Retriever.from_config(cfg)
    chunks = retriever.store.all_chunks(cfg.index)
    if not chunks:
        raise RuntimeError(f"No chunks stored for index '{cfg.index}'. Run ingest first.")
    mapping = map_labels(items, chunks)

    rows = []
    for item in items:
        hits = retriever.retrieve(query_for(item), top_k=max(CUTOFFS))
        retrieved = [h.chunk.chunk_id for h in hits]
        row = {"id": item.id, "type": item.type}
        for mode in MODES:
            relevant = [m.ids(mode) for m in mapping[item.id]]
            row[mode] = {k: recall_at_k(retrieved, relevant, k) for k in CUTOFFS}
        rows.append(row)

    def average(subset: list[dict]) -> dict:
        return {
            mode: {k: round(mean(r[mode][k] for r in subset), 3) for k in CUTOFFS} for mode in MODES
        }

    types = sorted({r["type"] for r in rows})
    return {
        "overall": average(rows),
        "by_type": {t: average([r for r in rows if r["type"] == t]) for t in types},
        "per_question": rows,
    }


def run_context_eval(configs: list[PipelineConfig]) -> dict:
    results = {cfg.name: recall_curve(cfg) for cfg in configs}
    report = {"run_at": datetime.now(UTC).isoformat(timespec="seconds"), "indexes": results}
    CONTEXT_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (CONTEXT_RESULTS_DIR / "recall_at_k.json").write_text(json.dumps(report, indent=2))
    (CONTEXT_RESULTS_DIR / "recall_at_k.md").write_text(_markdown(results), encoding="utf-8")
    return report


def _markdown(results: dict) -> str:
    header = "| index | group | mode | " + " | ".join(f"recall@{k}" for k in CUTOFFS) + " |"
    lines = [
        "# Recall@k with and without contextual chunks",
        "",
        "Same parser, chunker and embeddings; only the LLM-written chunk context differs.",
        "",
        header,
        "|---|---|---" + "|---" * len(CUTOFFS) + "|",
    ]
    for name, res in results.items():
        groups = {"overall": res["overall"], **res["by_type"]}
        for group, scores in groups.items():
            for mode in MODES:
                cells = " | ".join(f"{scores[mode][k]:.2f}" for k in CUTOFFS)
                lines.append(f"| {name} | {group} | {mode} | {cells} |")
    return "\n".join(lines) + "\n"
