"""Ingestion on AWS: upload the guides to S3, then let the knowledge base index them.

AWS does the parsing, chunking and embedding, so there is nothing to configure here. Each PDF
gets a small metadata file next to it, with the same fields our own chunks carry; searches
filter on them.
"""

import hashlib
import json
import time
from typing import Any

from iras_doc_rag.aws.clients import aws_client, aws_setting
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.models import SourceDoc
from iras_doc_rag.sources import load_sources

PREFIX = "guides/"
POLL_SECONDS = 10
MAX_WAIT_SECONDS = 60 * 60


def date_number(date: str) -> int:
    """ "2026-03-09" -> 20260309. Filters can compare numbers (from/to a date), not text."""
    return int(date.replace("-", ""))


def yes_no(value: bool) -> str:
    """Managed knowledge bases only take text and numbers, not true/false."""
    return "yes" if value else "no"


def guide_metadata(source: SourceDoc) -> dict:
    """The content of `<guide>.pdf.metadata.json`. Unknown values are left out."""
    # (value, add it to the embedded text?) The title and edition help a search find the guide.
    fields: dict[str, tuple[Any, bool]] = {
        "guide_id": (source.id, False),
        "title": (source.title, True),
        "edition": (source.edition, True),
        "published_date": (
            date_number(source.published_date) if source.published_date else None,
            False,
        ),
        "tax_type": (source.tax_type, False),
        "is_latest": (yes_no(source.is_latest), False),
    }
    return {
        "metadataAttributes": {
            name: {"value": _typed(value), "includeForEmbedding": embed}
            for name, (value, embed) in fields.items()
            if value is not None
        }
    }


def _typed(value: str | int) -> dict:
    if isinstance(value, int):
        return {"type": "NUMBER", "numberValue": value}
    return {"type": "STRING", "stringValue": value}


def guide_files(sources: list[SourceDoc]) -> dict[str, bytes]:
    """Everything that should be in the bucket: file name -> content."""
    files = {}
    for source in sources:
        if not source.raw_path.exists():
            raise FileNotFoundError(
                f"{source.raw_path} is missing. Run scripts/download_sources.py first."
            )
        key = f"{PREFIX}{source.id}.pdf"
        files[key] = source.raw_path.read_bytes()
        files[f"{key}.metadata.json"] = json.dumps(guide_metadata(source), indent=1).encode()
    return files


def sync_bucket(s3: Any, bucket: str, files: dict[str, bytes]) -> tuple[list[str], list[str]]:
    """Make the bucket match `files`. Returns the names uploaded and removed."""
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX)
    # For files uploaded in one piece, S3's ETag is the MD5 of the content.
    stored = {o["Key"]: o["ETag"].strip('"') for page in pages for o in page.get("Contents", [])}

    changed = [k for k, body in files.items() if stored.get(k) != hashlib.md5(body).hexdigest()]
    for key in changed:
        kind = "application/pdf" if key.endswith(".pdf") else "application/json"
        s3.put_object(Bucket=bucket, Key=key, Body=files[key], ContentType=kind)
    removed = [key for key in stored if key not in files]
    for key in removed:
        s3.delete_object(Bucket=bucket, Key=key)
    return changed, removed


def index_bucket(bedrock: Any, knowledge_base_id: str, data_source_id: str) -> dict:
    """Let the knowledge base read the bucket, wait until it is done, return its counts."""
    ids = {"knowledgeBaseId": knowledge_base_id, "dataSourceId": data_source_id}
    job = bedrock.start_ingestion_job(**ids)["ingestionJob"]
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while job["status"] in ("STARTING", "IN_PROGRESS", "STOPPING"):
        if time.monotonic() > deadline:
            raise TimeoutError(f"Indexing is still running after {MAX_WAIT_SECONDS // 60} minutes")
        time.sleep(POLL_SECONDS)
        job = bedrock.get_ingestion_job(**ids, ingestionJobId=job["ingestionJobId"])["ingestionJob"]

    counts = job.get("statistics", {})
    not_indexed = counts.get("numberOfDocumentsFailed", 0) + counts.get(
        "numberOfDocumentsSkipped", 0
    )
    # Check the reasons too: AWS can report COMPLETE and 0 failed while it rejected every guide
    # (seen with a metadata value of the wrong type).
    reasons = job.get("failureReasons", [])
    if job["status"] != "COMPLETE" or not_indexed or reasons:
        why = "; ".join(reasons) or "see the CloudWatch ingestion log"
        raise RuntimeError(f"Indexing ended as {job['status']}, but not all guides are in: {why}")
    return counts


def ingest_aws(cfg: PipelineConfig) -> dict:
    files = guide_files(load_sources(cfg.path(cfg.sources)))
    changed, removed = sync_bucket(aws_client("s3"), aws_setting("aws_bucket"), files)
    print(f"Uploaded {len(changed)} of {len(files)} files, removed {len(removed)}.")
    print("Indexing (AWS parses, chunks and embeds the guides)...")
    started = time.monotonic()
    counts = index_bucket(
        aws_client("bedrock-agent"),
        aws_setting("aws_knowledge_base_id"),
        aws_setting("aws_data_source_id"),
    )
    print(f"Indexed in {time.monotonic() - started:.0f} s: {json.dumps(counts)}")
    return counts
