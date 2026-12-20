"""The AWS pipeline with a made-up Bedrock reply: what is asked, cited and refused."""

import pytest

from iras_doc_rag.answers import NOT_FOUND
from iras_doc_rag.aws import pipeline
from iras_doc_rag.aws.agentic import AgenticReply
from iras_doc_rag.config import load_config
from iras_doc_rag.models import SearchFilter
from iras_doc_rag.rag import build_rag

GUIDE = "gst_tourist_refund_scheme_visitors"


def passage(text: str, page: float | None) -> dict:
    metadata = {"guide_id": GUIDE} | ({"_excerpt_page_number": page} if page else {})
    return {"content": {"text": text}, "metadata": metadata}


@pytest.fixture
def bedrock(monkeypatch):
    """Set `reply` and `supported` (texts the guides back up); read back `request`."""

    class State:
        reply = AgenticReply(
            answer="You must be 16.",
            citations=[{"startIndex": 0, "endIndex": 15, "references": [{"resultIndex": 1}]}],
            results=[passage("other", 3.0), passage("at least 16 years old", 6.0)],
            searches=2,
        )
        supported = {"You must be 16."}
        request: dict = {}

    state = State()

    def ask(_, request):
        state.request = request
        return state.reply

    def check(_client, _question, statement, _sources):
        return statement in state.supported, 3

    monkeypatch.setattr(pipeline, "aws_client", lambda name: name)
    monkeypatch.setattr(pipeline, "aws_setting", lambda name: name)
    monkeypatch.setattr(pipeline, "ask_bedrock", ask)
    monkeypatch.setattr(pipeline, "is_supported", check)
    return state


@pytest.fixture
def rag(bedrock):
    return build_rag(load_config("configs/aws_agentic.yaml"))


def test_the_answer_cites_guide_and_page(rag, bedrock):
    answer = rag.answer("Minimum age?")
    assert answer.text == "You must be 16. [2]" and answer.found and answer.grounded
    [citation] = answer.citations
    assert (citation.source_id, citation.page_start, citation.marker) == (GUIDE, 6, 2)


def test_history_and_filters_are_sent(rag, bedrock):
    history = [{"role": "user", "content": "Tell me about the refund scheme"}]
    rag.answer("How old must I be?", history, SearchFilter(source_ids=(GUIDE,)))
    texts = [m["content"]["text"] for m in bedrock.request["messages"]]
    assert texts == ["Tell me about the refund scheme", "How old must I be?" + pipeline.RULE]
    search = bedrock.request["retrievers"][0]["configuration"]["knowledgeBase"]
    assert search["retrievalOverrides"]["maxNumberOfResults"] == 5
    assert len(search["retrievalOverrides"]["filter"]["andAll"]) == 2


def test_an_answer_without_citations_is_not_found(rag, bedrock):
    bedrock.reply = AgenticReply(answer="The corporate tax rate is 17%.", results=[])
    answer = rag.answer("Corporate tax rate?")
    assert (answer.text, answer.found, answer.citations) == (NOT_FOUND, False, [])


def test_an_unsourced_figure_is_never_marked_as_grounded(rag, bedrock):
    bedrock.reply.answer = "You must be 16. The tax rate is 17%."
    answer = rag.answer("Minimum age?")
    assert answer.found and answer.grounded is False


def test_a_refusal_is_not_found_even_with_a_citation(rag, bedrock):
    bedrock.reply.answer = NOT_FOUND
    bedrock.supported = {NOT_FOUND[:15]}
    assert not rag.answer("Corporate tax rate?").found


def test_an_unsupported_answer_is_not_found(rag, bedrock):
    bedrock.supported = set()
    answer = rag.answer("Minimum age?")
    assert (answer.text, answer.found, answer.citations) == (NOT_FOUND, False, [])
    assert len(answer.hits) == 2  # kept, so the evals can tell search from answer problems


def test_a_partly_supported_answer_is_shown_but_not_marked_grounded(rag, bedrock):
    second = {"startIndex": 16, "endIndex": 27, "references": [{"resultIndex": 0}]}
    bedrock.reply = AgenticReply(
        "You must be 16. Or a pilot.", [*bedrock.reply.citations, second], bedrock.reply.results
    )
    answer = rag.answer("Minimum age?")
    assert answer.found and answer.grounded is False and len(answer.citations) == 2


def test_a_fact_found_in_a_passage_aws_did_not_cite_still_counts(rag, monkeypatch):
    def only_in_first_passage(_client, _question, _statement, sources):
        return "other" in sources, 3

    monkeypatch.setattr(pipeline, "is_supported", only_in_first_passage)
    answer = rag.answer("Minimum age?")
    assert answer.grounded
    # Two checks: the cited passage, then all of them.
    assert answer.usage == {"agentic_calls": 1, "searches": 2, "grounding_units": 6}


def test_a_passage_without_a_page_points_to_the_start(bedrock):
    cfg = load_config("configs/aws_agentic.yaml")
    guides = {g.id: g for g in pipeline.load_sources(cfg.path(cfg.sources))}
    [hit] = pipeline.to_hits(AgenticReply(results=[passage("all of it", None)]), guides)
    assert hit.chunk.page_start == 1
