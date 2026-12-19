"""Request and response bodies of the API."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
TurnText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class _Request(BaseModel):
    # Reject unknown fields: a misspelt filter would otherwise be ignored without a word.
    model_config = ConfigDict(extra="forbid")


class Turn(_Request):
    role: Literal["user", "assistant"]
    content: TurnText


class Filters(_Request):
    """Narrow the search. Every field is optional."""

    guides: list[str] = Field(default=[], max_length=20, description="Guide ids, see GET /guides")
    tax_types: list[str] = Field(default=[], max_length=20, examples=[["gst"]])
    published_from: date | None = None
    published_to: date | None = None
    include_superseded: bool = Field(
        default=False, description="Also search outdated editions (normally left out)"
    )


class AskRequest(_Request):
    question: Question
    history: list[Turn] = Field(
        default=[], max_length=10, description="Earlier turns, oldest first, for follow-ups"
    )
    filters: Filters = Filters()


class Source(BaseModel):
    marker: int = Field(description="The [n] used for this source in the answer")
    guide: str
    title: str
    edition: str | None
    is_latest: bool
    section: str
    page_start: int
    page_end: int
    url: str | None


class AskResponse(BaseModel):
    answer: str
    found: bool = Field(description="False if the guides don't contain the answer")
    route: str = Field(description="retrieve, direct (small talk) or clarify (a question back)")
    grounded: bool | None = Field(description="Grounding check passed; null if not checked")
    sources: list[Source]
    disclaimer: str
    masked: list[str] = Field(description="Kinds of personal data removed from the request")
    cached: bool
    request_id: str


class Guide(BaseModel):
    id: str
    title: str
    edition: str | None
    published_date: str | None
    tax_type: str
    is_latest: bool
    url: str


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, bool]


class Error(BaseModel):
    error: str
    message: str
    request_id: str | None
