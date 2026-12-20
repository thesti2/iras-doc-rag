"""The Azure pipeline with made-up Azure replies: what is asked, cited and refused."""

from types import SimpleNamespace as Obj

import pytest

pytest.importorskip("azure.search.documents")  # the optional `azure` packages

from azure.core.exceptions import HttpResponseError

from iras_doc_rag.answers import NOT_FOUND
from iras_doc_rag.azure import agentic, pipeline
from iras_doc_rag.azure.agentic import QuestionBlocked, ask_knowledge_base, to_markers
from iras_doc_rag.azure.clients import AzureError
from iras_doc_rag.config import load_config
from iras_doc_rag.grounding import GroundingReply, Unsupported
from iras_doc_rag.models import SearchFilter
from iras_doc_rag.rag import build_rag

GUIDE = "gst_tourist_refund_scheme_visitors"
GROUNDED = GroundingReply(sources_say="", unsupported=[], grounded=True)
NOT_GROUNDED = GroundingReply(
    sources_say="", unsupported=[Unsupported(statement="16", reason="it is 18")], grounded=False
)


def reference(id: str, text: str, page: int) -> dict:
    data = {"guide_id": GUIDE, "chunk": text, "page_start": page, "page_end": page}
    return {"type": "searchIndex", "id": id, "sourceData": data}


def azure_reply(answer: str, **changes) -> dict:
    return {
        "response": [{"content": [{"type": "text", "text": answer}]}],
        "references": [reference("4", "other", 3), reference("7", "at least 16 years old", 6)],
        "activity": [
            {"type": "modelQueryPlanning", "id": 0, "inputTokens": 100, "outputTokens": 10},
            {
                "type": "searchIndex",
                "id": 1,
                "count": 2,
                "searchIndexArguments": {"search": "minimum age"},
            },
            {"type": "agenticReasoning", "id": 2, "reasoningTokens": 500},
            {"type": "modelAnswerSynthesis", "id": 3, "inputTokens": 200, "outputTokens": 20},
        ],
    } | changes


