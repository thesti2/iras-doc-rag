"""`POST /ask` for the cloud functions, with the same request and reply as the local API.

    check (block injection, mask personal data) -> cache? -> answer -> cache

Used by the AWS Lambda function and the Azure Function. Each one adds its own check, cache and
pipeline, and turns its platform's request format into a call to `AskService.handle`. Question
and answer texts are never logged.
"""

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import ValidationError

from iras_doc_rag.api.cache import AnswerCache
from iras_doc_rag.api.convert import ask_response, search_filter
from iras_doc_rag.api.logs import request_id
from iras_doc_rag.api.schemas import AskRequest
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.sources import load_sources

logger = logging.getLogger("iras_doc_rag.cloud")

MAX_BODY_BYTES = 100_000
HEADERS = {"Content-Type": "application/json", "Cache-Control": "no-store"}


@dataclass
class CheckedQuestion:
    text: str  # with personal data replaced, e.g. "My NRIC is {NRIC}"
    blocked: bool = False
    masked: list[str] = field(default_factory=list)  # kinds of data found, e.g. ["NRIC"]


class ReplyCache(Protocol):
    """Finished JSON replies, shared by all copies of the function."""

    def get(self, key: str) -> dict | None: ...
    def put(self, key: str, reply: dict) -> None: ...


class Blocked(ValueError):
    """The safety check refused the text."""


class AskService:
    def __init__(
        self,
        cfg: PipelineConfig,
        rag: RAGPipeline,
        check: Callable[[str], CheckedQuestion],
        cache: ReplyCache,
        dependency_errors: tuple[type[Exception], ...],  # a cloud service failed: reply 503
        step: Callable[[str], AbstractContextManager] = nullcontext,  # names a step in the trace
    ):
        self.cfg = cfg
        self.rag = rag
        self.check = check
        self.cache = cache
        self.dependency_errors = dependency_errors
        self.step = step
        self.guides = {g.id: g for g in load_sources(cfg.path(cfg.sources))}

    def handle(self, method: str, path: str, body: bytes) -> tuple[int, dict]:
        """One request in; HTTP status and JSON reply out. Errors never show internal details."""
        started = time.perf_counter()
        fields: dict = {}
        try:
            if (method, path) != ("POST", "/ask"):
                status, reply = _error(404, "not_found", "Use POST /ask.")
            else:
                status, reply = self._ask(body, fields)
        except ValidationError as e:
            # Name the field and the problem, not the input.
            problems = "; ".join(
                f"{'.'.join(map(str, p['loc'])) or 'body'}: {p['msg']}" for p in e.errors()
            )
            status, reply = _error(422, "invalid_request", problems)
        except Blocked:
            message = "The text looks like an attempt to change the assistant's instructions."
            message += " Please rephrase your question."
            status, reply = _error(400, "prompt_injection", message)
        except self.dependency_errors:
            logger.exception("dependency failed")
            status, reply = _error(503, "unavailable", "A required service is not available.")
        except Exception:
            logger.exception("unhandled error")
            status, reply = _error(500, "internal_error", "Something went wrong.")

        fields |= {"status": status, "seconds": round(time.perf_counter() - started, 3)}
        logger.info("request", extra={"fields": fields})
        return status, reply

    def _ask(self, raw: bytes, fields: dict) -> tuple[int, dict]:
        if len(raw) > MAX_BODY_BYTES:
            return _error(413, "too_large", "The request body is too large.")
        body = AskRequest.model_validate_json(raw)
        if any(guide not in self.guides for guide in body.filters.guides):
            return _error(422, "invalid_request", "Unknown guide id.")

        # Before anything else, so the cache and the pipeline never see personal data.
        masked: set[str] = set()
        with self.step("safety check"):
            question = self._checked(body.question, masked)
            history = [
                {"role": t.role, "content": self._checked(t.content, masked)} for t in body.history
            ]
        filters = search_filter(self.cfg, body)

        key = AnswerCache.key(question, history, filters)
        with self.step("cache lookup"):
            found = self.cache.get(key)
        cached = found is not None
        if found is None:
            with self.step("answer"):
                answer = self.rag.answer(question, history=history, filters=filters)
            found = ask_response(answer, self.guides, [], False, None).model_dump()
            with self.step("cache save"):
                self.cache.put(key, found)
            fields |= {"steps": len(answer.steps), **answer.usage}

        # These three belong to this request, not to the stored answer.
        reply = found | {
            "masked": sorted(masked),
            "cached": cached,
            "request_id": request_id.get() or "",
        }
        fields |= {k: reply[k] for k in ("route", "found", "grounded", "cached", "masked")}
        fields["sources"] = len(reply["sources"])
        return 200, reply

    def _checked(self, text: str, masked: set[str]) -> str:
        checked = self.check(text)
        if checked.blocked:
            raise Blocked
        masked.update(checked.masked)
        return checked.text


def _error(status: int, code: str, message: str) -> tuple[int, dict]:
    return status, {"error": code, "message": message, "request_id": request_id.get()}
