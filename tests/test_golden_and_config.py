import pytest

from iras_doc_rag.config import ComponentConfig, load_config
from iras_doc_rag.eval.golden import load_golden_set
from iras_doc_rag.registry import build
from iras_doc_rag.settings import ROOT_DIR
from iras_doc_rag.sources import load_sources


def test_baseline_config_loads():
    cfg = load_config("configs/baseline.yaml")
    assert cfg.parser.name == "pypdf"
    assert cfg.chunker.params == {"chunk_size": 1000, "chunk_overlap": 150}


def test_golden_set_is_valid_and_covers_all_types():
    known = {s.id for s in load_sources(ROOT_DIR / "data" / "sources.yaml")}
    items = load_golden_set(ROOT_DIR / "src/iras_doc_rag/eval/golden_set.yaml", known)
    assert 10 <= len(items) <= 15
    assert {i.type for i in items} == {"simple", "table", "multi_hop", "pronoun", "out_of_scope"}
    assert all(len(i.sources) >= 2 for i in items if i.type == "multi_hop")
    assert all(i.history for i in items if i.type == "pronoun")


def test_registry_builds_component_and_rejects_unknown():
    chunker = build("chunker", ComponentConfig(name="recursive", chunk_size=500))
    assert chunker.splitter._chunk_size == 500
    with pytest.raises(ValueError, match="Available: recursive"):
        build("chunker", ComponentConfig(name="nope"))
