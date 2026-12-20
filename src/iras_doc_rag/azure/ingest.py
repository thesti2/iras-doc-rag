"""Ingestion on Azure: upload the guides to Blob Storage, then let the search service index them.

Azure parses, chunks and embeds. Each PDF carries our metadata (guide id, dates, is_latest, ...),
which Azure copies to every chunk.
"""

import hashlib
import time
from collections.abc import Callable
from urllib.parse import unquote

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient, SearchIndexerClient
from azure.search.documents.indexes.models import (
    IndexerExecutionResult,
    SearchIndexerError,
    SearchIndexerWarning,
)
from azure.storage.blob import ContainerClient, ContentSettings

from iras_doc_rag.azure import definitions
from iras_doc_rag.azure.clients import (
    AzureError,
    azure_setting,
    foundry_url,
    guides_container,
    index_client,
    indexer_client,
    search_client,
)
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.models import SourceDoc
from iras_doc_rag.sources import load_sources

POLL_SECONDS = 10
MAX_WAIT_SECONDS = 60 * 60
# New chunks can be searched a few seconds after the indexer says it is done.
COUNT_TRIES = 12
COUNT_WAIT_SECONDS = 5


def guide_metadata(source: SourceDoc) -> dict[str, str]:
    """Blob metadata is text only, and Azure warns about fields that are missing or empty."""
    fields = {
        "guide_id": source.id,
        "title": source.title,
        "edition": source.edition or "not stated",
        "published_date": source.published_date,
        "tax_type": source.tax_type,
        "is_latest": "yes" if source.is_latest else "no",
    }
    # A guide without a date stops the ingestion: any made-up date would match some date filter.
    return {name: value for name, value in fields.items() if value is not None}


def upload_guides(
    container: ContainerClient, sources: list[SourceDoc]
) -> tuple[list[str], list[str]]:
    """Make the container match the guides. Returns the guide ids uploaded and removed.

    Unchanged files are skipped, because Azure reads (and bills) every file that is uploaded.
    """
    stored = {blob.name: blob for blob in container.list_blobs(include=["metadata"])}
    changed = []
    for source in sources:
        if not source.raw_path.exists():
            raise FileNotFoundError(
                f"{source.raw_path} is missing. Run scripts/download_sources.py first."
            )
        name, content = f"{source.id}.pdf", source.raw_path.read_bytes()
        digest, metadata = hashlib.md5(content).digest(), guide_metadata(source)
        old = stored.pop(name, None)
        if old and old.content_settings.content_md5 == digest and old.metadata == metadata:
            continue
        settings = ContentSettings(content_type="application/pdf", content_md5=bytearray(digest))
        container.upload_blob(
            name, content, overwrite=True, metadata=metadata, content_settings=settings
        )
        changed.append(source.id)
    for name in stored:  # what is left is no longer in sources.yaml
        container.delete_blob(name)
    return changed, [name.removesuffix(".pdf") for name in stored]


def create_definitions(
    cfg: PipelineConfig, indexes: SearchIndexClient, indexers: SearchIndexerClient
) -> None:
    """Create or update everything inside the search service. Running it again changes nothing."""
    foundry = foundry_url()
    embedding = azure_setting("azure_embedding_deployment")
    chat = azure_setting("azure_chat_deployment")

    indexes.create_or_update_index(definitions.index(foundry, embedding))
    indexers.create_or_update_data_source_connection(
        definitions.data_source(azure_setting("azure_storage_account_id"))
    )
    indexers.create_or_update_skillset(
        definitions.skillset(foundry, embedding, cfg.azure.chunk_tokens)
    )
    indexes.create_or_update_knowledge_source(definitions.knowledge_source())
    indexes.create_or_update_knowledge_base(
        definitions.knowledge_base(foundry, chat, cfg.azure.reasoning_effort)
    )


def is_up_to_date(container: ContainerClient, indexers: SearchIndexerClient) -> bool:
    """True if a run without problems started after the newest file was uploaded.

    Azure would skip most unchanged files by itself, but it reads (and bills) the newest again.
    """
    last = _last_run(indexers)
    if last is None or last.status != "success" or last.errors or last.warnings:
        return False
    return all(blob.last_modified < last.start_time for blob in container.list_blobs())