class FakeKnowledgeBase:
    """Answers with the given replies in turn; an exception is raised instead."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def retrieve(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Obj(as_dict=lambda: reply)


class FakeModel:
    """The OpenAI client for the grounding check."""

    def __init__(self, verdict):
        self.verdict, self.calls = verdict, 0
        self.chat = Obj(completions=self)

    def parse(self, **_):
        self.calls += 1
        message = Obj(message=Obj(parsed=self.verdict))
        return Obj(choices=[message], usage=Obj(prompt_tokens=300, completion_tokens=30))


@pytest.fixture
def make(monkeypatch):
    """Build the pipeline with fake Azure clients."""

    def build(*replies, verdict=GROUNDED, config="configs/azure_agentic.yaml"):
        monkeypatch.setattr(
            pipeline, "knowledge_base_client", lambda _: FakeKnowledgeBase(*replies)
        )
        monkeypatch.setattr(pipeline, "model_client", lambda: FakeModel(verdict))
        monkeypatch.setattr(pipeline, "azure_setting", lambda name: name)
        monkeypatch.setattr(agentic, "WAIT_SECONDS", 0)
        return build_rag(load_config(config))

    return build


def test_the_answer_cites_guide_and_page(make):
    answer = make(azure_reply("You must be 16 [ref_id:7].")).answer("Minimum age?")
    assert answer.text == "You must be 16 [2]." and answer.found and answer.grounded
    [citation] = answer.citations
    assert (citation.source_id, citation.page_start, citation.marker) == (GUIDE, 6, 2)


def test_the_steps_and_the_billed_usage_are_kept(make):
    answer = make(azure_reply("You must be 16 [ref_id:7].")).answer("Minimum age?")
    assert "search: minimum age (2 results)" in answer.steps
    assert answer.steps[-1] == "grounding check: grounded"
    assert answer.usage == {
        "searches": 1,
        "model_input_tokens": 300,
        "model_output_tokens": 30,
        "retrieval_tokens": 500,
        "check_input_tokens": 300,
        "check_output_tokens": 30,
    }


def test_history_and_filters_are_sent(make):
    rag = make(azure_reply("16 [ref_id:7]"))
    history = [{"role": "user", "content": "Tell me about the refund scheme"}]
    rag.answer("How old must I be?", history, SearchFilter(source_ids=(GUIDE,)))
    [request] = rag.knowledge_base.requests
    texts = [m["content"][0]["text"] for m in request["messages"]]
    assert texts == ["Tell me about the refund scheme", "How old must I be?"]
    [source] = request["knowledgeSourceParams"]
    assert source["filterAddOn"] == f"is_latest eq 'yes' and (guide_id eq '{GUIDE}')"
    assert request["retrievalReasoningEffort"] == {"kind": "medium"}


@pytest.mark.parametrize(
    "reply",
    [
        azure_reply("The corporate tax rate is 17%."),  # general knowledge, no citation
        azure_reply(f"{NOT_FOUND} [ref_id:4]"),
        azure_reply("", references=[]),
    ],
)
def test_no_citation_or_a_refusal_is_not_found(make, reply):
    rag = make(reply)
    answer = rag.answer("Corporate tax rate?")
    assert (answer.text, answer.found, answer.citations) == (NOT_FOUND, False, [])
    assert rag.checker.client.calls == 0  # nothing to check, so no model call is paid for


def test_an_answer_that_is_not_grounded_is_not_found(make):
    answer = make(azure_reply("16 [ref_id:7]"), verdict=NOT_GROUNDED).answer("Minimum age?")
    assert (answer.text, answer.found, answer.citations) == (NOT_FOUND, False, [])
    assert "it is 18" in answer.steps[-1]
    assert len(answer.hits) == 2  # kept, so the evals can tell search from answer problems


def test_without_a_verdict_the_answer_is_shown_but_not_marked_grounded(make):
    answer = make(azure_reply("16 [ref_id:7]"), verdict=None).answer("Minimum age?")
    assert answer.found and answer.grounded is None


def test_citation_markers():
    references = [{"id": "4"}, {"id": "7"}]
    assert to_markers("A [ref_id:7][ref_id:4]. B [ref_id:9].", references) == "A [2][1]. B ."


def test_a_busy_model_is_tried_again(make):
    failed = {"type": "modelQueryPlanning", "error": {"message": "429 TooManyRequests"}}
    rag = make(
        HttpResponseError("Rate limit reached"),
        azure_reply("partial", activity=[failed]),
        azure_reply("16 [ref_id:7]"),
    )
    assert rag.answer("Minimum age?").found


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (HttpResponseError("content_filter: the prompt was blocked"), QuestionBlocked),
        (HttpResponseError("Forbidden"), AzureError),
        # Azure answered, but one of its searches failed: don't show a half-informed answer.
        (
            azure_reply("16", activity=[{"type": "searchIndex", "error": {"message": "x"}}]),
            AzureError,
        ),
    ],
)
def test_other_failures_stop_at_once(failure, error):
    client = FakeKnowledgeBase(failure, azure_reply("16 [ref_id:7]"))
    with pytest.raises(error):
        ask_knowledge_base(client, {})
    assert len(client.requests) == 1


FIXES = "configs/azure_fixes.yaml"


def test_with_the_fix_an_answer_without_citations_is_asked_again(make):
    rag = make(
        azure_reply("You must be 16."), azure_reply("You must be 16 [ref_id:7]."), config=FIXES
    )
    answer = rag.answer("Minimum age?")
    assert answer.found and answer.text == "You must be 16 [2]."
    assert len(rag.knowledge_base.requests) == 2
    assert "no citations: asking again" in answer.steps
    assert answer.usage["searches"] == 2  # both calls are paid for
    assert answer.usage["retrieval_tokens"] == 1000


def test_with_the_fix_it_is_asked_again_only_once(make):
    rag = make(azure_reply("You must be 16."), azure_reply("Still 16."), config=FIXES)
    assert rag.answer("Minimum age?").text == NOT_FOUND
    assert len(rag.knowledge_base.requests) == 2


def test_a_refusal_is_not_asked_again(make):
    rag = make(azure_reply(NOT_FOUND, references=[]), config=FIXES)
    assert rag.answer("Corporate tax rate?").text == NOT_FOUND
    assert len(rag.knowledge_base.requests) == 1


def test_without_the_fix_it_is_not_asked_again(make):
    rag = make(azure_reply("You must be 16."), azure_reply("16 [ref_id:7]"))
    assert not rag.answer("Minimum age?").found
    assert len(rag.knowledge_base.requests) == 1
