"""Contextual retrieval: add LLM-written context to each chunk before embedding.

A chunk on its own often lacks the facts that make it findable ("The rate is 9%" - of
what?). Following Anthropic's contextual retrieval recipe, an LLM reads the whole guide
plus one chunk and writes 1-2 sentences placing the chunk in the guide. That context is
embedded together with the chunk (Chunk.embed_text); Chunk.text stays the original
guide text, so answers still cite the guide word for word.

  NoContextualizer   chunks are embedded as they are (baseline)
  LLMContextualizer  local Ollama model writes the context, cached on disk

Speed: the prompt starts with the whole guide, identical for every chunk of that guide,
and chunks are processed guide by guide. Ollama keeps the processed prompt in memory and
reuses the shared beginning, so only the first chunk of a guide pays for reading it.
"""

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

from iras_doc_rag.models import Chunk, ParsedDocument
from iras_doc_rag.settings import DATA_DIR, get_settings


class NoContextualizer:
    def contextualize(self, doc: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]:
        return chunks


# Bump PROMPT_VERSION whenever the prompt changes, so cached contexts are regenerated.
PROMPT_VERSION = 1

DOCUMENT_PROMPT = """<document>
{document}
</document>"""

CHUNK_PROMPT = """Here is the chunk we want to situate within the whole document:
<chunk>
{chunk}
</chunk>
Please give a short succinct context (1-2 sentences) to situate this chunk within the \
overall document for the purposes of improving search retrieval of the chunk. Mention \
the guide's topic and what the chunk is about. Answer only with the succinct context \
and nothing else."""


class ContextCache:
    """Generated contexts in data/cache/contexts.sqlite, keyed by model, prompt version,
    guide text and chunk text. Re-running ingestion only generates contexts for chunks
    (or prompts) that changed."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS contexts (key TEXT PRIMARY KEY, context TEXT)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT context FROM contexts WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def put(self, key: str, context: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO contexts VALUES (?, ?)", (key, context))


class LLMContextualizer:
    """Writes context for each chunk with a local Ollama model.

    Uses Ollama's own chat API (not the OpenAI-compatible one) because only it lets a
    request set the context window (`num_ctx`): the whole guide must fit, and the
    largest guide is about 33k tokens.
    """

    def __init__(
        self,
        model: str = "qwen3.5:9b-q4_K_M",
        num_ctx: int = 49152,
        think: bool = False,
        temperature: float = 0.0,
        timeout_seconds: float = 1800,
    ):
        self.model = model
        self.num_ctx = num_ctx
        self.think = think
        self.temperature = temperature
        # Ollama's native API lives next to its OpenAI-compatible /v1 endpoint.
        self.url = get_settings().ollama_base_url.removesuffix("/v1") + "/api/chat"
        self.client = httpx.Client(timeout=timeout_seconds)
        self.cache = ContextCache(DATA_DIR / "cache" / "contexts.sqlite")

    def contextualize(self, doc: ParsedDocument, chunks: list[Chunk]) -> list[Chunk]:
        document = "\n\n".join(page.text for page in doc.pages)
        doc_hash = hashlib.sha256(document.encode()).hexdigest()
        started, generated = time.time(), 0
        for i, chunk in enumerate(chunks, start=1):
            key = hashlib.sha256(
                f"{self.model}|{PROMPT_VERSION}|{doc_hash}|{chunk.text}".encode()
            ).hexdigest()
            context = self.cache.get(key)
            if context is None:
                context = self._generate(document, chunk.text)
                self.cache.put(key, context)
                generated += 1
            chunk.context = context
            if generated and i % 20 == 0:
                print(f"  context {i}/{len(chunks)} ({time.time() - started:.0f}s)")
        if generated:
            print(f"  wrote {generated} contexts in {time.time() - started:.0f}s")
        return chunks

    def _generate(self, document: str, chunk_text: str) -> str:
        response = self.client.post(
            self.url,
            json={
                "model": self.model,
                "stream": False,
                "think": self.think,
                "options": {"num_ctx": self.num_ctx, "temperature": self.temperature},
                "messages": [
                    # The guide comes first and is identical for every chunk of the guide,
                    # so Ollama can reuse the work it already did on it.
                    {
                        "role": "user",
                        "content": DOCUMENT_PROMPT.format(document=document)
                        + "\n\n"
                        + CHUNK_PROMPT.format(chunk=chunk_text),
                    },
                ],
            },
        )
        response.raise_for_status()
        return response.json()["message"]["content"].strip()
