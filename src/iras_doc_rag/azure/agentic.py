"""One call to Azure's agentic retrieval: Azure plans, searches, judges and answers.

The reply has the answer with citations like [ref_id:3], the chunks it was written from
(references), and an activity log of what Azure did.
"""

import logging
import re
import time
from dataclasses import dataclass, field

from azure.core.exceptions import HttpResponseError, ServiceRequestError, ServiceResponseError
from azure.search.documents.knowledgebases import KnowledgeBaseRetrievalClient

from iras_doc_rag.api.cloud import Blocked
from iras_doc_rag.azure.clients import AzureError

logger = logging.getLogger("iras_doc_rag.azure")

MAX_TRIES = 3
WAIT_SECONDS = 20  # then 40: together a full minute, after which Azure's limit starts again
# Worth another try: the model behind the knowledge base is busy. The Azure client itself already
# retries when the search service is busy.
BUSY = re.compile(r"\b429\b|TooManyRequests|RateLimit|rate limit|throttl", re.IGNORECASE)
BLOCKED = re.compile(r"content_filter|ResponsibleAIPolicy|content management policy", re.IGNORECASE)


class QuestionBlocked(AzureError, Blocked):
    """The model's guardrail (infra/azure/safety.tf) refused the text as an attack or harmful."""


@dataclass
class AgenticReply:
    answer: str = ""
    references: list[dict] = field(default_factory=list)  # id, docKey, sourceData
    activity: list[dict] = field(default_factory=list)  # what Azure did, one entry per step


def ask_knowledge_base(client: KnowledgeBaseRetrievalClient, request: dict) -> AgenticReply:
    for attempt in range(1, MAX_TRIES + 1):
        problem = None
        try:
            reply = client.retrieve(request).as_dict()
            # Azure can answer from what is left when one step failed. That would quietly give a
            # worse answer, so treat it as a failure.
            failed = [a for a in reply.get("activity") or [] if a.get("error")]
            if not failed:
                return _read(reply)
            problem = "; ".join(f"{a['type']}: {a['error'].get('message')}" for a in failed)
        except HttpResponseError as e:
            problem = str(e)
        except (ServiceRequestError, ServiceResponseError) as e:  # no connection, or it broke
            raise AzureError(f"Azure AI Search can't be reached: {e}") from e

        if BLOCKED.search(problem):
            raise QuestionBlocked("The question was blocked by the model's guardrail")
        if not BUSY.search(problem) or attempt == MAX_TRIES:
            raise AzureError(f"Agentic retrieval failed: {problem}")
        logger.warning("The model is busy, trying again in %d seconds", WAIT_SECONDS * attempt)
        time.sleep(WAIT_SECONDS * attempt)
    raise AssertionError("unreachable")


def _read(reply: dict) -> AgenticReply:
    texts = [
        content.get("text", "")
        for message in reply.get("response") or []
        for content in message.get("content") or []
    ]
    return AgenticReply(
        answer="\n".join(texts).strip(),
        references=reply.get("references") or [],
        activity=reply.get("activity") or [],
    )


def to_markers(answer: str, references: list[dict]) -> str:
    """[ref_id:7] -> [2], if 7 is the id of the second reference. The rest of the code uses [n]."""
    number = {str(ref["id"]): i for i, ref in enumerate(references, start=1)}

    def replace(match: re.Match) -> str:
        n = number.get(match.group(1))
        return f"[{n}]" if n else ""  # a source that isn't in the list can't be shown

    return re.sub(r"\[ref_id:\s*(\w+)\]", replace, answer)


def describe(activity: list[dict]) -> list[str]:
    """The activity log as one readable line per step."""
    lines = []
    for step in activity:
        if step["type"] == "searchIndex":
            query = step.get("searchIndexArguments", {}).get("search", "")
            lines.append(f"search: {query} ({step.get('count', 0)} results)")
        else:
            tokens = step.get("inputTokens", 0) + step.get("outputTokens", 0)
            tokens += step.get("reasoningTokens") or 0
            lines.append(f"{step['type']}: {tokens} tokens")
    return lines


def count_usage(activity: list[dict]) -> dict[str, int]:
    """What Azure bills for: model tokens, retrieval tokens, and searches (semantic ranker)."""

    def total(name: str) -> int:
        return sum(step.get(name) or 0 for step in activity)

    return {
        "searches": sum(step["type"] == "searchIndex" for step in activity),
        "model_input_tokens": total("inputTokens"),
        "model_output_tokens": total("outputTokens"),
        "retrieval_tokens": total("reasoningTokens"),
    }
