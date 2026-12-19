"""FastAPI app around the RAG pipeline:  uv run iras-doc-rag serve

  POST /ask      answer a question, with sources
  GET  /guides   the guides that can be searched (ids for the /ask filter)
  GET  /health   200 if every service the pipeline needs responds, otherwise 503
  GET  /metrics  Prometheus metrics

There is no login: the API is meant for this machine or a trusted network. Put it behind a
gateway that handles authentication and rate limits before exposing it further.
"""

import logging
import re
import time
import uuid

import httpx
import openai
import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from iras_doc_rag.api.cache import AnswerCache
from iras_doc_rag.api.health import check_health
from iras_doc_rag.api.logs import request_id
from iras_doc_rag.api.metrics import Metrics
from iras_doc_rag.api.sanitizer import PromptInjection
from iras_doc_rag.api.schemas import AskRequest, AskResponse, Error, Guide, Health, Source
from iras_doc_rag.api.service import Busy, EmptyQuestion, QuestionService
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.models import Citation, SearchFilter
from iras_doc_rag.rag import build_rag
from iras_doc_rag.settings import get_settings
from iras_doc_rag.sources import load_sources

logger = logging.getLogger("iras_doc_rag.api")

MAX_BODY_BYTES = 100_000  # the longest allowed question and history fit easily
_REQUEST_ID = re.compile(r"[\w-]{8,64}")  # anything else could forge or break log lines

# A service the pipeline depends on is down or refuses: the client may try again later.
DEPENDENCY_ERRORS = (
    httpx.HTTPError,
    openai.APIConnectionError,
    openai.APIStatusError,
    psycopg.OperationalError,
)


