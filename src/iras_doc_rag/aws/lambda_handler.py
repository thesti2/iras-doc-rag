"""`POST /ask` as an AWS Lambda function. The steps are in api/cloud.py.

AWS checks the caller's signature before this code runs (function URL with IAM sign-in), and
limits how many copies run at once (infra/aws/lambda.tf).
"""

import base64
import json
import os
from functools import lru_cache, partial
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from iras_doc_rag.api.cloud import HEADERS, AskService
from iras_doc_rag.api.logs import request_id, setup_logging
from iras_doc_rag.aws.agentic import AWSError
from iras_doc_rag.aws.cache import DynamoCache
from iras_doc_rag.aws.guard import check_question
from iras_doc_rag.config import load_config

DEPENDENCY_ERRORS = (AWSError, ClientError, BotoCoreError)


def respond(service: AskService, event: dict) -> dict:
    """AWS's request format in, AWS's reply format out."""
    http = event["requestContext"]["http"]
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()
    status, reply = service.handle(http["method"], http["path"], raw)
    return {"statusCode": status, "headers": HEADERS, "body": json.dumps(reply)}


@lru_cache  # built once, then reused while this copy of the function stays running
def _service() -> AskService:
    from iras_doc_rag.aws.clients import aws_client
    from iras_doc_rag.aws.pipeline import AWSAgenticRAG

    setup_logging()
    cfg = load_config("configs/aws_agentic.yaml")
    return AskService(
        cfg,
        rag=AWSAgenticRAG(cfg),
        check=partial(check_question, aws_client("bedrock-runtime")),
        cache=DynamoCache(
            aws_client("dynamodb"),
            table=os.environ["CACHE_TABLE"],
            ttl_seconds=int(os.environ.get("CACHE_TTL_SECONDS", "3600")),
        ),
        dependency_errors=DEPENDENCY_ERRORS,
    )


def handler(event: dict, context: Any) -> dict:
    """The function AWS calls."""
    request_id.set(context.aws_request_id)
    return respond(_service(), event)
