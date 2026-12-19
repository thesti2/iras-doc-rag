"""Retrieval eval: recall@k, MRR and nDCG@k for one pipeline config.

Steps:
  1. Load every chunk stored for the config's index.
  2. Map golden-set labels (quotes) to this run's chunk IDs, strict and lenient.
  3. Retrieve the top k for each in-scope question and score against both mappings.

Out-of-scope questions are skipped here; they are scored on the answer only.
Results go to src/iras_doc_rag/eval/results/<config name>/.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.eval.golden import GoldenItem, load_golden_set
from iras_doc_rag.eval.matching import map_labels, mapping_report
from iras_doc_rag.eval.metrics import ndcg_at_k, recall_at_k, reciprocal_rank
from iras_doc_rag.retrieval.retriever import Retriever
from iras_doc_rag.sources import load_sources

RESULTS_DIR = Path(__file__).parent / "results"
MODES = ("strict", "lenient")


def query_for(item: GoldenItem) -> str:
    """The search query for a golden question.

    The baseline searches with the question exactly as asked, even for follow-ups like
    "this scheme". Resolving those from the conversation history is the agent's job (Phase 4).
    """
    return item.question


def results_dir(cfg: PipelineConfig) -> Path:
    out = RESULTS_DIR / cfg.name
    out.mkdir(parents=True, exist_ok=True)
    return out


def run_retrieval_eval(cfg: PipelineConfig) -> dict:
    k = cfg.eval.k
    known = {s.id for s in load_sources(cfg.path(cfg.sources))}
    items = load_golden_set(cfg.path(cfg.eval.golden_set), known)
    retriever = Retriever.from_config(cfg)

    chunks = retriever.store.all_chunks(cfg.index)
    if not chunks:
        raise RuntimeError(f"No chunks stored for index '{cfg.index}'. Run ingest first.")
    mapping = map_labels(items, chunks)

    per_question = []
    for item in (i for i in items if i.in_scope):
        hits = retriever.retrieve(query_for(item), top_k=k)
        retrieved = [h.chunk.chunk_id for h in hits]
        record = {
            "id": item.id,
            "type": item.type,
            "query": query_for(item),
            "retrieved": [
                {
                    "chunk_id": h.chunk.chunk_id,
                    "guide": h.chunk.source_id,
                    "page": h.chunk.page_start,
                    "is_latest": h.chunk.is_latest,
                    "score": round(h.score, 4),
                }
                for h in hits
            ],
        }
        for mode in MODES:
            relevant = [m.ids(mode) for m in mapping[item.id]]
            record[mode] = {
                f"recall@{k}": recall_at_k(retrieved, relevant, k),
                "mrr": reciprocal_rank(retrieved, relevant, k),
                f"ndcg@{k}": ndcg_at_k(retrieved, relevant, k),
            }
        per_question.append(record)

    summary = {
        "config": cfg.name,
        "index": cfg.index,
        "retrieval": {
            "mode": cfg.retriever.mode,
            "reranker": cfg.reranker.name,
            "latest_only": cfg.retriever.latest_only,
        },
        "k": k,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "questions": len(per_question),
        "chunks_in_index": len(chunks),
        # Share of the top-k hits that come from an outdated edition (is_latest = false).
        # 0 whenever the latest-only filter is on.
        "outdated_share_in_top_k": round(
            mean(not h["is_latest"] for r in per_question for h in r["retrieved"]), 4
        ),
        "overall": _averages(per_question),
        "by_type": {
            t: _averages([r for r in per_question if r["type"] == t])
            for t in sorted({r["type"] for r in per_question})
        },
    }

    out = results_dir(cfg)
    (out / "label_mapping.json").write_text(json.dumps(mapping_report(mapping), indent=2))
    (out / "retrieval_per_question.json").write_text(json.dumps(per_question, indent=2))
    (out / "retrieval_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def _averages(records: list[dict]) -> dict:
    if not records:
        return {}
    return {
        mode: {
            metric: round(mean(r[mode][metric] for r in records), 4) for metric in records[0][mode]
        }
        for mode in MODES
    }


def print_summary(summary: dict) -> None:
    print(f"\nRetrieval eval: {summary['config']} ({summary['questions']} in-scope questions)")
    rows = [("overall", summary["overall"])] + list(summary["by_type"].items())
    metrics = list(summary["overall"]["strict"])
    header = f"{'':12} {'mode':8} " + " ".join(f"{m:>10}" for m in metrics)
    print(header)
    for name, scores in rows:
        for mode in MODES:
            values = " ".join(f"{scores[mode][m]:>10.3f}" for m in metrics)
            print(f"{name:12} {mode:8} {values}")
