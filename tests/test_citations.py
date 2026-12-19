from iras_doc_rag.eval.answer_eval import citation_evaluator, scope_evaluator
from iras_doc_rag.models import SearchHit, SourceDoc, chunk_for
from iras_doc_rag.rag import citations_from_markers, is_not_found

SOURCE = SourceDoc("guide_a", "Guide A", "u", None, None, "gst", True)
HITS = [SearchHit(chunk_for(SOURCE, f"text {p}", p, p, i), 0.9) for i, p in enumerate([4, 7, 9])]


def test_markers_map_to_hit_pages_in_order_of_use():
    cites = citations_from_markers("Fact one [2]. Fact two [1, 2]. Bad marker [9].", HITS)
    assert [(c.marker, c.page_start) for c in cites] == [(2, 7), (1, 4)]


def test_citation_precision_and_recall():
    ref = {"type": "simple", "sources": [{"guide": "guide_a", "page": 7}]}
    out = {"citations": [{"guide": "guide_a", "page_start": 7, "page_end": 7},
                         {"guide": "guide_a", "page_start": 4, "page_end": 4}]}  # fmt: skip
    scores = {r["key"]: r["score"] for r in citation_evaluator({}, out, ref)["results"]}
    assert scores == {"citation_precision": 0.5, "citation_recall": 1.0}


def test_out_of_scope_needs_not_found():
    ref = {"type": "out_of_scope", "sources": []}
    assert scope_evaluator({}, {"answer": "Not found in the guides."}, ref)["score"] == 1
    assert scope_evaluator({}, {"answer": "It is 10% [1]."}, ref)["score"] == 0
    assert citation_evaluator({}, {"citations": []}, ref) == {"results": []}


def test_only_an_answer_starting_with_not_found_is_a_refusal():
    assert is_not_found("Not found in the guides.")
    assert is_not_found("  not found in the guides")
    assert not is_not_found(
        "The threshold is not found in the guides, but the date is 1 Apr 2028 [2]."
    )


def test_citation_label_names_the_edition_and_flags_superseded_ones():
    from iras_doc_rag.models import Citation

    old = Citation("g_v1", "InvoiceNow guide", 12, 12, "5 Requirement", 1, "First Edition", False)
    new = Citation("g", "InvoiceNow guide", 12, 12, "5 Requirement", 2, "Second Edition", True)
    assert old.label() == "InvoiceNow guide (First Edition, superseded), 5 Requirement, p. 12"
    assert new.label() == "InvoiceNow guide (Second Edition), 5 Requirement, p. 12"
    assert Citation("t", "Tourist guide", 7, 7).label() == "Tourist guide, p. 7"
