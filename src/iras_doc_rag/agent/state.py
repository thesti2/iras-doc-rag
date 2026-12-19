"""What the agent's steps share (the graph state) and the JSON replies they ask the LLM for."""

import operator
from dataclasses import dataclass
from itertools import zip_longest
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field

from iras_doc_rag.models import SearchFilter, SearchHit

Route = Literal["retrieve", "direct", "clarify"]


@dataclass(frozen=True)
class SubQuestion:
    """One part of the user's question, searched and graded on its own."""

    question: str  # what this part asks; stays fixed while `query` is reworded
    query: str  # the search text
    guides: tuple[str, ...] = ()  # only search these guides (empty = all)
    candidates: tuple[SearchHit, ...] = ()  # latest search results, not graded yet
    relevant: tuple[SearchHit, ...] = ()  # results that passed grading
    lead_ins: tuple[SearchHit, ...] = ()  # the chunk before each relevant one, see merge_sources
    tried: tuple[str, ...] = ()  # queries that found nothing relevant


class AgentState(TypedDict, total=False):
    # Input
    question: str
    history: list[dict]  # earlier turns: {"role": "user" | "assistant", "content": ...}
    filters: SearchFilter  # metadata filter for every search (e.g. latest editions only)

    # Planning
    route: Route
    standalone_question: str  # the question with "it" / "this scheme" spelled out
    parts: list[SubQuestion]
    searches: int  # search rounds done so far

    # Answering
    sources: list[SearchHit]  # chunks shown to the LLM, numbered [1], [2], ...
    text: str  # the current answer (or the direct / clarifying reply)
    drafts: int  # answers generated so far
    problems: list[str]  # what the grounding check objected to in the last draft
    grounded: bool | None  # None = not checked

    # One readable line per step. `operator.add` appends instead of overwriting.
    steps: Annotated[list[str], operator.add]


# --- LLM replies (structured output) ----------------------------------------------------
# Every field is required: strict JSON-schema mode has no optional fields. Field order
# matters too: the model writes the fields top to bottom, so evidence comes before verdict.


class RouteReply(BaseModel):
    route: Route
    reply: str = Field(description="Reply to the user for direct or clarify; empty for retrieve")


class SearchPart(BaseModel):
    question: str = Field(description="A complete question that makes sense on its own")
    guides: list[str] = Field(description="Ids of the guides to search; empty to search all")


class RewriteReply(BaseModel):
    standalone_question: str = Field(description="The user's question, complete without the chat")
    parts: list[SearchPart]


class RequeryReply(BaseModel):
    query: str


class GradeReply(BaseModel):
    relevant: list[int] = Field(description="Numbers of the relevant excerpts; empty if none")


class Unsupported(BaseModel):
    statement: str = Field(description="The statement, copied from the answer")
    reason: str = Field(description="What the sources say instead")


class GroundingReply(BaseModel):
    # Written first, so the model works out the answer itself before it judges the draft.
    sources_say: str = Field(description="The answer to the question according to the sources")
    unsupported: list[Unsupported] = Field(description="Empty if the sources support everything")
    grounded: bool


def merge_sources(parts: list[SubQuestion], limit: int) -> list[SearchHit]:
    """The chunks to answer from, at most `limit`, in this order:

    1. relevant    chunks that passed grading
    2. lead-ins    the chunk before each relevant one, if it is in the same section
    3. supporting  the other results of a search that found something relevant

    2 and 3 are there because a rule is often split over chunks. Example: one chunk lists who
    is a "Specified Person", and the one before it says Specified Persons can NOT claim a
    refund. With only the list, the LLM answers the opposite.

    Within each group the parts take turns (best chunk of each, then second best, ...), so
    every part of the question is represented when the limit cuts the list.
    """
    answered = [p for p in parts if p.relevant]
    unique: dict[str, SearchHit] = {}
    for group in ("relevant", "lead_ins", "candidates"):
        for round_ in zip_longest(*(getattr(p, group) for p in answered)):
            for hit in round_:
                if hit is not None:
                    unique.setdefault(hit.chunk.chunk_id, hit)
    return list(unique.values())[:limit]
