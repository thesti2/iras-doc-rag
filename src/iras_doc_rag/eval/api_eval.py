"""API eval: ask the golden questions through a running API, twice.

Round 1 checks that the API layers (cleaning, masking, filters, JSON) don't change the
answers: citations and scope handling are scored like in the answer eval and compared with
that config's saved results. Round 2 repeats every question to measure the cache.

No RAGAS judge and no LangSmith experiment, so it takes a few minutes and costs nothing.
"""

import json
import time
from statistics import mean, median

import httpx

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.eval.answer_eval import citation_evaluator, scope_evaluator
from iras_doc_rag.eval.golden import GoldenItem, load_golden_set
from iras_doc_rag.eval.retrieval_eval import results_dir
from iras_doc_rag.sources import load_sources

KEYS = ("citation_precision", "citation_recall", "scope_handling")


def _ask(client: httpx.Client, item: GoldenItem) -> tuple[dict, float]:
    body = {"question": item.question, "history": [t.model_dump() for t in item.history]}
    started = time.perf_counter()
    response = client.post("/ask", json=body)
    seconds = time.perf_counter() - started
    response.raise_for_status()
    return response.json(), seconds


def _scores(item: GoldenItem, reply: dict) -> dict:
    outputs = {"answer": reply["answer"], "found": reply["found"], "citations": reply["sources"]}
    reference = {"type": item.type, "sources": [s.model_dump() for s in item.sources]}
    scores = {r["key"]: r["score"] for r in citation_evaluator({}, outputs, reference)["results"]}
    return scores | {"scope_handling": scope_evaluator({}, outputs, reference)["score"]}


def _averages(rows: list[dict]) -> dict:
    return {
        key: round(mean(r["scores"][key] for r in rows if key in r["scores"]), 4) for key in KEYS
    }


def run_api_eval(cfg: PipelineConfig, url: str) -> dict:
    known = {s.id for s in load_sources(cfg.path(cfg.sources))}
    items = load_golden_set(cfg.path(cfg.eval.golden_set), known)
    rows, repeats = [], []
    with httpx.Client(base_url=url, timeout=600) as client:
        for item in items:
            reply, seconds = _ask(client, item)
            rows.append(
                {
                    "id": item.id,
                    "seconds": round(seconds, 2),
                    "cached": reply["cached"],
                    "masked": reply["masked"],
                    "answer": reply["answer"],
                    "scores": _scores(item, reply),
                }
            )
        for item in items:
            reply, seconds = _ask(client, item)
            repeats.append((reply["cached"], seconds))

    summary = {
        "config": cfg.name,
        "api": _averages(rows),
        "seconds_median": round(median(r["seconds"] for r in rows), 2),
        "repeat": {
            "cache_hits": sum(hit for hit, _ in repeats),
            "seconds_median": round(median(s for _, s in repeats), 4),
        },
        "already_cached_in_round_1": sum(r["cached"] for r in rows),  # should be 0
    }
    direct_file = results_dir(cfg) / "answers_per_question.json"
    if direct_file.exists():
        direct = {r["id"]: r for r in json.loads(direct_file.read_text())}
        summary["direct"] = _averages(list(direct.values()))
        summary["different_answer_text"] = [
            r["id"] for r in rows if r["answer"] != direct[r["id"]]["answer"]
        ]
    out = results_dir(cfg) / "api_eval.json"
    out.write_text(json.dumps({"summary": summary, "per_question": rows}, indent=2))
    return summary
