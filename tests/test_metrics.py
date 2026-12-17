import math

from iras_doc_rag.eval.metrics import ndcg_at_k, recall_at_k, reciprocal_rank


def test_single_source_found_at_rank_2():
    retrieved = ["a", "b", "c"]
    relevant = [{"b"}]
    assert recall_at_k(retrieved, relevant, 5) == 1.0
    assert reciprocal_rank(retrieved, relevant, 5) == 0.5
    assert math.isclose(ndcg_at_k(retrieved, relevant, 5), 1 / math.log2(3))


def test_two_sources_one_found():
    retrieved = ["x", "a"]
    relevant = [{"a"}, {"b"}]
    assert recall_at_k(retrieved, relevant, 5) == 0.5
    assert reciprocal_rank(retrieved, relevant, 5) == 0.5


def test_duplicate_chunks_of_one_source_count_once_in_ndcg():
    relevant = [{"a1", "a2"}, {"b"}]
    # Two chunks for source A at ranks 1-2 must not score like finding both sources.
    assert ndcg_at_k(["a1", "a2"], relevant, 5) < ndcg_at_k(["a1", "b"], relevant, 5)
    assert ndcg_at_k(["a1", "b"], relevant, 5) == 1.0


def test_nothing_found_and_cutoff():
    assert recall_at_k(["x", "y", "a"], [{"a"}], 2) == 0.0
    assert reciprocal_rank(["x", "y", "a"], [{"a"}], 2) == 0.0
    assert ndcg_at_k([], [{"a"}], 5) == 0.0
