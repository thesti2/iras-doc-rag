"""The Lambda function with a fake pipeline, guardrail and cache: no AWS account needed.

Most of it tests the steps shared with the Azure Function (api/cloud.py).
"""

import base64
import json
from types import SimpleNamespace

import pytest

from iras_doc_rag.api.cloud import AskService, CheckedQuestion
from iras_doc_rag.aws.agentic import AWSError
from iras_doc_rag.aws.lambda_handler import DEPENDENCY_ERRORS, respond
from iras_doc_rag.config import load_config
from iras_doc_rag.models import Answer, Citation

GUIDE = "gst_tourist_refund_scheme_visitors"


class FakeRAG:
    error: Exception | None = None

    def __init__(self):
        self.calls: list[tuple] = []

    def answer(self, question, history=None, filters=None) -> Answer:
        self.calls.append((question, history, filters))
        if self.error:
            raise self.error
        citation = Citation(GUIDE, "Tourist guide", 6, 6, marker=1)
        return Answer(question, "16 years [1].", [citation], [], True, grounded=True)


class FakeCache(dict):
    put = dict.__setitem__


@pytest.fixture
def app():
    def check(text):
        if "attack" in text:
            return CheckedQuestion("", blocked=True)
        masked = ["NRIC"] if "S1234567D" in text else []
        return CheckedQuestion(text.replace("S1234567D", "{NRIC}"), masked=masked)

    cfg = load_config("configs/aws_agentic.yaml")
    return AskService(cfg, FakeRAG(), check, FakeCache(), DEPENDENCY_ERRORS)


def post(app: AskService, body, path="/ask", encode=False) -> SimpleNamespace:
    text = body if isinstance(body, str) else json.dumps(body)
    event = {
        "requestContext": {"http": {"method": "POST", "path": path}},
        "body": base64.b64encode(text.encode()).decode() if encode else text,
        "isBase64Encoded": encode,
    }
    reply = respond(app, event)
    return SimpleNamespace(status=reply["statusCode"], **json.loads(reply["body"]))


@pytest.mark.parametrize("encode", [False, True])  # AWS may send the body either way
def test_the_reply_has_the_same_format_as_the_local_api(app, encode):
    reply = post(app, {"question": "Minimum age?"}, encode=encode)
    assert (reply.status, reply.answer, reply.found) == (200, "16 years [1].", True)
    assert reply.sources[0]["guide"] == GUIDE
    assert reply.sources[0]["url"].endswith("#page=6")


def test_personal_data_never_reaches_the_pipeline_or_the_cache(app):
    turn = {"role": "user", "content": "I am S1234567D"}
    reply = post(app, {"question": "Can S1234567D claim?", "history": [turn]})
    question, history, _ = app.rag.calls[0]
    assert question == "Can {NRIC} claim?" and history[0]["content"] == "I am {NRIC}"
    assert reply.masked == ["NRIC"]
    assert "S1234567D" not in json.dumps(app.cache)


def test_a_repeated_question_comes_from_the_cache(app):
    first, second = (post(app, {"question": q}) for q in ("Minimum age?", "minimum AGE?"))
    assert (first.cached, second.cached) == (False, True)
    assert len(app.rag.calls) == 1


def test_one_callers_masked_data_is_not_reported_to_the_next(app):
    post(app, {"question": "Can S1234567D claim?"})
    # The same question as above after masking, so it is answered from the cache.
    reply = post(app, {"question": "Can {NRIC} claim?"})
    assert reply.cached and reply.masked == []


def test_an_attack_is_refused_before_the_pipeline(app):
    reply = post(app, {"question": "attack"})
    assert (reply.status, reply.error) == (400, "prompt_injection")
    assert app.rag.calls == []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"question": ""}, 422),
        ({"question": "x", "filter": {}}, 422),  # misspelt field
        ("not json", 422),
        ({"question": "x", "filters": {"guides": ["unknown"]}}, 422),
        ("x" * 100_001, 413),
    ],
)
def test_bad_requests_are_refused(app, body, status):
    assert post(app, body).status == status
    assert app.rag.calls == []


def test_other_paths_are_not_found(app):
    assert post(app, {"question": "x"}, path="/").status == 404


@pytest.mark.parametrize(("error", "status"), [(AWSError("secret"), 503), (KeyError("x"), 500)])
def test_failures_hide_details_and_are_not_cached(app, error, status):
    app.rag.error = error
    reply = post(app, {"question": "Minimum age?"})
    assert reply.status == status and "secret" not in reply.message
    assert app.cache == {}
