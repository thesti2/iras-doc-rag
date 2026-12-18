"""Pipeline configuration: one YAML file describes one complete pipeline setup.

Each component block has a `name` (which implementation to use, see `registry.py`)
plus any extra keys, which are passed straight to that implementation's constructor.
"""

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from iras_doc_rag.settings import ROOT_DIR


class ComponentConfig(BaseModel):
    """`name` picks the implementation; every other key becomes a constructor argument."""

    model_config = ConfigDict(extra="allow")
    name: str

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class RetrieverConfig(BaseModel):
    mode: Literal["dense"] = "dense"
    candidates: int = 30
    top_k: int = 5
    latest_only: bool = True


class LLMConfig(BaseModel):
    provider: Literal["ollama", "openai", "openrouter"] = "ollama"
    model: str
    # None = use the model default (some models reject any other value).
    temperature: float | None = None
    # Thinking budget for reasoning models: "none" turns thinking off (much faster locally),
    # "low" / "medium" / "high" turn it on. None = the model's default.
    reasoning_effort: str | None = None
    # Ollama only: context window in tokens. None = Ollama's own default, which is set in
    # the Ollama app and can be far larger than needed (it costs GPU memory).
    num_ctx: int | None = None
    # Longest reply allowed, in tokens. None = the client's default (RAGAS uses 1024, too
    # short for the judge's claim-by-claim verdicts on a long answer).
    max_tokens: int | None = None


class EvalConfig(BaseModel):
    k: int = 5
    golden_set: str = "src/iras_doc_rag/eval/golden_set.yaml"
    langsmith_dataset: str = "iras-golden-set"
    judge: LLMConfig
    # Questions answered/judged at once. Keep 1 for local Ollama models: they handle one
    # request at a time, and queued requests can hit the client timeout.
    concurrency: int = 1
    judge_embedding_model: str = "text-embedding-3-small"


class PipelineConfig(BaseModel):
    name: str
    sources: str = "data/sources.yaml"
    parser: ComponentConfig
    chunker: ComponentConfig
    contextualizer: ComponentConfig = ComponentConfig(name="none")
    embedder: ComponentConfig
    store: ComponentConfig
    retriever: RetrieverConfig = RetrieverConfig()
    reranker: ComponentConfig = ComponentConfig(name="none")
    llm: LLMConfig
    eval: EvalConfig

    def path(self, relative: str) -> Path:
        """Resolve a path from the config relative to the repository root."""
        return ROOT_DIR / relative


def load_config(path: str | Path) -> PipelineConfig:
    path = Path(path)
    if not path.is_absolute() and not path.exists():
        path = ROOT_DIR / path
    with path.open(encoding="utf-8") as f:
        return PipelineConfig.model_validate(yaml.safe_load(f))
