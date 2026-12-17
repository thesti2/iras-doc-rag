"""OpenAI embeddings with an on-disk cache.

Every embedded text is stored in data/cache/embeddings.sqlite, keyed by
(model, dimensions, text). Re-running ingestion or an ablation only pays for texts
that were never embedded before.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from langchain_openai import OpenAIEmbeddings

from iras_doc_rag.settings import DATA_DIR, get_settings, require


class EmbeddingCache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vec TEXT)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # A short-lived connection per call: SQLite connections can't be shared across
        # threads, and the LangSmith eval runs the pipeline in worker threads.
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()

    @staticmethod
    def key(model: str, dimensions: int, text: str) -> str:
        return hashlib.sha256(f"{model}|{dimensions}|{text}".encode()).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        with self._connect() as db:
            for i in range(0, len(keys), 500):  # stay under SQLite's parameter limit
                batch = keys[i : i + 500]
                marks = ",".join("?" * len(batch))
                rows = db.execute(f"SELECT key, vec FROM embeddings WHERE key IN ({marks})", batch)
                found.update({k: json.loads(v) for k, v in rows})
        return found

    def put_many(self, items: dict[str, list[float]]) -> None:
        with self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO embeddings VALUES (?, ?)",
                [(k, json.dumps(v)) for k, v in items.items()],
            )


class OpenAIEmbedder:
    def __init__(self, model: str = "text-embedding-3-small", dimensions: int = 1536):
        self.model = model
        self.dimensions = dimensions
        self.cache = EmbeddingCache(DATA_DIR / "cache" / "embeddings.sqlite")
        self._client: OpenAIEmbeddings | None = None

    @property
    def client(self) -> OpenAIEmbeddings:
        # Created lazily so commands that never embed don't need an API key.
        if self._client is None:
            api_key = require(get_settings().openai_api_key, "OPENAI_API_KEY")
            self._client = OpenAIEmbeddings(
                model=self.model, dimensions=self.dimensions, api_key=api_key
            )
        return self._client

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        keys = [EmbeddingCache.key(self.model, self.dimensions, t) for t in texts]
        cached = self.cache.get_many(keys)
        missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in cached}
        if missing:
            vectors = self.client.embed_documents(list(missing.values()))
            new = dict(zip(missing.keys(), vectors, strict=True))
            self.cache.put_many(new)
            cached.update(new)
        return [cached[k] for k in keys]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
