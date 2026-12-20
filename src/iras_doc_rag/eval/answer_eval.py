"""Answer eval, run as a LangSmith experiment.

It runs in two stages, so a local answer model and a local judge model never have to be
loaded at the same time (Ollama would otherwise swap them in and out for every question):

  1. Answer every golden question and score the deterministic metrics (fast).
  2. Score the same experiment with RAGAS (slow: about 15 judge calls per question).

The evaluators:

  RAGAS (judge = the eval.judge model, in-scope questions only)
    faithfulness, answer_relevancy, context_precision, context_recall
  Citations (deterministic, in-scope questions only)
    citation_precision  share of cited (guide, page) pairs that match a labelled source
    citation_recall     share of labelled sources that the answer cites
  Sources (deterministic, in-scope questions only)
    source_recall       share of labelled quotes contained in the chunks the LLM was shown.
                        Equals strict recall@5 for the single-step pipeline; for the agent
                        it also covers query rewriting, splitting, retries and grading.
  Scope handling (all questions)
    scope_handling      1 if the pipeline answers in-scope questions and replies
                        "Not found in the guides" to out-of-scope ones

The golden set is uploaded as a LangSmith dataset named "<eval.langsmith_dataset>-<hash>".
The hash changes whenever golden_set.yaml changes, so experiments on one dataset version
stay comparable. A local copy of the results is written to eval/results/<config name>/.
"""

import asyncio
import hashlib
import json
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from statistics import mean

from langsmith import Client
from langsmith.wrappers import wrap_openai
from openai import AsyncOpenAI
from ragas.embeddings.base import embedding_factory
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.eval.golden import GoldenItem, load_golden_set
from iras_doc_rag.eval.matching import contains_quote
from iras_doc_rag.eval.retrieval_eval import results_dir
from iras_doc_rag.llm import LOCAL_TIMEOUT_SECONDS, endpoint, ollama_model
from iras_doc_rag.rag import build_rag, is_not_found
from iras_doc_rag.settings import get_settings, require
from iras_doc_rag.sources import load_sources

# --- dataset ---------------------------------------------------------------------


def sync_dataset(client: Client, cfg: PipelineConfig, items: list[GoldenItem]) -> str:
    """Create the LangSmith dataset for this version of the golden set if it doesn't exist."""
    golden_bytes = cfg.path(cfg.eval.golden_set).read_bytes()
    name = f"{cfg.eval.langsmith_dataset}-{hashlib.sha256(golden_bytes).hexdigest()[:8]}"
    if client.has_dataset(dataset_name=name):
        return name

    dataset = client.create_dataset(name, description="IRAS e-Tax Guide RAG golden set")
    client.create_examples(
        dataset_id=dataset.id,
        examples=[
            {
                "inputs": {
                    "id": item.id,
                    "question": item.question,
                    "history": [t.model_dump() for t in item.history],
                },
                "outputs": {
                    "type": item.type,
                    "expected_answer": item.expected_answer,
                    "sources": [s.model_dump() for s in item.sources],
                },
            }
            for item in items
        ],
    )
    return name


# --- evaluators --------------------------------------------------------------------


def _cites_source(citation: dict, source: dict) -> bool:
    return (
        citation["guide"] == source["guide"]
        and citation["page_start"] <= source["page"] <= citation["page_end"]
    )


