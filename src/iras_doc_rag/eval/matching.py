"""Map golden-set labels (guide + page + quote) to the chunk IDs of one run.

Every parser/chunker produces different chunks, so labels are written once as quotes
and resolved here, per run:

  strict   a chunk is relevant if it is from the labelled guide and contains the quote
           (ignoring case, whitespace and typographic punctuation; near-matches allowed)
  lenient  a chunk is relevant if it is from the labelled guide and covers the labelled page

The lenient score shows whether a strict miss is real or caused by the parser scrambling
the quote (e.g. PyPDF reading a table row in the wrong order).
"""

import re
import unicodedata
from dataclasses import asdict, dataclass

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from iras_doc_rag.eval.golden import GoldenItem, GoldenSource
from iras_doc_rag.models import Chunk


# A quote "near-matches" a chunk when the closest stretch of chunk text differs by only a
# few characters (PDF extraction glitches such as a dropped or doubled letter). A different
# word, e.g. "calendar year" vs "calendar quarter", is too many edits and does not count.
def _max_edits(quote: str) -> int:
    return max(2, len(quote) // 40)


_TYPOGRAPHY = str.maketrans(
    {
        "‘": "'", "’": "'", "“": '"', "”": '"',  # curly quotes
        "–": "-", "—": "-", "−": "-",  # dashes and minus
        " ": " ",  # non-breaking space
        "�": "",  # PyPDF's "unknown character" (often a curly quote)
    }
)  # fmt: skip


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TYPOGRAPHY).lower()
    # HTML table syntax (Azure chunks): "<td>ZR</td><td>0%</td>" reads as "ZR 0%". Only real tags
    # and comments, so "< $1 million" stays.
    text = re.sub(r"<!--.*?-->|</?[a-z][^<>]*>", " ", text, flags=re.DOTALL)
    # Markdown table syntax (Docling chunks): "| ZR | 0% |" reads as "ZR 0%".
    text = re.sub(r"\|[\s|:-]*\|", " ", text)  # separator rows like |---|:--|
    text = text.replace("|", " ")
    text = text.replace('"', "").replace("'", "")
    return re.sub(r"\s+", " ", text).strip()


def contains_quote(quote: str, text: str) -> bool:
    q, t = normalize(quote), normalize(text)
    if q in t:
        return True
    # Find the stretch of `t` that best aligns with the quote, widen it to whole words
    # (so "calendar quar" can't pass for "calendar year"), then count the edits.
    window = fuzz.partial_ratio_alignment(q, t)
    start, end = window.dest_start, window.dest_end
    while start > 0 and t[start - 1] != " ":
        start -= 1
    while end < len(t) and t[end] != " ":
        end += 1
    return Levenshtein.distance(q, t[start:end]) <= _max_edits(q)


@dataclass
class SourceMatch:
    """The chunks of one run that count as relevant for one labelled source."""

    guide: str
    page: int
    quote: str
    strict: list[str]  # chunk ids containing the quote
    lenient: list[str]  # chunk ids from the same guide covering the page

    def ids(self, mode: str) -> set[str]:
        return set(self.strict if mode == "strict" else self.lenient)


def match_source(src: GoldenSource, chunks: list[Chunk]) -> SourceMatch:
    same_guide = [c for c in chunks if c.source_id == src.guide]
    return SourceMatch(
        guide=src.guide,
        page=src.page,
        quote=src.quote,
        strict=[c.chunk_id for c in same_guide if contains_quote(src.quote, c.text)],
        lenient=[c.chunk_id for c in same_guide if src.page in c.pages],
    )


def map_labels(items: list[GoldenItem], chunks: list[Chunk]) -> dict[str, list[SourceMatch]]:
    """Golden item id -> one SourceMatch per labelled source."""
    return {item.id: [match_source(s, chunks) for s in item.sources] for item in items}


def mapping_report(mapping: dict[str, list[SourceMatch]]) -> dict:
    """JSON-friendly mapping plus the labels no chunk matched (worth checking by hand)."""
    unmatched = [
        {"question": qid, "guide": m.guide, "page": m.page, "quote": m.quote}
        for qid, matches in mapping.items()
        for m in matches
        if not m.strict
    ]
    return {
        "mapping": {qid: [asdict(m) for m in ms] for qid, ms in mapping.items()},
        "unmatched_strict": unmatched,
    }
