"""Connections to AWS. Sign-in comes from the AWS CLI login (or the Lambda role)."""

from typing import Any

from iras_doc_rag.settings import get_settings


def aws_client(service: str) -> Any:
    # Imported here: boto3 is in the optional `aws` dependency group.
    import boto3
    from botocore.config import Config

    # "adaptive" waits and tries again when AWS says we are sending too much.
    # The long read timeout is for agentic answers, which can take minutes.
    config = Config(retries={"mode": "adaptive", "max_attempts": 5}, read_timeout=300)
    return boto3.client(service, region_name=get_settings().aws_region, config=config)


def aws_setting(name: str) -> str:
    """An AWS resource id from the environment, or a clear message saying how to get it."""
    value = getattr(get_settings(), name)
    if not value:
        raise RuntimeError(
            f"{name.upper()} is not set. Copy it from `terraform output` in infra/aws to .env."
        )
    return value
