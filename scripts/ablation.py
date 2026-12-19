"""Compare the pipeline setups step by step: src/iras_doc_rag/eval/results/ablation.md.

Usage:
    uv run python scripts/ablation.py          (build the table from saved results)
    uv run python scripts/ablation.py --run    (first run the evals that have no results yet)

To redo an eval, run it with scripts/eval.py; it overwrites the saved result.
"""

import sys

from iras_doc_rag.cli import main

if __name__ == "__main__":
    main(["ablation", *sys.argv[1:]])
