"""One trace per question in Application Insights: what ran, how long it took, how many tokens.

Never the question, the answer or the search queries (Azure writes those from the question).
Without `setup_tracing`, for example in the evals, these functions do nothing.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from azure.core.credentials import TokenCredential
from opentelemetry import trace
from opentelemetry.trace import StatusCode

tracer = trace.get_tracer("iras_doc_rag")

# The only fields copied from Azure's activity log, so a new field can't bring text along.
NUMBERS = ("inputTokens", "outputTokens", "reasoningTokens", "count")

# Automatic tracing of other libraries stays off: it would record addresses and repeat our steps.
LIBRARIES = (
    "azure_sdk",
    "django",
    "fastapi",
    "flask",
    "httpx",
    "httpx2",
    "psycopg2",
    "requests",
    "urllib",
    "urllib3",
)


def setup_tracing(credential: TokenCredential) -> None:
    """Send traces to the address in APPLICATIONINSIGHTS_CONNECTION_STRING."""
    from azure.monitor.opentelemetry import configure_azure_monitor

    configure_azure_monitor(
        credential=credential,
        disable_logging=True,  # Azure Functions already collects our log lines
        disable_metrics=True,
        enable_live_metrics=False,
        enable_performance_counters=False,
        instrumentation_options={name: {"enabled": False} for name in LIBRARIES},
    )


@contextmanager
def step(name: str, context: trace.Context | None = None) -> Iterator[None]:
    """A named, timed step. Steps inside it become its children."""
    # On an error, note only its type: the message can quote the question.
    with tracer.start_as_current_span(
        name, context, record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            yield
        except Exception as e:
            span.set_status(StatusCode.ERROR, type(e).__name__)
            raise


def add_activity(activity: list[dict]) -> None:
    """Azure's own steps inside agentic retrieval, with the times Azure measured."""
    for entry in activity:
        if "startedAt" not in entry or "completedAt" not in entry:
            continue
        numbers = {name: entry[name] for name in NUMBERS if entry.get(name) is not None}
        span = tracer.start_span(
            entry["type"], start_time=_nanoseconds(entry["startedAt"]), attributes=numbers
        )
        span.end(end_time=_nanoseconds(entry["completedAt"]))


def _nanoseconds(time: str) -> int:
    return int(datetime.fromisoformat(time).timestamp() * 1e9)
