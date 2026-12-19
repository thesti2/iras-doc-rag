"""In-memory cache of answers, so a repeated question doesn't take another ~15 seconds.

Two requests share an answer only if everything that affects it is the same: the question
(ignoring case), the conversation and the filters. The question is already masked at this
point, so no personal data is stored.

Entries expire after a set time, and restarting the API empties the cache. Restart it after
re-ingesting the guides, or old answers are served until they expire.
"""

import hashlib
import json
from dataclasses import asdict
from threading import Lock

from cachetools import TTLCache

from iras_doc_rag.models import Answer, SearchFilter


class AnswerCache:
    def __init__(self, max_size: int, ttl_seconds: float):
        self._items: TTLCache = TTLCache(maxsize=max_size, ttl=ttl_seconds)
        self._lock = Lock()  # requests run in several threads; TTLCache isn't thread-safe

    @staticmethod
    def key(question: str, history: list[dict], filters: SearchFilter) -> str:
        parts = [question.casefold(), history, asdict(filters)]
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()

    def get(self, key: str) -> Answer | None:
        with self._lock:
            return self._items.get(key)

    def put(self, key: str, answer: Answer) -> None:
        with self._lock:
            self._items[key] = answer
