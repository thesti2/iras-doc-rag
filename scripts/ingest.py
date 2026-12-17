"""Parse, chunk, embed and index the guides for one pipeline config.

Usage:
    uv run python scripts/ingest.py [--config configs/baseline.yaml]
"""

import sys

from iras_doc_rag.cli import main

if __name__ == "__main__":
    main(["ingest", *sys.argv[1:]])
