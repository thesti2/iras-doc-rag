"""Connections to Azure. Sign-in comes from the Azure CLI login (or the Function's identity), so
there are no keys anywhere.
"""

from functools import lru_cache
from urllib.parse import urlsplit

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient, SearchIndexerClient
from azure.search.documents.knowledgebases import KnowledgeBaseRetrievalClient
from azure.storage.blob import ContainerClient
from openai import OpenAI

from iras_doc_rag.settings import get_settings

FOUNDRY_SCOPE = "https://cognitiveservices.azure.com/.default"


class AzureError(RuntimeError):
    """Azure refused or failed; the message says what and why."""


def azure_setting(name: str) -> str:
    """An Azure endpoint or name from the environment, or a clear message how to get it."""
    value = getattr(get_settings(), name)
    if not value:
        raise RuntimeError(f"{name.upper()} is not set. Run `uv run python scripts/azure_env.py`.")
    return value


@lru_cache  # shared, because it also keeps the sign-in tokens until they expire
def credential() -> TokenCredential:
    return DefaultAzureCredential()


def foundry_url() -> str:
    """The address the search service uses for Foundry: https://<name>.services.ai.azure.com"""
    name = urlsplit(azure_setting("azure_foundry_endpoint")).netloc.split(".")[0]
    return f"https://{name}.services.ai.azure.com"


def guides_container() -> ContainerClient:
    return ContainerClient(azure_setting("azure_storage_url"), "guides", credential=credential())


def index_client() -> SearchIndexClient:
    return SearchIndexClient(azure_setting("azure_search_endpoint"), credential())


def indexer_client() -> SearchIndexerClient:
    return SearchIndexerClient(azure_setting("azure_search_endpoint"), credential())


def search_client(index: str) -> SearchClient:
    return SearchClient(azure_setting("azure_search_endpoint"), index, credential())


def knowledge_base_client(knowledge_base: str) -> KnowledgeBaseRetrievalClient:
    return KnowledgeBaseRetrievalClient(
        azure_setting("azure_search_endpoint"),
        credential(),
        knowledge_base_name=knowledge_base,
        read_timeout=300,  # an agentic answer can take minutes
    )


def model_client() -> OpenAI:
    """The models in our Foundry resource, through the normal OpenAI client."""
    return OpenAI(
        base_url=azure_setting("azure_foundry_endpoint").rstrip("/") + "/openai/v1/",
        api_key=get_bearer_token_provider(credential(), FOUNDRY_SCOPE),
        max_retries=5,  # waits and tries again when we send too much
    )
