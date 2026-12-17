"""Download the IRAS guides listed in data/sources.yaml into data/raw/.

Usage:
    uv run python scripts/download_sources.py [--force]
"""

import argparse

from iras_doc_rag.ingest.download import download_sources
from iras_doc_rag.settings import DATA_DIR

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()
    download_sources(DATA_DIR / "sources.yaml", force=args.force)
