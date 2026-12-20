"""Pipeline configuration: one YAML file describes one complete pipeline setup.

Each component block has a `name` (which implementation to use, see `registry.py`)
plus any extra keys, which are passed straight to that implementation's constructor.

A config can start from another with `base: configs/other.yaml` and list only what
differs; blocks are merged key by key (the child's values win).
"""

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from iras_doc_rag.models import SearchFilter
from iras_doc_rag.settings import ROOT_DIR


class ComponentConfig(BaseModel):
    """`name` picks the implementation; every other key becomes a constructor argument."""

    model_config = ConfigDict(extra="allow")
    name: str

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class RetrieverConfig(BaseModel):
    # dense: embeddings only; bm25: keywords only; hybrid: both, fused with RRF
    mode: Literal["dense", "bm25", "hybrid"] = "dense"
    candidates: int = 30  # hits passed to the reranker
    top_k: int = 5  # hits kept after reranking (what the answer model sees)
    fetch_k: int = 50  # hybrid only: hits taken from each search before fusing
    rrf_k: int = 60  # RRF damping constant (see retrieval/fusion.py)
    # False: the reranker's order replaces the search order. True: both orders are combined
    # with RRF, so one bad reranker score can't drop a chunk the search ranked high.
    fuse_reranker: bool = False
    # Metadata filter, applied to dense and BM25 search alike (unset = no filter).
    latest_only: bool = True
    source_ids: list[str] = []
    tax_types: list[str] = []
    published_from: str | None = None  # "YYYY-MM-DD", inclusive
    published_to: str | None = None

    def filters(self) -> SearchFilter:
        return SearchFilter(
            latest_only=self.latest_only,
            source_ids=tuple(self.source_ids),
            tax_types=tuple(self.tax_types),
            published_from=self.published_from,
            published_to=self.published_to,
        )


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


class AgentConfig(BaseModel):
    """Limits for the LangGraph agent (agent/graph.py). Each one keeps a loop finite."""

    max_parts: int = 3  # sub-questions a question may be split into
    max_searches: int = 2  # search rounds: the first one plus retries with a new query
    max_drafts: int = 2  # answers written before giving up with "not found"
    max_sources: int = 8  # chunks shown to the answer model, relevant ones first


class AWSConfig(BaseModel):
    """Answer with Amazon Bedrock instead of our own components (aws/pipeline.py)."""

    max_iterations: int = 5  # rounds of planning and searching per question


class AzureConfig(BaseModel):
    """Answer with Azure AI Search and Microsoft Foundry instead (azure/pipeline.py)."""

    # low: plan and search once. medium: also judge the results, and search once more if needed.
    reasoning_effort: Literal["low", "medium"] = "medium"
    chunk_tokens: int = 500  # longest chunk; Azure's default
    max_runtime_seconds: int = 180  # per question; Azure Functions cuts a request off at 230

    # Our own fixes for gaps found in the evals. Off by default, so azure_agentic measures Azure as
    # it comes; configs/azure_fixes.yaml turns them on.
    # Azure sometimes answers without citing anything. Asked again, it nearly always cites.
    ask_again_without_sources: bool = False
    # Prompt Shields let 14 of our 16 sample attacks through: run api/sanitizer.py first.
    own_attack_check: bool = False
    # Azure takes amounts, dates and invoice numbers for phone numbers: use api/pii.py instead.
    own_phone_pattern: bool = False


# Blocks our own pipeline needs. With an `aws` or `azure` block, the cloud does this work.
LOCAL_BLOCKS = ("parser", "chunker", "embedder", "store", "llm")


class PipelineConfig(BaseModel):
    name: str  # names the eval results folder and LangSmith experiments
    # Stored chunks to use. Defaults to `name`; set it to reuse another config's index
    # when only retrieval settings differ (same parser, chunker and contextualizer).
    index_name: str | None = None
    sources: str = "data/sources.yaml"
    parser: ComponentConfig | None = None
    chunker: ComponentConfig | None = None
    contextualizer: ComponentConfig = ComponentConfig(name="none")
    embedder: ComponentConfig | None = None
    store: ComponentConfig | None = None
    retriever: RetrieverConfig = RetrieverConfig()
    reranker: ComponentConfig = ComponentConfig(name="none")
    llm: LLMConfig | None = None
    # Present = answer with the LangGraph agent; absent = one retrieve-then-answer step.
    agent: AgentConfig | None = None
    # Present = AWS parses, indexes, searches and answers; the local blocks are not used.
    aws: AWSConfig | None = None
    # The same with Azure. Set at most one of the two.
    azure: AzureConfig | None = None
    eval: EvalConfig

    @model_validator(mode="after")
    def _one_complete_pipeline(self) -> PipelineConfig:
        if self.aws and self.azure:
            raise ValueError(f"config '{self.name}' has both an aws and an azure block")
        missing = [name for name in LOCAL_BLOCKS if getattr(self, name) is None]
        if not (self.aws or self.azure) and missing:
            raise ValueError(f"config '{self.name}' is missing: {', '.join(missing)}")
        return self

    @property
    def index(self) -> str:
        return self.index_name or self.name

    def path(self, relative: str) -> Path:
        """Resolve a path from the config relative to the repository root."""
        return ROOT_DIR / relative


def load_config(path: str | Path) -> PipelineConfig:
    return PipelineConfig.model_validate(_read_yaml(path))


def _read_yaml(path: str | Path) -> dict:
    """Read a config file, merged over its `base:` config (if any)."""
    path = Path(path)
    if not path.is_absolute() and not path.exists():
        path = ROOT_DIR / path
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    base = data.pop("base", None)
    return _merge(_read_yaml(base), data) if base else data


def _merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged
