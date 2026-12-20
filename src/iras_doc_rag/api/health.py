"""Checks that the services a config needs can be reached."""

import httpx
import psycopg

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.settings import get_settings

TIMEOUT_SECONDS = 3


def check_health(cfg: PipelineConfig) -> dict[str, bool]:
    if cfg.aws:
        return {"knowledge_base": _knowledge_base_ok()}
    if cfg.azure:
        return {"knowledge_base": _azure_knowledge_base_ok()}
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


def _knowledge_base_ok() -> bool:
    from botocore.exceptions import BotoCoreError, ClientError

    from iras_doc_rag.aws.clients import aws_client, aws_setting

    try:
        reply = aws_client("bedrock-agent").get_knowledge_base(
            knowledgeBaseId=aws_setting("aws_knowledge_base_id")
        )
    except BotoCoreError, ClientError, RuntimeError:  # RuntimeError: id not set
        return False
    return reply["knowledgeBase"]["status"] == "ACTIVE"


def _azure_knowledge_base_ok() -> bool:
    from azure.core.exceptions import AzureError

    from iras_doc_rag.azure.clients import index_client
    from iras_doc_rag.azure.definitions import KNOWLEDGE_BASE

    try:
        index_client().get_knowledge_base(KNOWLEDGE_BASE)
    except AzureError, RuntimeError:  # RuntimeError: address not set
        return False
    return True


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
