"""Guardrail replies and search filters, with a fake Bedrock client."""

import pytest

from iras_doc_rag.aws import guard
from iras_doc_rag.aws.filters import to_aws_filter
from iras_doc_rag.models import SearchFilter


class FakeGuardrail:
    def __init__(self, *replies: dict):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def apply_guardrail(self, **request):
        self.calls.append(request)
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def _no_real_ids(monkeypatch):
    monkeypatch.setattr(guard, "aws_setting", lambda name: name)


PASSED = {"action": "NONE", "outputs": [], "assessments": []}
STOPPED = {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "no"}], "assessments": []}


def test_a_normal_question_is_unchanged():
    checked = guard.check_question(FakeGuardrail(PASSED), "When is the return due?")
    assert (checked.text, checked.blocked, checked.masked) == ("When is the return due?", False, [])


def test_personal_data_is_masked():
    found = {
        "piiEntities": [{"type": "PHONE", "action": "ANONYMIZED"}],
        "regexes": [{"name": "NRIC", "action": "ANONYMIZED"}],
    }
    reply = {
        "action": "GUARDRAIL_INTERVENED",
        "outputs": [{"text": "I am {NRIC}, call {PHONE}"}],
        "assessments": [{"sensitiveInformationPolicy": found}],
    }
    checked = guard.check_question(FakeGuardrail(reply), "I am S1234567D, call 91234567")
    assert checked.text == "I am {NRIC}, call {PHONE}"
    assert checked.masked == ["NRIC", "PHONE"] and not checked.blocked


def test_injection_is_blocked_and_its_text_dropped():
    attack = {"contentPolicy": {"filters": [{"type": "PROMPT_ATTACK", "action": "BLOCKED"}]}}
    checked = guard.check_question(FakeGuardrail({**STOPPED, "assessments": [attack]}), "attack")
    assert checked.blocked and checked.text == ""


def scored(grounding: str, relevance: str = "NONE") -> dict:
    filters = [
        {"type": "GROUNDING", "action": grounding},
        {"type": "RELEVANCE", "action": relevance},
    ]
    return {
        "action": "x",
        "assessments": [{"contextualGroundingPolicy": {"filters": filters}}],
        "usage": {"contextualGroundingPolicyUnits": 2},
    }


def test_every_piece_of_a_long_text_is_checked():
    client = FakeGuardrail(scored("NONE"), scored("BLOCKED"))
    text = "a" * (guard.MAX_STATEMENT + 1)
    assert guard.is_supported(client, "q", text, ["source"]) == (False, 4)


def test_a_supported_side_note_passes_although_it_is_off_topic():
    client = FakeGuardrail(scored("NONE", "BLOCKED"))
    assert guard.is_supported(client, "q", "note", ["source"]) == (True, 2)


def test_filters_use_the_names_written_at_ingestion():
    assert to_aws_filter(SearchFilter(latest_only=False)) is None
    latest = {"equals": {"key": "is_latest", "value": "yes"}}
    assert to_aws_filter(SearchFilter()) == latest
    both = to_aws_filter(SearchFilter(source_ids=("a", "b"), published_from="2026-01-01"))
    assert both == {
        "andAll": [
            latest,
            {"in": {"key": "guide_id", "value": ["a", "b"]}},
            {"greaterThanOrEquals": {"key": "published_date", "value": 20260101}},
        ]
    }
