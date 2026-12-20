"""Ablation: what does each part of the pipeline add?

Each row of the table changes one thing compared with the row before it (or the row named in
`compared_to`). The table is built from the saved eval results, so making it is free; use
`run=True` to run the evals that are missing first (GPU and LLM time).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from iras_doc_rag.config import load_config
from iras_doc_rag.eval.retrieval_eval import RESULTS_DIR

ABLATION_FILE = RESULTS_DIR / "ablation.md"


@dataclass(frozen=True)
class Step:
    config: str  # file name in configs/, without .yaml
    change: str
    compared_to: str = ""


# The agents have no retrieval scores of their own: they search several times per question, so
# "top 5 for the question" doesn't exist. `source recall` is the comparable number.
STEPS = (
    Step("baseline", "PyPDF, recursive chunks, dense search"),
    Step("docling", "+ Docling and hierarchy-aware chunks", "baseline"),
    Step("docling_context", "+ LLM-written context per chunk", "docling"),
    Step("hybrid", "+ BM25, fused with RRF", "docling_context"),
    Step("hybrid_rerank", "+ BGE reranker (replaces the order)", "hybrid"),
    Step("hybrid_rerank_fused", "+ reranker fused with the search order", "hybrid_rerank"),
    Step("agent_no_rerank", "`hybrid` + agent", "hybrid"),
    Step("agent", "`hybrid_rerank` + agent", "hybrid_rerank"),
    Step("agent_rerank_fused", "`hybrid_rerank_fused` + agent", "hybrid_rerank_fused"),
    # Not one change but all of them: every part is an AWS service, including the answer model.
    Step("aws_agentic", "everything on AWS (Bedrock)", "agent_rerank_fused"),
    # The same on Azure (AI Search and Foundry), then with our own fixes for the gaps it showed.
    Step("azure_agentic", "everything on Azure (AI Search)", "agent_rerank_fused"),
    Step("azure_fixes", "`azure_agentic` + our fixes", "azure_agentic"),
)

RETRIEVAL = (("recall@5", "recall@5"), ("mrr", "MRR"), ("ndcg@5", "nDCG@5"))
ANSWERS = (
    ("faithfulness", "faithful."),
    ("answer_relevancy", "ans. rel."),
    ("context_precision", "ctx prec."),
    ("context_recall", "ctx recall"),
    ("citation_precision", "cite P"),
    ("citation_recall", "cite R"),
    ("source_recall", "source recall"),
    ("scope_handling", "scope"),
)


def run_ablation(run: bool = False, results: Path = RESULTS_DIR) -> str:
    """Build the ablation report from saved results and write it to results/ablation.md."""
    if run:
        _run_missing(results)
    report = build_report(results)
    (results / ABLATION_FILE.name).write_text(report, encoding="utf-8")
    return report


def _run_missing(results: Path) -> None:
    # Imported here: building the table needs neither the LLM nor the database.
    from iras_doc_rag.eval.answer_eval import run_answer_eval
    from iras_doc_rag.eval.retrieval_eval import run_retrieval_eval

    for step in STEPS:
        cfg = load_config(f"configs/{step.config}.yaml")
        one_search = not (cfg.agent or cfg.aws or cfg.azure)
        if one_search and not (results / cfg.name / "retrieval_summary.json").exists():
            print(f"retrieval eval: {cfg.name}")
            run_retrieval_eval(cfg)
        if not (results / cfg.name / "answers_summary.json").exists():
            print(f"answer eval: {cfg.name}")
            run_answer_eval(cfg)


def build_report(results: Path = RESULTS_DIR) -> str:
    retrieval = {s.config: _retrieval_scores(results / s.config) for s in STEPS}
    answers = {s.config: _answer_scores(results / s.config, retrieval[s.config]) for s in STEPS}
    return "\n".join(
        [
            "# Ablation",
            "",
            "Built by `uv run python scripts/ablation.py` from the saved eval results.",
            "Strict scores; 12 in-scope questions (scope: all 14). One question moves a score by",
            "up to 0.08, so differences of that size are not evidence on their own.",
            "",
            "## Retrieval",
            "",
            *_table(RETRIEVAL, retrieval, lambda s: retrieval[s.config]),
            "",
            "## Answers (RAGAS judge: local gemma4:e4b)",
            "",
            *_table(ANSWERS, answers, lambda s: True, extra=("s/question", "seconds")),
            "",
            "Source recall = share of the labelled quotes in the chunks the LLM saw. For configs",
            "without the agent that is the strict recall@5.",
            "",
            "## Change per step",
            "",
            *_changes(answers),
            "",
        ]
    )


def _table(
    metrics: tuple[tuple[str, str], ...],
    scores: dict[str, dict],
    include: Callable[[Step], object],
    extra: tuple[str, str] | None = None,
) -> list[str]:
    head = ["config", "what changes", *(label for _, label in metrics)]
    if extra:
        head.append(extra[0])
    rows = [head, ["---"] * len(head)]
    for step in STEPS:
        if include(step):
            s = scores[step.config]
            row = [step.config, step.change, *(_number(s.get(key)) for key, _ in metrics)]
            if extra:
                row.append(_number(s.get(extra[1]), digits=1))
            rows.append(row)
    return [f"| {' | '.join(row)} |" for row in rows]


def _changes(answers: dict[str, dict]) -> list[str]:
    """Each step minus the step it builds on, for the scores that don't depend on a judge."""
    keys = [
        m for m in ANSWERS if m[0] in ("source_recall", "citation_precision", "citation_recall")
    ]
    head = ["step", "compared to", *(label for _, label in keys)]
    rows = [head, ["---"] * len(head)]
    for step in STEPS:
        if step.compared_to:
            new, old = answers[step.config], answers[step.compared_to]
            deltas = [f"{new[k] - old[k]:+.2f}" if k in new and k in old else "-" for k, _ in keys]
            rows.append([step.config, step.compared_to, *deltas])
    return [f"| {' | '.join(row)} |" for row in rows]


def _retrieval_scores(folder: Path) -> dict:
    summary = _read(folder / "retrieval_summary.json")
    return summary["overall"]["strict"] if summary else {}


def _answer_scores(folder: Path, retrieval: dict) -> dict:
    summary = _read(folder / "answers_summary.json")
    if not summary:
        return {}
    scores = dict(summary["overall"])
    # Evals from before Phase 4 did not save these two.
    if "recall@5" in retrieval:
        scores.setdefault("source_recall", retrieval["recall@5"])
    if "seconds_per_question" in summary:
        scores["seconds"] = summary["seconds_per_question"]
    return scores


def _read(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _number(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"
