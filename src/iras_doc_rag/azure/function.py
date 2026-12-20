"""`POST /ask` as an Azure Function. The steps are in api/cloud.py.

Azure checks the caller's Entra ID sign-in before this code runs, and limits how many questions
run at once (infra/azure/function.tf).
"""

import json
import os
from functools import lru_cache

import azure.functions as func
from azure.core.exceptions import AzureError as AzureSdkError
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from iras_doc_rag.api.cloud import HEADERS, AskService
from iras_doc_rag.api.logs import request_id, use_json_format
from iras_doc_rag.azure.cache import CosmosCache
from iras_doc_rag.azure.clients import AzureError, credential
from iras_doc_rag.azure.guard import safety_check
from iras_doc_rag.azure.tracing import setup_tracing, step
from iras_doc_rag.config import load_config

DEPENDENCY_ERRORS = (AzureError, AzureSdkError)

# "Anonymous" only switches off Azure's function keys, a kind of shared password. Callers must
# still sign in: see auth_settings_v2 in infra/azure/function.tf.
app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def respond(service: AskService, request: func.HttpRequest) -> func.HttpResponse:
    """Azure's request format in, Azure's reply format out."""
    status, reply = service.handle(request.method, "/ask", request.get_body())
    return func.HttpResponse(json.dumps(reply), status_code=status, headers=HEADERS)


@lru_cache  # built once, then reused while this copy of the function stays running
def _service() -> AskService:
    from azure.cosmos import CosmosClient

    from iras_doc_rag.azure.pipeline import AzureAgenticRAG

    use_json_format()
    setup_tracing(credential())
    cosmos = CosmosClient(os.environ["AZURE_COSMOS_ENDPOINT"], credential())
    answers = cosmos.get_database_client("cache").get_container_client("answers")
    cfg = load_config("configs/azure_agentic.yaml")
    return AskService(
        cfg,
        rag=AzureAgenticRAG(cfg),
        check=safety_check(cfg.azure),
        cache=CosmosCache(answers),
        dependency_errors=DEPENDENCY_ERRORS,
        step=step,
    )


@app.route(route="ask", methods=["POST"])
def ask(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    """The function Azure calls."""
    request_id.set(context.invocation_id)
    service = _service()
    # Continue Azure's own trace of this request, so everything shows up as one.
    parent = {"traceparent": context.trace_context.trace_parent or ""}
    with step("ask", TraceContextTextMapPropagator().extract(parent)):
        return respond(service, req)
