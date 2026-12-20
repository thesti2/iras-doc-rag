"""Rules every pipeline follows for its answers: "not found" reply, numbered sources, disclaimer."""

import re

from iras_doc_rag.models import Citation, SearchHit

NOT_FOUND = "Not found in the guides."

DISCLAIMER = (
    "General information from IRAS e-Tax Guides, not tax advice. "
    "Check the cited guide or ask IRAS before acting on it."
)


def format_sources(hits: list[SearchHit]) -> str:
    blocks = []
    for i, hit in enumerate(hits, start=1):
        c = hit.chunk
        section = " > ".join(c.section_path)
        header = f"[{i}] {c.title}" + (f" | {section}" if section else "") + f" | p. {c.page_start}"
        blocks.append(f"{header}\n{c.text}")
    return "\n\n".join(blocks)


def citations_from_markers(text: str, hits: list[SearchHit]) -> list[Citation]:
    """Turn [n] markers in the answer into citations, in order of first use."""
    used: list[int] = []
    for match in re.finditer(r"\[(\d+(?:\s*,\s*\d+)*)\]", text):
        for n in match.group(1).split(","):
            idx = int(n) - 1
            if 0 <= idx < len(hits) and idx not in used:
                used.append(idx)
    return [
        Citation(
            source_id=hits[i].chunk.source_id,
            title=hits[i].chunk.title,
            page_start=hits[i].chunk.page_start,
            page_end=hits[i].chunk.page_end,
            section=" > ".join(hits[i].chunk.section_path),
            marker=i + 1,
            edition=hits[i].chunk.edition,
            is_latest=hits[i].chunk.is_latest,
        )
        for i in used
    ]


def is_not_found(text: str) -> bool:
    """True when the answer is a refusal, i.e. it starts with the "not found" reply.

    Only the start counts: a model may also mention the phrase inside a partial answer
    ("...the threshold is not found in the guides, but the deadline is 1 Apr 2028 [2]"),
    and that is still an answer with citations.
    """
    return text.strip().lower().startswith(NOT_FOUND.rstrip(".").lower())
