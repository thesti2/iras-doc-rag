"""Run the golden-set evals for one pipeline config.

Usage:
    uv run python scripts/eval.py retrieval [--config configs/baseline.yaml]
    uv run python scripts/eval.py answers   [--config configs/baseline.yaml]
    uv run python scripts/eval.py all       [--config configs/baseline.yaml]
    uv run python scripts/eval.py tables    (table extraction, PyPDF vs Docling)
    uv run python scripts/eval.py context   (recall@k, docling vs docling_context)
    uv run python scripts/eval.py security  [--config ...] (PII masking, prompt-injection blocking;
                                            an AWS or Azure config tests its safety check)
    uv run python scripts/eval.py api       (golden questions through a running API)

Add --no-ragas to "answers" or "all" to skip the slow RAGAS judge.
"""

import sys

from iras_doc_rag.cli import main

COMMANDS = {
    "retrieval": ["eval-retrieval"],
    "answers": ["eval-answers"],
    "tables": ["eval-tables"],
    "context": ["eval-context"],
    "security": ["eval-security"],
    "api": ["eval-api"],
    "all": ["eval-retrieval", "eval-answers"],
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    for command in COMMANDS[sys.argv[1]]:
        args = sys.argv[2:]
        if command != "eval-answers":
            args = [a for a in args if a != "--no-ragas"]  # only the answer eval has it
        if command in ("eval-tables", "eval-context"):
            args = []  # these do not depend on a pipeline config
        main([command, *args])
