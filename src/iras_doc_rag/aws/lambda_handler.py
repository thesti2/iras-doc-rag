"""`POST /ask` as an AWS Lambda function, with the same request and reply as the local API.

    guardrail (block injection, mask personal data) -> cache? -> answer -> cache

AWS checks the caller's signature before this code runs (function URL with IAM sign-in), and
limits how many copies run at once (infra/aws/lambda.tf). Question and answer texts are never
logged.
"""

import base64
import json
import logging
import os
import time
from functools import lru_cache
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError

from iras_doc_rag.api.cache import AnswerCache
from iras_doc_rag.api.convert import ask_response, search_filter
from iras_doc_rag.api.logs import request_id, setup_logging
from iras_doc_rag.api.schemas import AskRequest
from iras_doc_rag.aws.agentic import AWSError
from iras_doc_rag.aws.cache import DynamoCache
from iras_doc_rag.aws.guard import check_question
from iras_doc_rag.config import PipelineConfig, load_config
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.sources import load_sources

logger = logging.getLogger("iras_doc_rag.aws")

MAX_BODY_BYTES = 100_000


class Blocked(ValueError):
    """The guardrail refused the text."""


class AskHandler:
    def __init__(self, cfg: PipelineConfig, rag: RAGPipeline, guardrail: Any, cache: DynamoCache):
        self.cfg = cfg
        self.rag = rag
        self.guardrail = guardrail
        self.cache = cache
        self.guides = {g.id: g for g in load_sources(cfg.path(cfg.sources))}

    def handle(self, event: dict) -> dict:
        """One HTTP request in, one HTTP reply out. Errors never show internal details."""
        started = time.perf_counter()
        fields: dict = {}
        http = event["requestContext"]["http"]
        try:
            if (http["method"], http["path"]) != ("POST", "/ask"):
                reply = _error(404, "not_found", "Use POST /ask.")
            else:
                reply = self._ask(_body(event), fields)
        except ValidationError as e:
            # Name the field and the problem, not the input.
            problems = "; ".join(
                f"{'.'.join(map(str, p['loc'])) or 'body'}: {p['msg']}" for p in e.errors()
            )
            reply = _error(422, "invalid_request", problems)
        except Blocked:
            message = "The text looks like an attempt to change the assistant's instructions."
            reply = _error(400, "prompt_injection", f"{message} Please rephrase your question.")
        except AWSError, ClientError, BotoCoreError:
            logger.exception("dependency failed")
            reply = _error(503, "unavailable", "A required service is not available.")
        except Exception:
            logger.exception("unhandled error")
            reply = _error(500, "internal_error", "Something went wrong.")

        fields |= {
            "status": reply["statusCode"],
            "seconds": round(time.perf_counter() - started, 3),
        }
        logger.info("request", extra={"fields": fields})
        return reply

    def _ask(self, raw: bytes, fields: dict) -> dict:
        if len(raw) > MAX_BODY_BYTES:
            return _error(413, "too_large", "The request body is too large.")
        body = AskRequest.model_validate_json(raw)
        if any(guide not in self.guides for guide in body.filters.guides):
            return _error(422, "invalid_request", "Unknown guide id.")

        # Before anything else, so the cache and the pipeline never see personal data.
        masked: set[str] = set()
        question = self._checked(body.question, masked)
        history = [
            {"role": t.role, "content": self._checked(t.content, masked)} for t in body.history
        ]
        filters = search_filter(self.cfg, body)

        key = AnswerCache.key(question, history, filters)
        found = self.cache.get(key)
        cached = found is not None
        if found is None:
            answer = self.rag.answer(question, history=history, filters=filters)
            found = ask_response(answer, self.guides, [], False, None).model_dump()
            self.cache.put(key, found)
            fields["steps"] = len(answer.steps)

        # These three belong to this request, not to the stored answer.
        reply = found | {
            "masked": sorted(masked),
            "cached": cached,
            "request_id": request_id.get() or "",
        }
        fields |= {k: reply[k] for k in ("route", "found", "grounded", "cached", "masked")}
        fields["sources"] = len(reply["sources"])
        return _json(200, reply)

    def _checked(self, text: str, masked: set[str]) -> str:
        checked = check_question(self.guardrail, text)
        if checked.blocked:
            raise Blocked
        masked.update(checked.masked)
        return checked.text


def _body(event: dict) -> bytes:
    body = event.get("body") or ""
    return base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()


def _json(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def _error(status: int, code: str, message: str) -> dict:
    return _json(status, {"error": code, "message": message, "request_id": request_id.get()})


@lru_cache  # built once, then reused while this copy of the function stays running
def _handler() -> AskHandler:
    from iras_doc_rag.aws.clients import aws_client
    from iras_doc_rag.aws.pipeline import AWSAgenticRAG

    setup_logging()
    cfg = load_config("configs/aws_agentic.yaml")
    return AskHandler(
        cfg,
        rag=AWSAgenticRAG(cfg),
        guardrail=aws_client("bedrock-runtime"),
        cache=DynamoCache(
            aws_client("dynamodb"),
            table=os.environ["CACHE_TABLE"],
            ttl_seconds=int(os.environ.get("CACHE_TTL_SECONDS", "3600")),
        ),
    )


def handler(event: dict, context: Any) -> dict:
    """The function AWS calls."""
    request_id.set(context.aws_request_id)
    return _handler().handle(event)