def citation_evaluator(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
    sources = reference_outputs["sources"]
    if not sources:  # out of scope: nothing to cite
        return {"results": []}
    cited = outputs["citations"]
    precision = (
        sum(any(_cites_source(c, s) for s in sources) for c in cited) / len(cited) if cited else 0
    )
    recall = sum(any(_cites_source(c, s) for c in cited) for s in sources) / len(sources)
    return {
        "results": [
            {"key": "citation_precision", "score": precision},
            {"key": "citation_recall", "score": recall},
        ]
    }


def source_evaluator(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
    sources = reference_outputs["sources"]
    if not sources:
        return {"results": []}
    shown = list(zip(outputs["context_guides"], outputs["contexts"], strict=True))
    found = [
        any(guide == s["guide"] and contains_quote(s["quote"], text) for guide, text in shown)
        for s in sources
    ]
    return {"key": "source_recall", "score": sum(found) / len(found)}


def scope_evaluator(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
    # An out-of-scope question must get the "not found" reply. Asking the user to clarify
    # (an agent route) is not an answer from the guides, but it isn't a refusal either.
    if reference_outputs["type"] == "out_of_scope":
        return {"key": "scope_handling", "score": int(is_not_found(outputs["answer"]))}
    return {"key": "scope_handling", "score": int(outputs["found"])}


def make_ragas_evaluator(cfg: PipelineConfig):
    judge = cfg.eval.judge
    judge_key, judge_base_url = endpoint(judge)
    judge_model = ollama_model(judge)  # the num_ctx variant for Ollama, if configured
    openai_key = require(get_settings().openai_api_key, "OPENAI_API_KEY")
    # Extra settings sent with every judge call (e.g. reasoning_effort="none" turns
    # thinking off, which makes a local judge much faster).
    model_args = {"reasoning_effort": judge.reasoning_effort} if judge.reasoning_effort else {}
    if judge.temperature is not None:
        model_args["temperature"] = judge.temperature
    if judge.max_tokens is not None:
        model_args["max_tokens"] = judge.max_tokens

    async def score_all(question: str, answer: str, contexts: list[str], reference: str) -> dict:
        # Fresh async clients per call (each evaluator call runs in its own event loop),
        # closed with `async with` before that loop ends.
        async with (
            AsyncOpenAI(
                api_key=judge_key, base_url=judge_base_url, timeout=LOCAL_TIMEOUT_SECONDS
            ) as judge_client,
            AsyncOpenAI(api_key=openai_key) as embedding_client,
        ):
            # wrap_openai records every judge call in LangSmith, nested under this question's
            # evaluator run: the claims RAGAS pulled from the answer, and the judge's verdict
            # and reason for each. RAGAS itself only returns the final number.
            llm = llm_factory(
                judge_model, client=wrap_openai(judge_client, chat_name="RAGAS judge"), **model_args
            )
            embeddings = embedding_factory(
                "openai", model=cfg.eval.judge_embedding_model, client=embedding_client
            )
            metrics = {
                "faithfulness": lambda: Faithfulness(llm=llm).ascore(
                    user_input=question, response=answer, retrieved_contexts=contexts
                ),
                "answer_relevancy": lambda: AnswerRelevancy(llm=llm, embeddings=embeddings).ascore(
                    user_input=question, response=answer
                ),
                "context_precision": lambda: ContextPrecision(llm=llm).ascore(
                    user_input=question, reference=reference, retrieved_contexts=contexts
                ),
                "context_recall": lambda: ContextRecall(llm=llm).ascore(
                    user_input=question, retrieved_contexts=contexts, reference=reference
                ),
            }
            # One metric at a time: a local model works through requests one by one
            # anyway, and firing them all at once only makes later ones wait (and time out).
            results = []
            for name, score in metrics.items():
                try:
                    results.append({"key": name, "score": (await score()).value})
                except Exception as e:  # a judge failure (e.g. unparseable output) is recorded
                    results.append({"key": name, "score": None, "comment": f"error: {e}"})
            return {"results": results}

    def ragas_evaluator(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
        if reference_outputs["type"] == "out_of_scope":
            return {"results": []}
        return asyncio.run(
            score_all(
                inputs["question"],
                outputs["answer"],
                outputs["contexts"],
                reference_outputs["expected_answer"],
            )
        )

    return ragas_evaluator


# --- run ---------------------------------------------------------------------------


def run_answer_eval(cfg: PipelineConfig, with_ragas: bool = True) -> dict:
    settings = get_settings()
    client = Client(api_key=require(settings.langsmith_api_key, "LANGSMITH_API_KEY"))
    known = {s.id for s in load_sources(cfg.path(cfg.sources))}
    items = load_golden_set(cfg.path(cfg.eval.golden_set), known)
    dataset = sync_dataset(client, cfg, items)
    rag = build_rag(cfg)

    def target(inputs: dict) -> dict:
        # The single-step pipeline ignores `history`; the agent uses it for follow-ups.
        started = time.perf_counter()
        answer = rag.answer(inputs["question"], history=inputs.get("history"))
        seconds = time.perf_counter() - started
        return {
            "answer": answer.text,
            "found": answer.found,
            "citations": [
                {
                    "guide": c.source_id,
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "section": c.section,
                }
                for c in answer.citations
            ],
            "contexts": [h.chunk.text for h in answer.hits],
            "context_guides": [h.chunk.source_id for h in answer.hits],
            "route": answer.route,
            "grounded": answer.grounded,
            "steps": answer.steps,
            "usage": answer.usage,
            "seconds": round(seconds, 1),
        }

    # Stage 1: answer every question, score citations and scope.
    answered = client.evaluate(
        target,
        data=dataset,
        evaluators=[citation_evaluator, source_evaluator, scope_evaluator],
        experiment_prefix=cfg.name,
        metadata={
            "config": cfg.model_dump(),
            "llm": _answer_model(cfg),
            "judge": cfg.eval.judge.model,
        },
        max_concurrency=cfg.eval.concurrency,
    )
    rows = list(answered)

    # Stage 2: add the RAGAS scores to the same experiment.
    if with_ragas:
        judged = client.evaluate(
            answered.experiment_name,
            evaluators=[make_ragas_evaluator(cfg)],
            max_concurrency=cfg.eval.concurrency,
        )
        ragas_scores = {row["example"].id: row["evaluation_results"]["results"] for row in judged}
        for row in rows:
            row["evaluation_results"]["results"].extend(ragas_scores.get(row["example"].id, []))

    return _save_local(cfg, answered.experiment_name, rows)


def _save_local(cfg: PipelineConfig, experiment: str, rows: list) -> dict:
    per_question = []
    for row in rows:
        example, outputs = row["example"], row["run"].outputs or {}
        per_question.append(
            {
                "id": example.inputs["id"],
                "type": example.outputs["type"],
                "question": example.inputs["question"],
                "answer": outputs.get("answer"),
                "found": outputs.get("found"),
                "citations": outputs.get("citations"),
                "route": outputs.get("route"),
                "grounded": outputs.get("grounded"),
                "steps": outputs.get("steps"),
                "usage": outputs.get("usage"),
                # How much guide text the LLM was shown: more text makes recall easier.
                "context_chunks": len(outputs.get("contexts") or []),
                "context_chars": sum(len(c) for c in outputs.get("contexts") or []),
                "seconds": outputs.get("seconds"),
                "scores": {r.key: r.score for r in row["evaluation_results"]["results"]},
            }
        )
    per_question.sort(key=lambda r: r["id"])

    def averages(records: list[dict]) -> dict:
        values = defaultdict(list)
        for r in records:
            for key, score in r["scores"].items():
                if score is not None:
                    values[key].append(score)
        return {key: round(mean(v), 4) for key, v in sorted(values.items())}

    summary = {
        "config": cfg.name,
        "experiment": experiment,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seconds_per_question": round(mean(r["seconds"] or 0 for r in per_question), 1),
        "context_chunks_per_question": round(mean(r["context_chunks"] for r in per_question), 1),
        "context_chars_per_question": round(mean(r["context_chars"] for r in per_question)),
        "usage_total": dict(sum((Counter(r["usage"] or {}) for r in per_question), Counter())),
        "overall": averages(per_question),
        "by_type": {
            t: averages([r for r in per_question if r["type"] == t])
            for t in sorted({r["type"] for r in per_question})
        },
    }
    out = results_dir(cfg)
    (out / "answers_per_question.json").write_text(json.dumps(per_question, indent=2))
    (out / "answers_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def _answer_model(cfg: PipelineConfig) -> str:
    if cfg.azure:
        return "gpt-5.6-luna"  # infra/azure/models.tf
    return cfg.llm.model if cfg.llm else "chosen by AWS"
