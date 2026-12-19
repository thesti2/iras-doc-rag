"""What happens to a question between the HTTP layer and the RAG pipeline.

    clean + block injection -> mask personal data -> cache? -> wait for a free slot -> answer

The order matters: text is cleaned first so invisible characters can't hide an identifier,
and masked before the cache, the pipeline and the trace see it.
"""

import time
from collections import Counter
from dataclasses import dataclass
from threading import BoundedSemaphore

from langsmith import tracing_context

from iras_doc_rag.api.cache import AnswerCache
from iras_doc_rag.api.logs import request_id
from iras_doc_rag.api.metrics import Metrics
from iras_doc_rag.api.pii import mask_pii
from iras_doc_rag.api.sanitizer import PromptInjection, clean_text
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.models import Answer, SearchFilter


class Busy(RuntimeError):
    """No free slot within the waiting time."""


class EmptyQuestion(ValueError):
    """Nothing was left of the question after cleaning."""


@dataclass
class Reply:
    answer: Answer
    masked: list[str]
    cached: bool


class QuestionService:
    def __init__(
        self,
        rag: RAGPipeline,
        metrics: Metrics,
        cache: AnswerCache | None,
        max_concurrent: int = 1,
        max_wait_seconds: float = 60,
    ):
        self.rag = rag
        self.metrics = metrics
        self.cache = cache
        # A local model answers one request at a time. Queueing here, with a limit, is better
        # than letting requests pile up in Ollama until they time out.
        self.slots = BoundedSemaphore(max_concurrent)
        self.max_wait_seconds = max_wait_seconds

    def ask(self, question: str, history: list[dict], filters: SearchFilter) -> Reply:
        question, history, masked = self._prepare(question, history)

        key = AnswerCache.key(question, history, filters)
        answer = self.cache.get(key) if self.cache else None
        cached = answer is not None
        if self.cache:
            self.metrics.cache.labels("hit" if cached else "miss").inc()
        if answer is None:
            answer = self._answer(question, history, filters)
            if self.cache:
                self.cache.put(key, answer)

        outcome = answer.route
        if outcome == "retrieve":
            outcome = "found" if answer.found else "not_found"
        self.metrics.answers.labels(outcome).inc()
        return Reply(answer=answer, masked=sorted(masked), cached=cached)

    def _prepare(self, question: str, history: list[dict]) -> tuple[str, list[dict], Counter]:
        masked: Counter = Counter()

        def prepare(text: str) -> str:
            text, found = mask_pii(clean_text(text))
            masked.update(found)
            return text

        try:
            question = prepare(question)
            # Assistant turns are sent by the client too, so they are no safer than user turns.
            history = [{"role": t["role"], "content": prepare(t["content"])} for t in history]
        except PromptInjection:
            self.metrics.blocked.inc()
            raise
        if not question:  # e.g. only invisible characters
            raise EmptyQuestion
        for kind, count in masked.items():
            self.metrics.masked.labels(kind).inc(count)
        return question, history, masked

    def _answer(self, question: str, history: list[dict], filters: SearchFilter) -> Answer:
        if not self.slots.acquire(timeout=self.max_wait_seconds):
            raise Busy
        try:
            started = time.perf_counter()
            # The request id links a log line to its LangSmith trace.
            with tracing_context(metadata={"request_id": request_id.get()}, tags=["api"]):
                answer = self.rag.answer(question, history=history, filters=filters)
            self.metrics.answer_seconds.observe(time.perf_counter() - started)
            return answer
        finally:
            self.slots.release()
