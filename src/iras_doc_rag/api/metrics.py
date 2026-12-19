"""Prometheus metrics, served at /metrics."""

from prometheus_client import CollectorRegistry, Counter, Histogram

# An answer takes 5-40 seconds locally; a cached one takes milliseconds.
_SECONDS = (0.01, 0.05, 0.25, 1, 5, 10, 15, 20, 30, 45, 60, 120)


class Metrics:
    def __init__(self) -> None:
        # One registry per app instead of the global one, so tests can create several apps.
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "http_requests_total", "Requests", ["method", "path", "status"], registry=self.registry
        )
        self.request_seconds = Histogram(
            "http_request_seconds",
            "Time to respond",
            ["path"],
            buckets=_SECONDS,
            registry=self.registry,
        )
        self.answers = Counter(
            "rag_answers_total",
            "Answers by outcome: found, not_found, direct or clarify",
            ["outcome"],
            registry=self.registry,
        )
        self.answer_seconds = Histogram(
            "rag_answer_seconds",
            "Time the pipeline took to answer (cache hits excluded)",
            buckets=_SECONDS,
            registry=self.registry,
        )
        self.cache = Counter("rag_cache_total", "Cache lookups", ["result"], registry=self.registry)
        self.masked = Counter(
            "pii_masked_total", "Identifiers masked in requests", ["kind"], registry=self.registry
        )
        self.blocked = Counter(
            "prompt_injection_blocked_total", "Requests blocked", registry=self.registry
        )