def run_indexer(indexers: SearchIndexerClient) -> int:
    """Index new and changed files and wait until it is done. Returns the number of files read."""
    last = _last_run(indexers)
    before = last.start_time if last else None  # to tell that run from ours
    indexers.create_or_update_indexer(definitions.indexer())  # a new indexer starts by itself
    try:
        indexers.run_indexer(definitions.INDEXER)
    except ResourceExistsError:
        pass  # it is already running

    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while True:
        result = indexers.get_indexer_status(definitions.INDEXER).last_result
        if result and result.start_time != before and result.status != "inProgress":
            break
        if time.monotonic() > deadline:
            raise TimeoutError(f"Indexing is still running after {MAX_WAIT_SECONDS // 60} minutes")
        time.sleep(POLL_SECONDS)

    # Warnings count too: a file can be reported as a success with nothing usable read from it.
    problems = [f"{_file(i)}: {i.details or i.error_message}" for i in result.errors or []]
    problems += [f"{_file(i)}: {i.details or i.message}" for i in result.warnings or []]
    if result.status != "success" or problems:
        why = "; ".join(problems) or result.error_message or "no reason given"
        raise AzureError(f"Not all guides were indexed properly: {why}")
    return result.item_count


def _file(problem: SearchIndexerError | SearchIndexerWarning) -> str:
    """The file a problem is about. Azure's key is the file's address, percent-encoded."""
    return unquote(problem.key or "").rsplit("/", 1)[-1] or "indexer"


def _last_run(indexers: SearchIndexerClient) -> IndexerExecutionResult | None:
    try:
        return indexers.get_indexer_status(definitions.INDEXER).last_result
    except ResourceNotFoundError:  # the indexer doesn't exist yet
        return None


def remove_guide(index: SearchClient, guide_id: str) -> None:
    """Delete the chunks of a guide. The indexer doesn't notice that a file is gone."""
    found = index.search("*", filter=f"guide_id eq '{guide_id}'", select=["chunk_id"])
    keys = [{"chunk_id": chunk["chunk_id"]} for chunk in found]
    if keys:
        index.delete_documents(keys)


def chunks_per_guide(index: SearchClient) -> dict[str, int]:
    facets = index.search("*", facets=["guide_id,count:1000"], top=0).get_facets() or {}
    return {f["value"]: f["count"] for f in facets.get("guide_id", [])}


def check_all_indexed(count: Callable[[], dict[str, int]], guide_ids: list[str]) -> dict[str, int]:
    """Every guide must have chunks, whatever the indexer reported."""
    for _ in range(COUNT_TRIES):
        counts = count()
        missing = [guide for guide in guide_ids if not counts.get(guide)]
        if not missing:
            return counts
        time.sleep(COUNT_WAIT_SECONDS)
    raise AzureError(f"The index has no chunks for: {', '.join(missing)}")


def ingest_azure(cfg: PipelineConfig) -> dict[str, int]:
    sources = load_sources(cfg.path(cfg.sources))
    container = guides_container()
    changed, removed = upload_guides(container, sources)
    print(f"Uploaded {len(changed)} of {len(sources)} guides, removed {len(removed)}.")

    indexers, index = indexer_client(), search_client(definitions.INDEX)
    create_definitions(cfg, index_client(), indexers)
    if is_up_to_date(container, indexers):
        print("No new or changed guides to index.")
    else:
        print("Indexing (Azure parses, chunks and embeds new and changed guides)...")
        started = time.monotonic()
        read = run_indexer(indexers)
        print(f"Read {read} guides in {time.monotonic() - started:.0f} s.")
    for guide_id in removed:
        remove_guide(index, guide_id)

    counts = check_all_indexed(lambda: chunks_per_guide(index), [s.id for s in sources])
    for guide_id, chunks in sorted(counts.items()):
        print(f"  {chunks:4d} chunks  {guide_id}")
    return counts
