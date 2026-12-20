"""The Bedrock guardrail (infra/aws/guardrail.tf), called on its own at two points:

  check_question   block prompt injection, mask personal data
  is_supported     do the guides back up this part of the answer?

It is not attached to the agentic call: there it can only block, so a question with a phone
number in it would be refused instead of masked.
"""

from dataclasses import dataclass, field
from typing import Any

from iras_doc_rag.aws.clients import aws_setting

# AWS limits for the grounding check, in characters.
MAX_STATEMENT = 5_000
MAX_QUESTION = 1_000
MAX_SOURCES = 100_000


@dataclass
class CheckedQuestion:
    text: str  # with personal data replaced, e.g. "My NRIC is {NRIC}"
    blocked: bool = False
    masked: list[str] = field(default_factory=list)  # kinds of data found, e.g. ["NRIC"]


def check_question(client: Any, text: str) -> CheckedQuestion:
    reply = _apply(client, "INPUT", [{"text": {"text": text}}])
    if reply["action"] == "NONE":
        return CheckedQuestion(text)

    assessments = reply.get("assessments", [])
    filters = [f for a in assessments for f in a.get("contentPolicy", {}).get("filters", [])]
    if any(f["action"] == "BLOCKED" for f in filters):
        return CheckedQuestion("", blocked=True)

    masked = set()
    for assessment in assessments:
        found = assessment.get("sensitiveInformationPolicy", {})
        masked.update(e["type"] for e in found.get("piiEntities", []))
        masked.update(r["name"] for r in found.get("regexes", []))
    return CheckedQuestion(reply["outputs"][0]["text"], masked=sorted(masked))


def is_supported(
    client: Any, question: str, statement: str, sources: list[str]
) -> tuple[bool, int]:
    """Do the sources back up this part of an answer? Also returns the units billed for it.

    Call it per part, not for a whole answer: the guardrail gives one score to all the text it
    gets, so one weak sentence (often a table) would fail a long answer that is right.
    """
    source_text = "\n\n".join(sources)[:MAX_SOURCES]
    # Very long text is checked in pieces, so none of it goes unchecked.
    pieces = [statement[i : i + MAX_STATEMENT] for i in range(0, len(statement), MAX_STATEMENT)]
    results = [_grounded(client, question, piece, source_text) for piece in pieces]
    return all(ok for ok, _ in results), sum(units for _, units in results)


def _grounded(client: Any, question: str, text: str, source_text: str) -> tuple[bool, int]:
    reply = _apply(
        client,
        "OUTPUT",
        [
            {"text": {"text": source_text, "qualifiers": ["grounding_source"]}},
            {"text": {"text": question[:MAX_QUESTION], "qualifiers": ["query"]}},
            {"text": {"text": text, "qualifiers": ["guard_content"]}},
        ],
    )
    # Only the grounding score counts. AWS also scores relevance to the question, which is near
    # zero for a correct side note such as "a refundable deposit is not subject to GST".
    supported = not any(
        f["type"] == "GROUNDING" and f["action"] == "BLOCKED"
        for assessment in reply.get("assessments", [])
        for f in assessment.get("contextualGroundingPolicy", {}).get("filters", [])
    )
    return supported, reply.get("usage", {}).get("contextualGroundingPolicyUnits", 0)


def _apply(client: Any, source: str, content: list[dict]) -> dict:
    return client.apply_guardrail(
        guardrailIdentifier=aws_setting("aws_guardrail_id"),
        guardrailVersion=aws_setting("aws_guardrail_version"),
        source=source,
        content=content,
    )
