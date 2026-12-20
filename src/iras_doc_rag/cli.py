"""Command-line entry point:  uv run iras-doc-rag <command> [--config configs/baseline.yaml]

Commands:
  download         download the guides in data/sources.yaml to data/raw/
  ingest           parse, chunk, embed and index the guides for a config
  ask              answer one question with citations
  eval-retrieval   recall@k, MRR, nDCG@k on the golden set
  eval-answers     RAGAS + citation eval on the golden set, as a LangSmith experiment
  eval-tables      table extraction accuracy, PyPDF vs Docling (needs a docling ingest first)
  serve            start the API on http://127.0.0.1:8000 (docs at /docs)
  eval-api         ask the golden questions through a running API; checks quality and cache
  eval-security    PII masking and prompt-injection blocking on labelled samples
  eval-context     recall@k with vs without contextual chunks (compares two or more configs)
  ablation         one table comparing all setups, built from the saved eval results
"""

import argparse
import json
import sys

DEFAULT_CONFIG = "configs/baseline.yaml"


def main(argv: list[str] | None = None) -> None:
    # Windows consoles default to cp1252; guide text contains characters it can't print.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="iras-doc-rag", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    dl = sub.add_parser("download", help="download the guides to data/raw/")
    dl.add_argument("--force", action="store_true", help="re-download existing files")

    for name, help_text in [
        ("ingest", "parse, chunk, embed and index the guides"),
        ("eval-retrieval", "retrieval metrics on the golden set"),
        ("eval-answers", "RAGAS + citation eval as a LangSmith experiment"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--config", default=DEFAULT_CONFIG)
        if name == "eval-answers":
            p.add_argument(
                "--no-ragas",
                action="store_true",
                help="only answer and score citations/scope (skips the slow RAGAS judge)",
            )

    sub.add_parser("eval-tables", help="table extraction accuracy, PyPDF vs Docling")
    ctx = sub.add_parser("eval-context", help="recall@k with vs without contextual chunks")
    ctx.add_argument(
        "--configs",
        nargs="+",
        default=["configs/docling.yaml", "configs/docling_context.yaml"],
    )

    serve = sub.add_parser("serve", help="start the API")
    serve.add_argument("--config", help="default: API_CONFIG in .env, else agent_rerank_fused")
    # Only this machine by default; the Docker image passes 0.0.0.0.
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    api = sub.add_parser("eval-api", help="golden questions through a running API")
    api.add_argument("--config", help="the config the API runs (to compare with its results)")
    api.add_argument("--url", default="http://127.0.0.1:8000")
    sec = sub.add_parser("eval-security", help="PII masking and prompt-injection blocking")
    sec.add_argument(
        "--config", default=DEFAULT_CONFIG, help="an AWS or Azure config tests its own safety check"
    )

    ablation = sub.add_parser("ablation", help="one table comparing all setups")
    ablation.add_argument(
        "--run", action="store_true", help="first run the evals that have no saved results"
    )

    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--config", default=DEFAULT_CONFIG)
    ask.add_argument("--steps", action="store_true", help="show what the agent did")

    args = parser.parse_args(argv)

    # Imports are local so `--help` and `download` stay fast and need no API keys.
    from iras_doc_rag.settings import DATA_DIR, configure_langsmith, get_settings

    if args.command == "download":
        from iras_doc_rag.ingest.download import download_sources

        download_sources(DATA_DIR / "sources.yaml", force=args.force)
        return
    if args.command == "eval-tables":
        from iras_doc_rag.eval.table_eval import (
            TABLE_RESULTS_DIR,
            run_table_eval,
            write_before_after,
        )

        docling_dir, raw_dir = DATA_DIR / "parsed" / "docling", DATA_DIR / "raw"
        summary = run_table_eval(docling_dir, raw_dir)
        print(json.dumps(summary, indent=2))
        print(f"Report: {TABLE_RESULTS_DIR / 'table_eval.md'}")
        # Before-and-after on a table page: InvoiceNow p.43 (Example 24, two tables).
        page = write_before_after("gst_invoicenow_requirement", 43, docling_dir, raw_dir)
        print(f"Before-and-after: {page}")
        return

    from iras_doc_rag.config import load_config

    if args.command == "eval-context":
        from iras_doc_rag.eval.context_eval import CONTEXT_RESULTS_DIR, run_context_eval

        run_context_eval([load_config(path) for path in args.configs])
        print((CONTEXT_RESULTS_DIR / "recall_at_k.md").read_text(encoding="utf-8"))
        return

    if args.command == "eval-security":
        from iras_doc_rag.eval.golden import load_golden_set
        from iras_doc_rag.eval.security_eval import run_security_eval
        from iras_doc_rag.sources import load_sources

        cfg = load_config(args.config)
        known = {s.id for s in load_sources(cfg.path(cfg.sources))}
        items = load_golden_set(cfg.path(cfg.eval.golden_set), known)
        texts = [t for i in items for t in (i.question, *(turn.content for turn in i.history))]
        print(json.dumps(run_security_eval(texts, cfg), indent=2, ensure_ascii=False))
        return

    if args.command == "ablation":
        from iras_doc_rag.eval.ablation import ABLATION_FILE, run_ablation

        configure_langsmith()
        print(run_ablation(run=args.run))
        print(f"Saved: {ABLATION_FILE}")
        return

    if args.command in ("serve", "eval-api") and args.config is None:
        args.config = get_settings().api_config
    cfg = load_config(args.config)
    configure_langsmith()

    if args.command == "serve":
        import uvicorn

        from iras_doc_rag.api.app import create_app
        from iras_doc_rag.api.logs import setup_logging

        setup_logging()
        # log_config=None: keep our JSON logging instead of uvicorn's own format.
        uvicorn.run(create_app(cfg), host=args.host, port=args.port, log_config=None)
        return
    if args.command == "eval-api":
        from iras_doc_rag.eval.api_eval import run_api_eval

        print(json.dumps(run_api_eval(cfg, args.url), indent=2))
        return

    if args.command == "ingest":
        if cfg.aws:
            from iras_doc_rag.aws.ingest import ingest_aws

            ingest_aws(cfg)
        elif cfg.azure:
            from iras_doc_rag.azure.ingest import ingest_azure

            ingest_azure(cfg)
        else:
            from iras_doc_rag.ingest.indexer import ingest

            ingest(cfg)
    elif args.command == "ask":
        from iras_doc_rag.rag import build_rag

        answer = build_rag(cfg).answer(args.question)
        if args.steps and answer.steps:
            print("\n".join(answer.steps) + "\n")
        print(answer.text)
        if answer.grounded is False:
            print("\nNote: not every part of this answer could be confirmed in the guides.")
        if answer.citations:
            print("\nSources:")
            for c in answer.citations:
                print(f"  [{c.marker}] {c.label()}")
        if answer.disclaimer:
            print(f"\n{answer.disclaimer}")
    elif args.command == "eval-retrieval":
        from iras_doc_rag.eval.retrieval_eval import print_summary, run_retrieval_eval

        print_summary(run_retrieval_eval(cfg))
    elif args.command == "eval-answers":
        from iras_doc_rag.eval.answer_eval import run_answer_eval

        print(json.dumps(run_answer_eval(cfg, with_ragas=not args.no_ragas), indent=2))


if __name__ == "__main__":
    main()
