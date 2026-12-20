"""Secrets and connection settings, read from environment variables or `.env`.

Nothing secret is ever hard-coded: every key below comes from the environment.
See `.env.example` for the full list.
"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repository root (…/src/iras_doc_rag/settings.py -> three levels up).
ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    openai_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Ollama's OpenAI-compatible endpoint (no key needed).
    ollama_base_url: str = "http://localhost:11434/v1"
    reranker_url: str = "http://localhost:8080"  # BGE reranker container (docker-compose)
    cohere_api_key: SecretStr | None = None

    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "iras-doc-rag"
    langsmith_tracing: bool = True
    # Only needed outside the default US region, e.g. https://eu.api.smith.langchain.com
    langsmith_endpoint: str | None = None

    # API (iras-doc-rag serve). The config decides which pipeline answers.
    api_config: str = "configs/agent_rerank_fused.yaml"
    api_cache_ttl_seconds: int = 3600  # 0 turns the answer cache off
    api_cache_size: int = 500
    api_max_concurrent: int = 1  # a local model answers one question at a time
    api_max_wait_seconds: float = 60  # then the API replies "busy" (503)

    postgres_user: str = "postgres"
    postgres_password: SecretStr | None = None
    postgres_db: str = "iras_rag"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # The AWS pipeline (configs/aws_agentic.yaml). Values come from `terraform output` in
    # infra/aws/. Sign-in uses the AWS CLI login, so there is no key here.
    aws_region: str = "ap-southeast-1"
    aws_bucket: str = ""
    aws_knowledge_base_id: str = ""
    aws_data_source_id: str = ""
    aws_guardrail_id: str = ""
    aws_guardrail_version: str = ""

    # The Azure pipeline (configs/azure_agentic.yaml). scripts/azure_env.py copies the values from
    # `terraform output` in infra/azure/. Sign-in uses the Azure CLI login, so no key here either.
    azure_storage_url: str = ""
    azure_storage_account_id: str = ""
    azure_search_endpoint: str = ""
    azure_foundry_endpoint: str = ""
    azure_chat_deployment: str = ""
    azure_embedding_deployment: str = ""

    @property
    def database_url(self) -> str:
        password = self.postgres_password.get_secret_value() if self.postgres_password else ""
        return (
            f"postgresql://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def configure_langsmith() -> bool:
    """Export LangSmith settings from .env so LangChain traces every LLM call.

    LangChain reads tracing settings from os.environ only, not from .env, so they are
    copied over here. Returns True when tracing is on.
    """
    settings = get_settings()
    if not settings.langsmith_api_key or not settings.langsmith_api_key.get_secret_value():
        return False
    os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key.get_secret_value())
    os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
    os.environ.setdefault("LANGSMITH_TRACING", str(settings.langsmith_tracing).lower())
    if settings.langsmith_endpoint:
        os.environ.setdefault("LANGSMITH_ENDPOINT", settings.langsmith_endpoint)
    return os.environ["LANGSMITH_TRACING"].lower() == "true"


def require(secret: SecretStr | None, env_name: str) -> str:
    """Return a secret's value, or fail with a clear message naming the missing variable."""
    if secret is None or not secret.get_secret_value():
        raise RuntimeError(f"{env_name} is not set. Add it to .env (see .env.example).")
    return secret.get_secret_value()
