"""Checks that the services a config needs can be reached."""

import httpx
import psycopg

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.settings import get_settings

TIMEOUT_SECONDS = 3


def check_health(cfg: PipelineConfig) -> dict[str, bool]:
    settings = get_settings()
    checks = {"database": _database_ok(settings.database_url)}
    if cfg.reranker.name == "bge":
        checks["reranker"] = _responds(settings.reranker_url.rstrip("/") + "/health")
    if cfg.llm.provider == "ollama":
        checks["llm"] = _responds(settings.ollama_base_url.removesuffix("/v1") + "/api/version")
    if cfg.embedder.name == "openai":
        # Only that a key is set: a real call would cost money on every health check.
        key = settings.openai_api_key
        checks["embeddings_key"] = bool(key and key.get_secret_value())
    return checks


def _responds(url: str) -> bool:
    try:
        return httpx.get(url, timeout=TIMEOUT_SECONDS).is_success
    except httpx.HTTPError:
        return False


def _database_ok(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=TIMEOUT_SECONDS) as conn:
            conn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False
