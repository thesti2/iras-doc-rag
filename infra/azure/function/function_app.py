"""Where Azure Functions looks for the app. The code is in src/iras_doc_rag/azure/function.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from iras_doc_rag.azure.function import app  # noqa: E402, F401
