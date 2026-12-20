"""One call to Bedrock's agentic retrieval: AWS plans, searches, judges and answers.

The reply arrives as a stream of events: what AWS is doing (trace), then one final result
with the answer, the text passages it found and which passage supports which sentence.
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

# Errors worth another try: AWS is busy or had a hiccup. Others (no access, bad request)
# would fail the same way again.
RETRY_CODES = {"throttlingException", "internalServerException", "badGatewayException"}
MAX_TRIES = 3
WAIT_SECONDS = 5


class AWSError(RuntimeError):
    """AWS refused or failed; the message says what and why."""


@dataclass
class AgenticReply:
    answer: str = ""
    citations: list[dict] = field(default_factory=list)  # startIndex, endIndex, references
    results: list[dict] = field(default_factory=list)  # content, metadata
    steps: list[str] = field(default_factory=list)  # what AWS did, one line per step
    searches: int = 0  # each one is billed


def ask_bedrock(client: Any, request: dict) -> AgenticReply:
    for attempt in range(1, MAX_TRIES + 1):
        try:
            return _read_stream(client.agentic_retrieve_stream(**request)["stream"])
        except ClientError as e:
            # boto3 retries a refused request itself, but not an error inside the stream.
            code = e.response["Error"]["Code"]
            if code[:1].lower() + code[1:] not in RETRY_CODES or attempt == MAX_TRIES:
                raise AWSError(f"Bedrock: {code}: {e.response['Error']['Message']}") from e
            time.sleep(WAIT_SECONDS * attempt)
    raise AssertionError("unreachable")


def _read_stream(stream: Any) -> AgenticReply:
    reply = AgenticReply()
    finished = False
    for event in stream:
        if "traceEvent" in event:
            _add_step(reply, event["traceEvent"]["attributes"])
        elif "result" in event:
            finished = True
            result = event["result"]
            generated = result.get("generatedResponse", {})
            reply.answer = generated.get("answer", "")
            reply.citations = generated.get("citations", [])
            reply.results = result.get("results", [])
    if not finished:
        raise AWSError("Bedrock: the reply ended without a result")
    return reply


def _add_step(reply: AgenticReply, trace: dict) -> None:
    if trace.get("status") == "IN_PROGRESS":  # reported again when it is done
        return
    name = trace.get("step", "Step")
    queries = [
        a["retrieve"]["inputQuery"]["text"] for a in trace.get("actions", []) if "retrieve" in a
    ]
    if name in ("Retrieval", "SpeculativeRetrieval"):
        reply.searches += 1
        if not queries and trace.get("status") == "SUCCEEDED":
            return  # AWS names the queries in the planning step before it
    line = f"{name}: {'; '.join(queries)}" if queries else name
    if trace.get("status") == "FAILED":
        reasons = "; ".join(f.get("message", "") for f in trace.get("failures", []))
        line += f" (failed: {reasons})"
    reply.steps.append(line)


def split_parts(answer: str, citations: list[dict]) -> list[tuple[str, list[int]]]:
    """The answer in pieces, each with the positions of the passages cited for it.

    Text that nothing is cited for is included with an empty list, so it can be checked too.
    """
    parts, position = [], 0
    for citation in sorted(citations, key=lambda c: c["startIndex"]):
        start, end = citation["startIndex"], citation["endIndex"]
        parts.append((answer[position:start], []))
        parts.append((answer[start:end], [r["resultIndex"] for r in citation["references"]]))
        position = end
    parts.append((answer[position:], []))
    # Leave out pieces without any words, such as the line breaks between two sentences.
    return [(text.strip(), cited) for text, cited in parts if re.search(r"\w", text)]


def add_markers(answer: str, citations: list[dict]) -> str:
    """Write AWS's citations into the text as [n], the format the rest of the code uses.

    n is the position of the passage in the results, counted from 1.
    """
    # From the end backwards, so inserting text doesn't move the positions still to come.
    for citation in sorted(citations, key=lambda c: c["endIndex"], reverse=True):
        numbers = sorted({r["resultIndex"] + 1 for r in citation["references"]})
        if numbers:
            end = citation["endIndex"]
            marker = " [" + ", ".join(map(str, numbers)) + "]"
            answer = answer[:end].rstrip() + marker + answer[end:]
    return answer
