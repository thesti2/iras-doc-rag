"""AWS ingestion with fake S3 and Bedrock clients: no AWS account needed."""

import hashlib

import pytest

from iras_doc_rag.aws import ingest
from iras_doc_rag.aws.ingest import guide_metadata, index_bucket, sync_bucket
from iras_doc_rag.config import load_config
from iras_doc_rag.models import SourceDoc

GUIDE = SourceDoc("guide", "A guide", "https://x", None, "2026-03-09", "gst", is_latest=True)


class FakeS3:
    def __init__(self, stored: dict[str, bytes]):
        self.stored = dict(stored)

    def get_paginator(self, _):
        return self

    def paginate(self, **_):
        objects = [
            {"Key": k, "ETag": f'"{hashlib.md5(v).hexdigest()}"'} for k, v in self.stored.items()
        ]
        return [{"Contents": objects}] if objects else [{}]

    def put_object(self, Key, Body, **_):
        self.stored[Key] = Body

    def delete_object(self, Key, **_):
        del self.stored[Key]


class FakeBedrock:
    def __init__(self, *jobs: dict):
        self.jobs = list(jobs)

    def _next(self, **_):
        return {"ingestionJob": {"ingestionJobId": "1", **self.jobs.pop(0)}}

    start_ingestion_job = get_ingestion_job = _next


def test_metadata_has_typed_values_and_leaves_out_unknown_ones():
    fields = guide_metadata(GUIDE)["metadataAttributes"]
    assert fields["guide_id"]["value"] == {"type": "STRING", "stringValue": "guide"}
    assert fields["published_date"]["value"] == {"type": "NUMBER", "numberValue": 20260309}
    assert fields["is_latest"]["value"] == {"type": "STRING", "stringValue": "yes"}
    assert "edition" not in fields


def test_only_changed_files_are_uploaded_and_old_ones_removed():
    s3 = FakeS3({"guides/same": b"1", "guides/edited": b"old", "guides/gone": b"x"})
    files = {"guides/same": b"1", "guides/edited": b"new", "guides/added": b"2"}
    changed, removed = sync_bucket(s3, "bucket", files)
    assert changed == ["guides/edited", "guides/added"]
    assert removed == ["guides/gone"]
    assert s3.stored == files


def test_indexing_waits_until_complete(monkeypatch):
    monkeypatch.setattr(ingest, "POLL_SECONDS", 0)
    done = {"status": "COMPLETE", "statistics": {"numberOfNewDocumentsIndexed": 4}}
    bedrock = FakeBedrock({"status": "STARTING"}, {"status": "IN_PROGRESS"}, done)
    assert index_bucket(bedrock, "kb", "ds") == {"numberOfNewDocumentsIndexed": 4}


@pytest.mark.parametrize(
    "job",
    [
        {"status": "FAILED", "failureReasons": ["no access"]},
        {"status": "COMPLETE", "statistics": {"numberOfDocumentsFailed": 1}},
        # What AWS really sent when it rejected all four guides.
        {"status": "COMPLETE", "statistics": {}, "failureReasons": ["Invalid metadata"]},
    ],
)
def test_a_guide_that_was_not_indexed_is_an_error(job):
    with pytest.raises(RuntimeError, match="not all guides are in"):
        index_bucket(FakeBedrock(job), "kb", "ds")


def test_aws_config_needs_no_local_components():
    cfg = load_config("configs/aws_agentic.yaml")
    assert cfg.aws is not None and cfg.parser is None
    assert cfg.retriever.filters().latest_only
