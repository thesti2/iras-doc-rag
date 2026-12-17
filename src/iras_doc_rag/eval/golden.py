"""Load and validate the golden set (see golden_set.yaml for the format)."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

QuestionType = Literal["simple", "table", "multi_hop", "pronoun", "out_of_scope"]


class GoldenSource(BaseModel):
    guide: str  # source id from data/sources.yaml
    page: int  # PDF page number, 1-based
    section: str
    quote: str


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class GoldenItem(BaseModel):
    id: str
    type: QuestionType
    question: str
    expected_answer: str
    sources: list[GoldenSource] = Field(default_factory=list)
    history: list[Turn] = Field(default_factory=list)

    @property
    def in_scope(self) -> bool:
        return self.type != "out_of_scope"


def load_golden_set(path: str | Path, known_guides: set[str] | None = None) -> list[GoldenItem]:
    with Path(path).open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    items = [GoldenItem.model_validate(q) for q in data["questions"]]

    ids = [i.id for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError("Golden set has duplicate question ids")
    for item in items:
        if item.in_scope and not item.sources:
            raise ValueError(f"{item.id}: in-scope questions need at least one source")
        if not item.in_scope and item.sources:
            raise ValueError(f"{item.id}: out-of-scope questions must not list sources")
        for src in item.sources:
            if known_guides is not None and src.guide not in known_guides:
                raise ValueError(f"{item.id}: unknown guide '{src.guide}'")
    return items
