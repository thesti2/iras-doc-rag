"""Chat model factory.

Ollama, OpenAI and OpenRouter all speak the OpenAI chat API, so one client class
(ChatOpenAI) covers all three; only the endpoint and key differ.

Context window for Ollama: its OpenAI-compatible API cannot set the window per request,
so every load uses the default from the Ollama app (e.g. 64k), which reserves GPU memory
the prompts never use. Ollama's documented fix is a model variant with `num_ctx` built
in. `ollama_model()` creates one when a config sets `num_ctx` (e.g.
"qwen3.5:9b-q4_K_M-ctx8192"); it reuses the same weights, so it takes no extra disk space.
"""

import httpx
from langchain_openai import ChatOpenAI

from iras_doc_rag.config import LLMConfig
from iras_doc_rag.settings import get_settings, require

# Local models can be slow (long prompts, CPU offload), so allow long requests.
LOCAL_TIMEOUT_SECONDS = 1800


def ollama_model(cfg: LLMConfig) -> str:
    """The model name to request: the configured model, or its `num_ctx` variant."""
    if cfg.provider != "ollama" or cfg.num_ctx is None:
        return cfg.model
    name = f"{cfg.model}-ctx{cfg.num_ctx}"
    api = get_settings().ollama_base_url.removesuffix("/v1") + "/api"
    with httpx.Client(timeout=120) as client:
        if client.post(f"{api}/show", json={"model": name}).status_code == 200:
            return name  # already created
        response = client.post(
            f"{api}/create",
            json={
                "model": name,
                "from": cfg.model,
                "parameters": {"num_ctx": cfg.num_ctx},
                "stream": False,
            },
        )
        response.raise_for_status()
    return name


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
    kwargs: dict = {"model": ollama_model(cfg), "api_key": api_key, "base_url": base_url}
    # Only send optional settings when the config sets them: some models reject them.
    if cfg.temperature is not None:
        kwargs["temperature"] = cfg.temperature
    if cfg.reasoning_effort is not None:
        kwargs["reasoning_effort"] = cfg.reasoning_effort
    if cfg.max_tokens is not None:
        kwargs["max_tokens"] = cfg.max_tokens
    if cfg.provider == "ollama":
        kwargs["timeout"] = LOCAL_TIMEOUT_SECONDS
    return ChatOpenAI(**kwargs)
