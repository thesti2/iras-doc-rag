"""Azure ingestion with fake storage and search clients: no Azure account needed."""

import hashlib
from types import SimpleNamespace as Obj

import pytest

pytest.importorskip("azure.search.documents")  # the optional `azure` packages

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

from iras_doc_rag.azure import definitions, ingest
from iras_doc_rag.azure.clients import AzureError
from iras_doc_rag.azure.filters import to_azure_filter
from iras_doc_rag.config import PipelineConfig, load_config
from iras_doc_rag.models import SearchFilter, SourceDoc


def guide(id: str, **changes) -> SourceDoc:
    fields = dict(title="A guide", url="https://x", edition=None, published_date="2026-03-09")
    return SourceDoc(id, **(fields | dict(tax_type="gst", is_latest=True) | changes))


class FakeContainer:
    def __init__(self):
        self.blobs: dict[str, Obj] = {}

    def list_blobs(self, include):
        assert include == ["metadata"]
        return list(self.blobs.values())

    def upload_blob(self, name, content, overwrite, metadata, content_settings):
        assert content_settings.content_md5 == hashlib.md5(content).digest()
        self.blobs[name] = Obj(name=name, metadata=metadata, content_settings=content_settings)

    def delete_blob(self, name):
        del self.blobs[name]


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr("iras_doc_rag.models.DATA_DIR", tmp_path)
    (tmp_path / "raw").mkdir()
    for name in ("a", "b"):
        (tmp_path / "raw" / f"{name}.pdf").write_bytes(name.encode())
    return tmp_path / "raw"


def test_metadata_is_text_and_never_empty():
    assert ingest.guide_metadata(guide("a")) == {
        "guide_id": "a",
        "title": "A guide",
        "edition": "not stated",
        "published_date": "2026-03-09",
        "tax_type": "gst",
        "is_latest": "yes",
    }


def test_only_changed_guides_are_uploaded_and_old_ones_removed(raw):
    container = FakeContainer()
    both = [guide("a"), guide("b")]
    assert ingest.upload_guides(container, both) == (["a", "b"], [])
    assert ingest.upload_guides(container, both) == ([], [])
    (raw / "b.pdf").write_bytes(b"new content")
    assert ingest.upload_guides(container, both) == (["b"], [])
    # New metadata must reach the index too, e.g. when an edition is superseded.
    assert ingest.upload_guides(container, [guide("a", is_latest=False)]) == (["a"], ["b"])


class FakeIndexers:
    """Plays back indexer runs: the last result before ours, then one per status request."""

    def __init__(self, *results, exists=True, running=False):
        self.results, self.exists, self.running = list(results), exists, running

    def create_or_update_indexer(self, _):
        self.exists = True

    def run_indexer(self, _):
        if self.running:
            raise ResourceExistsError("already running")

    def get_indexer_status(self, _):
        if not self.exists:
            raise ResourceNotFoundError("no such indexer")
        return Obj(last_result=self.results.pop(0))


def run(start, status="success", errors=(), warnings=(), items=4):
    return Obj(
        start_time=start, status=status, errors=errors, warnings=warnings,
        item_count=items, error_message=None,
    )  # fmt: skip


def problem(**text) -> Obj:
    return Obj(key="localId=https%3a%2f%2fx%2fguides%2fa.pdf", details=None, **text)


def test_a_problem_names_the_file():
    warned = run(2, warnings=[problem(message="nothing found")])
    with pytest.raises(AzureError, match=r"properly: a\.pdf: nothing found"):
        ingest.run_indexer(FakeIndexers(run(1), warned))


def test_indexing_waits_for_our_own_run(monkeypatch):
    monkeypatch.setattr(ingest, "POLL_SECONDS", 0)
    # The old result is still shown for a moment after a new run was started.
    indexers = FakeIndexers(run(1), run(1), run(2, "inProgress"), run(2, items=3))
    assert ingest.run_indexer(indexers) == 3


def test_the_first_run_may_have_started_by_itself():
    assert ingest.run_indexer(FakeIndexers(run(1), exists=False, running=True)) == 4


@pytest.mark.parametrize(
    "result",
    [
        run(2, "transientFailure"),
        run(2, errors=[problem(error_message="unreadable")]),
        run(2, warnings=[problem(message="nothing found")]),
    ],
)
def test_an_error_or_a_warning_stops_the_ingestion(result):
    with pytest.raises(AzureError, match="Not all guides were indexed properly"):
        ingest.run_indexer(FakeIndexers(run(1), result))


@pytest.mark.parametrize(
    ("last_run", "expected"),
    [
        (run(5), True),
        (run(3), False),  # a file was uploaded after that run
        (run(5, "transientFailure"), False),
        (run(5, warnings=[problem(message="nothing found")]), False),
    ],
)
def test_indexing_is_skipped_only_after_a_clean_run_on_the_newest_files(last_run, expected):
    container = Obj(list_blobs=lambda: [Obj(last_modified=1), Obj(last_modified=4)])
    assert ingest.is_up_to_date(container, FakeIndexers(last_run)) is expected
    assert not ingest.is_up_to_date(container, FakeIndexers(exists=False))


def test_a_guide_without_chunks_is_an_error(monkeypatch):
    monkeypatch.setattr(ingest, "COUNT_WAIT_SECONDS", 0)
    counts = iter([{"a": 2}, {"a": 2, "b": 5}])
    assert ingest.check_all_indexed(lambda: next(counts), ["a", "b"]) == {"a": 2, "b": 5}
    with pytest.raises(AzureError, match="no chunks for: b"):
        ingest.check_all_indexed(lambda: {"a": 2}, ["a", "b"])


def test_every_field_that_is_filled_exists_in_the_index():
    fields = {f["name"] for f in definitions.index("https://f", "embed")["fields"]}
    [selector] = definitions.skillset("https://f", "embed", 500)["indexProjections"]["selectors"]
    assert {m["name"] for m in selector["mappings"]} == fields - {"chunk_id", "parent_id"}
    shown = definitions.knowledge_source()["searchIndexParameters"]["sourceDataFields"]
    assert {f["name"] for f in shown} <= fields


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (SearchFilter(latest_only=False), None),
        (SearchFilter(), "is_latest eq 'yes'"),
        (
            SearchFilter(source_ids=("a", "b"), tax_types=("gst",)),
            "is_latest eq 'yes' and (guide_id eq 'a' or guide_id eq 'b') and (tax_type eq 'gst')",
        ),
        (
            SearchFilter(False, published_from="2026-01-01", published_to="2026-12-31"),
            "published_date ge '2026-01-01' and published_date le '2026-12-31'",
        ),
        # A quote in a value can't end the text and add a condition of its own.
        (SearchFilter(False, tax_types=("x' or 1 eq 1",)), "(tax_type eq 'x'' or 1 eq 1')"),
    ],
)
def test_filters(filters, expected):
    assert to_azure_filter(filters) == expected


def test_the_config_needs_no_local_components_and_only_one_cloud():
    cfg = load_config("configs/azure_agentic.yaml")
    assert cfg.azure.reasoning_effort == "medium" and cfg.parser is None
    with pytest.raises(ValueError, match="both an aws and an azure block"):
        PipelineConfig.model_validate(cfg.model_dump() | {"aws": {}})
