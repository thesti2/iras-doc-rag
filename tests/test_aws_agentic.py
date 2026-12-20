"""Reading Bedrock's agentic reply, with made-up event streams."""

import pytest
from botocore.exceptions import ClientError

from iras_doc_rag.aws import agentic
from iras_doc_rag.aws.agentic import AWSError, add_markers, ask_bedrock, split_parts


def trace(step: str, status: str = "SUCCEEDED", query: str | None = None, **extra) -> dict:
    actions = [{"retrieve": {"inputQuery": {"text": query}}}] if query else []
    attributes = {"step": step, "status": status, "actions": actions, **extra}
    return {"traceEvent": {"id": "1", "attributes": attributes}}


RESULT = {
    "result": {
        "generatedResponse": {"answer": "Yes.", "citations": []},
        "results": [{"content": {"text": "passage"}, "metadata": {}}],
    }
}


class FakeBedrock:
    """Each item is one call: a list of events, or an error raised inside the stream."""

    def __init__(self, *calls):
        self.calls = list(calls)

    def agentic_retrieve_stream(self, **_):
        call = self.calls.pop(0)

        def stream():
            if isinstance(call, Exception):
                raise call
            yield from call

        return {"stream": stream()}


def error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "why"}}, "AgenticRetrieveStream")


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(agentic, "WAIT_SECONDS", 0)


def test_steps_and_searches_are_counted_once():
    events = [
        trace("Planning"),
        trace("Retrieval", "IN_PROGRESS", "deadline"),
        trace("Retrieval", "SUCCEEDED", "deadline"),
        trace("Retrieval", "FAILED", "penalty", failures=[{"message": "timeout"}]),
        RESULT,
    ]
    reply = ask_bedrock(FakeBedrock(events), {})
    assert reply.answer == "Yes." and reply.searches == 2
    assert reply.steps == [
        "Planning",
        "Retrieval: deadline",
        "Retrieval: penalty (failed: timeout)",
    ]


def test_a_busy_reply_is_tried_again():
    bedrock = FakeBedrock(error("throttlingException"), [RESULT])
    assert ask_bedrock(bedrock, {}).answer == "Yes."


def test_other_errors_stop_at_once_with_the_reason():
    bedrock = FakeBedrock(error("AccessDeniedException"), [RESULT])
    with pytest.raises(AWSError, match="AccessDeniedException: why"):
        ask_bedrock(bedrock, {})
    assert len(bedrock.calls) == 1  # not tried again


def test_a_stream_without_a_result_is_an_error():
    with pytest.raises(AWSError, match="without a result"):
        ask_bedrock(FakeBedrock([trace("Planning")]), {})


def test_text_without_a_citation_is_a_part_of_its_own():
    text = "Age is 16.\n\nThe tax rate is 17%. Ask IRAS."
    citations = [{"startIndex": 0, "endIndex": 10, "references": [{"resultIndex": 2}]}]
    assert split_parts(text, citations) == [
        ("Age is 16.", [2]),
        ("The tax rate is 17%. Ask IRAS.", []),
    ]


def test_markers_follow_the_sentence_they_support():
    text = "Age is 16. Claim in 2 months."
    citations = [
        {"startIndex": 0, "endIndex": 10, "references": [{"resultIndex": 2}]},
        {"startIndex": 11, "endIndex": 29, "references": [{"resultIndex": 1}, {"resultIndex": 0}]},
    ]
    assert add_markers(text, citations) == "Age is 16. [3] Claim in 2 months. [1, 2]"