def create_app(cfg: PipelineConfig, rag: RAGPipeline | None = None) -> FastAPI:
    """Build the app. Tests pass a fake `rag`; normally it is built from the config."""
    settings = get_settings()
    metrics = Metrics()
    guides = {g.id: g for g in load_sources(cfg.path(cfg.sources))}
    service = QuestionService(
        rag=rag or build_rag(cfg),
        metrics=metrics,
        cache=(
            AnswerCache(settings.api_cache_size, settings.api_cache_ttl_seconds)
            if settings.api_cache_ttl_seconds > 0
            else None
        ),
        max_concurrent=settings.api_max_concurrent,
        max_wait_seconds=settings.api_max_wait_seconds,
    )
    app = FastAPI(
        title="IRAS e-Tax Guide assistant",
        description="Answers questions from IRAS e-Tax Guides, with sources. Not tax advice.",
    )

    # --- every request: id, size limit, log line, metrics ------------------------------

    @app.middleware("http")
    async def observe(request: Request, call_next) -> Response:
        started = time.perf_counter()
        given = request.headers.get("x-request-id", "")
        rid = given if _REQUEST_ID.fullmatch(given) else uuid.uuid4().hex
        token = request_id.set(rid)
        try:
            size = request.headers.get("content-length", "0")
            if "transfer-encoding" in request.headers:
                # Sent in chunks without saying how long it is, so the limit can't be checked.
                response = _error(411, "length_required", "Send a Content-Length header.")
            elif not size.isdigit() or int(size) > MAX_BODY_BYTES:
                response = _error(413, "too_large", "The request body is too large.")
            else:
                try:
                    response = await call_next(request)
                except Exception:
                    logger.exception("unhandled error")
                    response = _error(500, "internal_error", "Something went wrong.")

            seconds = time.perf_counter() - started
            # The route's path, not the URL: made-up URLs would each create a new metric.
            route = request.scope.get("route")
            path = getattr(route, "path", "unknown")
            metrics.requests.labels(request.method, path, response.status_code).inc()
            metrics.request_seconds.labels(path).observe(seconds)
            if path not in ("/health", "/metrics") or response.status_code >= 400:
                fields = {
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "seconds": round(seconds, 3),
                    **getattr(request.state, "log_fields", {}),
                }
                logger.info("request", extra={"fields": fields})
            response.headers["X-Request-ID"] = rid
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            request_id.reset(token)

    # --- errors: always the same JSON shape, never internal details ---------------------

    @app.exception_handler(PromptInjection)
    def injection(request: Request, exc: PromptInjection) -> JSONResponse:
        message = "The text looks like an attempt to change the assistant's instructions."
        return _error(400, "prompt_injection", f"{message} Please rephrase your question.")

    @app.exception_handler(EmptyQuestion)
    def empty(request: Request, exc: EmptyQuestion) -> JSONResponse:
        return _error(422, "invalid_request", "The question is empty.")

    @app.exception_handler(Busy)
    def busy(request: Request, exc: Busy) -> JSONResponse:
        response = _error(503, "busy", "Too many questions right now. Please try again shortly.")
        response.headers["Retry-After"] = "30"
        return response

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default reply repeats the input; name only the field and the problem.
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'][1:]) or 'body'}: {e['msg']}" for e in exc.errors()
        )
        return _error(422, "invalid_request", problems)

    def unavailable(request: Request, exc: Exception) -> JSONResponse:
        logger.error("dependency failed", exc_info=exc)
        return _error(503, "unavailable", "A required service is not available.")

    for error_type in DEPENDENCY_ERRORS:
        app.add_exception_handler(error_type, unavailable)

    # --- endpoints ----------------------------------------------------------------------
    # Plain `def`, not `async def`: the pipeline blocks, so FastAPI runs it in a thread.

    errors = {code: {"model": Error} for code in (400, 422, 503)}

    @app.post("/ask", responses=errors)
    def ask(body: AskRequest, request: Request) -> AskResponse:
        unknown = [g for g in body.filters.guides if g not in guides]
        if unknown:
            return _error(422, "invalid_request", "Unknown guide id. See GET /guides.")
        reply = service.ask(
            body.question,
            [t.model_dump() for t in body.history],
            _search_filter(cfg, body),
        )
        answer = reply.answer
        request.state.log_fields = {
            "route": answer.route,
            "found": answer.found,
            "grounded": answer.grounded,
            "cached": reply.cached,
            "masked": reply.masked,
            "sources": len(answer.citations),
        }
        return AskResponse(
            answer=answer.text,
            found=answer.found,
            route=answer.route,
            grounded=answer.grounded,
            sources=[_source(c, guides) for c in answer.citations],
            disclaimer=answer.disclaimer,
            masked=reply.masked,
            cached=reply.cached,
            request_id=request_id.get() or "",
        )

    @app.get("/guides")
    def list_guides() -> list[Guide]:
        return [Guide.model_validate(g, from_attributes=True) for g in guides.values()]

    @app.get("/health", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        checks = check_health(cfg)
        healthy = all(checks.values())
        response.status_code = 200 if healthy else 503
        return Health(status="ok" if healthy else "unavailable", checks=checks)

    @app.get("/metrics", include_in_schema=False)
    def prometheus() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    return app


def _error(status: int, code: str, message: str) -> JSONResponse:
    body = Error(error=code, message=message, request_id=request_id.get())
    return JSONResponse(body.model_dump(), status_code=status)


def _search_filter(cfg: PipelineConfig, body: AskRequest) -> SearchFilter:
    """The config's filter, replaced field by field by what the request sets."""
    default, asked = cfg.retriever.filters(), body.filters
    return SearchFilter(
        latest_only=default.latest_only and not asked.include_superseded,
        source_ids=tuple(asked.guides) or default.source_ids,
        tax_types=tuple(asked.tax_types) or default.tax_types,
        published_from=(
            asked.published_from.isoformat() if asked.published_from else default.published_from
        ),
        published_to=asked.published_to.isoformat() if asked.published_to else default.published_to,
    )


def _source(citation: Citation, guides: dict) -> Source:
    guide = guides.get(citation.source_id)
    return Source(
        marker=citation.marker,
        guide=citation.source_id,
        title=citation.title,
        edition=citation.edition,
        is_latest=citation.is_latest,
        section=citation.section,
        page_start=citation.page_start,
        page_end=citation.page_end,
        # #page=N opens the PDF on the cited page in most browsers.
        url=f"{guide.url}#page={citation.page_start}" if guide else None,
    )
