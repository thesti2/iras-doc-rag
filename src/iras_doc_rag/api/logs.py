"""JSON logging: one object per line, each with the id of the request it belongs to.

Question and answer texts are never logged. Masking can miss a name, and logs are often kept
longer and read by more people than the data itself.
"""

import json
import logging
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime

# Set by the request middleware; follows the request into worker threads.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id.get(),
            # Extra fields: logger.info("request", extra={"fields": {...}})
            **getattr(record, "fields", {}),
        }
        if record.exc_info and record.exc_info[0]:
            kind, _, tb = record.exc_info
            # The type and the code location, but not the message: it can quote user input.
            entry["error"] = kind.__name__
            entry["traceback"] = "".join(traceback.format_tb(tb))
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    _quiet_libraries()


def use_json_format() -> None:
    """The same format, but keep the handlers: Azure Functions collects logs through its own."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in root.handlers:
        handler.setFormatter(JsonFormatter())
    _quiet_libraries()


def _quiet_libraries() -> None:
    # We already log each request, with more detail than these do.
    for name in ("uvicorn.access", "httpx", "httpx2", "httpcore", "openai", "azure"):
        logging.getLogger(name).setLevel(logging.WARNING)
