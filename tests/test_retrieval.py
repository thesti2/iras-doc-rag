import json

import httpx

from iras_doc_rag.config import load_config
from iras_doc_rag.models import SearchFilter, SearchHit, SourceDoc, chunk_for
from iras_doc_rag.retrieval.fusion import reciprocal_rank_fusion
from iras_doc_rag.retrieval.rerankers import TEIReranker
from iras_doc_rag.retrieval.retriever import Retriever
from iras_doc_rag.retrieval.stores.paradedb import filter_clause

SOURCE = SourceDoc("guide", "A guide", "https://example.com/a.pdf", None, "2026-01-01", "gst", True)


def hit(text: str, score: float = 0.0) -> SearchHit:
    return SearchHit(chunk=chunk_for(SOURCE, text, 1, 1, 0), score=score)


def test_rrf_prefers_chunks_ranked_well_by_both_searches():
    a, b, c = hit("a"), hit("b"), hit("c")
    dense = [a, b, c]  # b is second here...
    keyword = [b, c]  # ...and first here, so it wins overall
    fused = reciprocal_rank_fusion([dense, keyword], k=60)
    assert [h.chunk.text for h in fused] == ["b", "c", "a"]
    assert fused[0].score == 1 / 62 + 1 / 61


def test_rrf_limit_keeps_the_best():
    lists = [[hit(str(i)) for i in range(10)]]
    assert len(reciprocal_rank_fusion(lists, limit=3)) == 3


def test_filter_clause_builds_one_where_for_both_searches():
    filters = SearchFilter(
        latest_only=True,
        source_ids=("g1", "g2"),
        tax_types=("gst",),
        published_from="2025-01-01",
        published_to="2026-12-31",
    )
    where, params = filter_clause("docling_context", filters)
    assert where.as_string(None) == (
        "index_name = %s AND is_latest AND source_id = ANY(%s) AND tax_type = ANY(%s) "
        "AND published_date >= %s AND published_date <= %s"
    )
    assert params == ["docling_context", ["g1", "g2"], ["gst"], "2025-01-01", "2026-12-31"]


def test_filter_clause_with_everything_off_only_selects_the_index():
    where, params = filter_clause("baseline", SearchFilter(latest_only=False))
    assert where.as_string(None) == "index_name = %s"
    assert params == ["baseline"]


def test_config_base_is_merged_key_by_key():
    cfg = load_config("configs/hybrid_rerank_all_editions.yaml")
    assert cfg.name == "hybrid_rerank_all_editions"
    assert cfg.index == "docling_context"  # from hybrid.yaml
    assert cfg.retriever.mode == "hybrid"  # from hybrid.yaml
    assert cfg.retriever.latest_only is False  # its own override
    assert cfg.retriever.top_k == 5  # from docling_context.yaml
    assert cfg.reranker.name == "bge"  # from hybrid_rerank.yaml


def test_tei_reranker_reorders_and_keeps_top_k():
    def server(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["query"] == "what rate?" and len(body["texts"]) == 3
        return httpx.Response(200, json=[{"index": 2, "score": 0.9}, {"index": 0, "score": 0.4}])

    reranker = TEIReranker(url="http://reranker")
    reranker.client = httpx.Client(transport=httpx.MockTransport(server))
    hits = [hit("first"), hit("second"), hit("third")]
    ranked = reranker.rerank("what rate?", hits, top_k=2)
    assert [(h.chunk.text, h.score) for h in ranked] == [("third", 0.9), ("first", 0.4)]


class _Store:
    def bm25_search(self, index_name, query, limit, filters):
        return [hit(str(n)) for n in range(1, 11)]  # search order: 1, 2, ... 10


class _Reranker:
    """Agrees with the search, except that its second-best chunk lands just outside the top 5."""

    def rerank(self, query, hits, top_k):
        order = [hits[0], *hits[2:6], hits[1], *hits[6:]]  # 1, 3, 4, 5, 6, 2, 7, ...
        return order[:top_k]


def _top(fuse_reranker: bool) -> list[str]:
    retriever = Retriever(
        "i", _Store(), None, _Reranker(), mode="bm25", top_k=5, fuse_reranker=fuse_reranker
    )
    return [h.chunk.text for h in retriever.retrieve("q")]


def test_fused_reranking_keeps_a_chunk_the_reranker_alone_would_drop():
    assert _top(fuse_reranker=False) == ["1", "3", "4", "5", "6"]
    assert _top(fuse_reranker=True) == ["1", "3", "4", "2", "5"]


def test_fused_reranking_is_off_unless_a_config_turns_it_on():
    assert load_config("configs/agent.yaml").retriever.fuse_reranker is False
    fused = load_config("configs/agent_rerank_fused.yaml")
    assert fused.retriever.fuse_reranker is True
    assert (fused.retriever.mode, fused.reranker.name) == ("hybrid", "bge")
