"""The Azure Function with a fake pipeline, and what its traces contain: no Azure account needed.

The steps shared with AWS Lambda (api/cloud.py) are tested in test_aws_lambda.py.
"""

import json

import pytest

pytest.importorskip("azure.functions")  # the optional `azure` packages

import azure.functions as func
from azure.cosmos.exceptions import CosmosHttpResponseError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from iras_doc_rag.api.cloud import AskService, CheckedQuestion
from iras_doc_rag.azure import tracing
from iras_doc_rag.azure.agentic import QuestionBlocked
from iras_doc_rag.azure.function import DEPENDENCY_ERRORS, app, respond
from iras_doc_rag.config import load_config
from iras_doc_rag.models import Answer

QUESTION = "What is the minimum age?"


class FakeRAG:
    def __init__(self, error: Exception | None = None):
        self.error = error

    def answer(self, question, history=None, filters=None) -> Answer:
        if self.error:
            raise self.error
        activity = {
            "type": "searchIndex",
            "startedAt": "2026-12-20T13:57:41.8004903Z",
            "completedAt": "2026-12-20T13:57:42.8004903Z",
            "count": 34,
            "searchIndexArguments": {"search": question},
        }
        tracing.add_activity([activity])
        return Answer(question, "Not found in the guides.", [], [], False)


class FakeCache(dict):
    put = dict.__setitem__


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "tracer", provider.get_tracer("test"))
    return exporter


def ask(error: Exception | None = None) -> tuple[int, dict]:
    cfg = load_config("configs/azure_agentic.yaml")
    service = AskService(
        cfg, FakeRAG(error), CheckedQuestion, FakeCache(), DEPENDENCY_ERRORS, tracing.step
    )
    body = json.dumps({"question": QUESTION}).encode()
    reply = respond(service, func.HttpRequest("POST", "/ask", body=body))
    return reply.status_code, json.loads(reply.get_body())


def test_a_question_is_answered_in_the_same_format_as_the_local_api():
    status, reply = ask()
    assert status == 200
    assert reply["answer"] == "Not found in the guides." and reply["cached"] is False


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (QuestionBlocked("blocked"), 400),  # by the model's guardrail, after our own check
        (CosmosHttpResponseError(500, "down"), 503),
        (KeyError("bug"), 500),
    ],
)
def test_errors_get_the_right_status(error, status):
    assert ask(error)[0] == status


def test_the_trace_has_the_steps_and_azures_times_but_no_text(spans):
    ask()
    found = {s.name: s for s in spans.get_finished_spans()}
    assert set(found) == {"safety check", "cache lookup", "answer", "searchIndex", "cache save"}
    search = found["searchIndex"]
    assert search.parent.span_id == found["answer"].context.span_id
    assert search.end_time - search.start_time == pytest.approx(1e9, abs=1e6)
    assert dict(search.attributes) == {"count": 34}
    assert QUESTION not in "".join(s.to_json() for s in found.values())


def test_a_failed_step_shows_only_the_type_of_the_error(spans):
    ask(KeyError(QUESTION))
    [failed] = [s for s in spans.get_finished_spans() if s.name == "answer"]
    assert failed.status.description == "KeyError" and not failed.events


def test_azure_finds_the_function():
    [found] = app.get_functions()
    assert found.get_function_name() == "ask"
