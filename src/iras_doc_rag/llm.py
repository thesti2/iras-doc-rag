"""Chat model factory.

Ollama, OpenAI and OpenRouter all speak the OpenAI chat API, so one client class
(ChatOpenAI) covers all three; only the endpoint and key differ.
"""

from langchain_openai import ChatOpenAI

from iras_doc_rag.config import LLMConfig
from iras_doc_rag.settings import get_settings, require

# Local models can be slow (long prompts, CPU offload), so allow long requests.
LOCAL_TIMEOUT_SECONDS = 1800


def endpoint(cfg: LLMConfig) -> tuple[str, str | None]:
    """(api_key, base_url) for the configured provider. base_url None = OpenAI itself."""
    settings = get_settings()
    if cfg.provider == "ollama":
        return "ollama", settings.ollama_base_url  # Ollama ignores the key, but one is required
    if cfg.provider == "openrouter":
        return require(settings.openrouter_api_key, "OPENROUTER_API_KEY"), (
            settings.openrouter_base_url
        )
    return require(settings.openai_api_key, "OPENAI_API_KEY"), None


def build_chat_model(cfg: LLMConfig) -> ChatOpenAI:
    api_key, base_url = endpoint(cfg)
    kwargs: dict = {"model": cfg.model, "api_key": api_key, "base_url": base_url}
    # Only send optional settings when the config sets them: some models reject them.
    if cfg.temperature is not None:
        kwargs["temperature"] = cfg.temperature
    if cfg.reasoning_effort is not None:
        kwargs["reasoning_effort"] = cfg.reasoning_effort
    if cfg.provider == "ollama":
        kwargs["timeout"] = LOCAL_TIMEOUT_SECONDS
    return ChatOpenAI(**kwargs)
