"""The agent's steps. Each method reads the state and returns only the fields it changes.

Every LLM decision has a safe fallback for when a small local model returns unusable JSON:
search instead of guessing a route, keep the question as it is, keep all chunks. One bad
reply then costs some quality, never the whole answer.
"""

import logging
import re
from dataclasses import replace

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from openai import ContentFilterFinishReasonError, LengthFinishReasonError
from pydantic import BaseModel, ValidationError

from iras_doc_rag.agent import prompts
from iras_doc_rag.agent.state import (
    AgentState,
    GradeReply,
    GroundingReply,
    RequeryReply,
    RewriteReply,
    RouteReply,
    SubQuestion,
    merge_sources,
)
from iras_doc_rag.config import AgentConfig
from iras_doc_rag.models import SearchFilter, SearchHit, SourceDoc
from iras_doc_rag.rag import NOT_FOUND, citations_from_markers, format_sources, is_not_found
from iras_doc_rag.retrieval.retriever import Retriever

logger = logging.getLogger(__name__)

# The reply was cut off, refused, or not valid for the schema. Connection errors are not
# listed on purpose: if the model is unreachable the request should fail, not fall back.
BAD_REPLY = (
    ValidationError,
    OutputParserException,
    LengthFinishReasonError,
    ContentFilterFinishReasonError,
)


class AgentNodes:
    def __init__(
        self,
        retriever: Retriever,
        writer: BaseChatModel,
        decider: BaseChatModel,
        guides: list[SourceDoc],
        limits: AgentConfig,
    ):
        self.retriever = retriever
        self.writer = writer  # writes the answer (free text)
        self.decider = decider  # routing, rewriting, grading, checking (JSON)
        self.limits = limits
        self.guide_ids = {g.id for g in guides}
        self.guide_list = "\n".join(f"- {g.id}: {g.title}. {g.notes}" for g in guides)

    # --- planning -------------------------------------------------------------------

    def route(self, state: AgentState) -> dict:
        """Decide whether to search, reply directly, or ask the user to clarify."""
        reply = self._decide(
            RouteReply, prompts.ROUTE.format(guides=self.guide_list), _conversation(state)
        )
        # Search when unsure: no usable decision, or nothing to say to the user.
        if reply is None or not reply.reply.strip() or reply.route == "retrieve":
            return {"route": "retrieve", "steps": ["route: retrieve"]}
        return {
            "route": reply.route,
            "text": reply.reply.strip(),
            "steps": [f"route: {reply.route}"],
        }

    def rewrite(self, state: AgentState) -> dict:
        """Make the question self-contained and split it into parts to search for."""
        system = prompts.REWRITE.format(guides=self.guide_list, max_parts=self.limits.max_parts)
        reply = self._decide(RewriteReply, system, _conversation(state))
        question = (reply.standalone_question.strip() if reply else "") or state["question"]

        parts = []
        for part in reply.parts[: self.limits.max_parts] if reply else []:
            if text := part.question.strip():
                # Guide ids the model made up would match no chunk, so drop them.
                guides = tuple(g for g in part.guides if g in self.guide_ids)
                parts.append(SubQuestion(question=text, query=text, guides=guides))
        parts = parts or [SubQuestion(question=question, query=question)]
        return {
            "standalone_question": question,
            "parts": parts,
            "searches": 0,
            "drafts": 0,
            "steps": [f"rewrite: {question}", *(f"  part: {_describe(p)}" for p in parts)],
        }

    # --- retrieval ------------------------------------------------------------------

    def search(self, state: AgentState) -> dict:
        """Search for every part that has no relevant chunks yet."""
        filters = state["filters"]
        parts = [p if p.relevant else self._search_part(p, filters) for p in state["parts"]]
        return {"parts": parts, "searches": state["searches"] + 1}

    def _search_part(self, part: SubQuestion, filters: SearchFilter) -> SubQuestion:
        # The agent's guide choice may narrow the filter but never widen it: if the user asked
        # for other guides than the agent picked, the user's choice stands.
        allowed = filters.source_ids
        guides = tuple(g for g in part.guides if not allowed or g in allowed)
        if guides:
            filters = replace(filters, source_ids=guides)
        hits = self.retriever.retrieve(part.query, filters=filters)
        return replace(part, candidates=tuple(hits))

    def grade(self, state: AgentState) -> dict:
        """Mark the chunks that help answer their part. A part with none is searched again."""
        parts, steps = [], []
        for part in state["parts"]:
            if not part.relevant:
                relevant = self._relevant(part)
                part = replace(part, relevant=relevant, lead_ins=self._lead_ins(relevant))
                pages = ", ".join(
                    f"{h.chunk.source_id} p{h.chunk.page_start}" for h in part.relevant
                )
                steps.append(
                    f"grade: {len(part.relevant)} of {len(part.candidates)} relevant for "
                    f"'{part.query}'" + (f" ({pages})" if pages else "")
                )
            parts.append(part)
        return {
            "parts": parts,
            "sources": merge_sources(parts, self.limits.max_sources),
            "steps": steps,
        }

    def _relevant(self, part: SubQuestion) -> tuple[SearchHit, ...]:
        if not part.candidates:
            return ()
        excerpts = format_sources(list(part.candidates))
        reply = self._decide(
            GradeReply,
            prompts.GRADE,
            [HumanMessage(f"Excerpts:\n\n{excerpts}\n\nQuestion: {part.question}")],
        )
        if reply is None:
            return part.candidates
        keep = set(reply.relevant)
        return tuple(h for n, h in enumerate(part.candidates, start=1) if n in keep)

    def _lead_ins(self, hits: tuple[SearchHit, ...]) -> tuple[SearchHit, ...]:
        found = ((self.retriever.lead_in(h.chunk), h.score) for h in hits)
        return tuple(SearchHit(chunk=chunk, score=score) for chunk, score in found if chunk)

    def requery(self, state: AgentState) -> dict:
        """Reword the query of every part that found nothing, and search all guides for it."""
        parts, steps = [], []
        for part in state["parts"]:
            if not part.relevant:
                tried = (*part.tried, part.query)
                earlier = "\n".join(f"- {q}" for q in tried)
                reply = self._decide(
                    RequeryReply,
                    prompts.REQUERY,
                    [HumanMessage(f"Question: {part.question}\nEarlier queries:\n{earlier}")],
                )
                query = (reply.query.strip() if reply else "") or part.question
                # The guide may have been the wrong guess, so the retry drops that filter.
                part = replace(part, query=query, guides=(), tried=tried)
                steps.append(f"requery: {query}")
            parts.append(part)
        return {"parts": parts, "steps": steps}

    # --- answering ------------------------------------------------------------------

    def generate(self, state: AgentState) -> dict:
        """Write the answer, or correct the last draft if the grounding check rejected it."""
        request = (
            f"Sources:\n\n{format_sources(state['sources'])}\n\n"
            f"Question: {state['standalone_question']}"
        )
        if state.get("problems"):
            problems = "\n".join(f"- {p}" for p in state["problems"])
            request += "\n\n" + prompts.REGENERATE.format(answer=state["text"], problems=problems)
        reply = self.writer.invoke([SystemMessage(prompts.GENERATE), HumanMessage(request)])
        draft = state["drafts"] + 1
        return {
            "text": str(reply.content).strip(),
            "drafts": draft,
            "steps": [f"generate: draft {draft} from {len(state['sources'])} chunks"],
        }

    def check(self, state: AgentState) -> dict:
        """Check the draft against its sources."""
        # Cheap check first: the reader can't verify an answer without valid citations.
        if not citations_from_markers(state["text"], state["sources"]):
            count = len(state["sources"])
            problem = (
                "No sentence cites a valid source. Add the number of the source used to each "
                f"sentence. Valid numbers: {', '.join(f'[{n}]' for n in range(1, count + 1))}."
            )
            return {"grounded": False, "problems": [problem], "steps": ["check: no citations"]}

        reply = self._decide(
            GroundingReply,
            prompts.CHECK,
            [
                HumanMessage(
                    f"Sources:\n\n{format_sources(state['sources'])}\n\n"
                    f"Question: {state['standalone_question']}\n\nAnswer:\n{state['text']}"
                )
            ],
        )
        if reply is None:  # no verdict: keep the answer, but don't claim it was verified
            return {"grounded": None, "problems": [], "steps": ["check: no verdict"]}
        # Small models also report "the guides don't say X" as unsupported. That is a correct
        # remark in an answer, so it is no reason to reject it.
        problems = [
            f'"{u.statement}": {u.reason}'
            for u in reply.unsupported
            if not _is_missing_remark(u.statement, state["text"])
        ]
        if reply.grounded or (reply.unsupported and not problems):
            return {"grounded": True, "problems": [], "steps": ["check: grounded"]}
        problems = problems or ["Some statements are not supported by the sources."]
        return {
            "grounded": False,
            "problems": problems,
            "steps": [f"check: not grounded: {'; '.join(problems)}"],
        }

    def not_found(self, state: AgentState) -> dict:
        return {"text": NOT_FOUND, "steps": ["not found"]}

    # --- choosing the next step -------------------------------------------------------

    def after_route(self, state: AgentState) -> str:
        return "rewrite" if state["route"] == "retrieve" else "end"

    def after_grade(self, state: AgentState) -> str:
        missing = any(not p.relevant for p in state["parts"])
        if missing and state["searches"] < self.limits.max_searches:
            return "requery"
        # Out of retries: answer the parts that were found, if any.
        return "generate" if state["sources"] else "not_found"

    def after_generate(self, state: AgentState) -> str:
        return "end" if is_not_found(state["text"]) else "check"

    def after_check(self, state: AgentState) -> str:
        if state["grounded"] is not False:
            return "end"
        return "generate" if state["drafts"] < self.limits.max_drafts else "not_found"

    # --- helpers --------------------------------------------------------------------

    def _decide[T: BaseModel](
        self, schema: type[T], system: str, messages: list[BaseMessage]
    ) -> T | None:
        """Ask for a JSON reply matching `schema`. None = the reply was unusable."""
        model = self.decider.with_structured_output(schema, method="json_schema")
        try:
            return model.invoke([SystemMessage(system), *messages])
        except BAD_REPLY as e:
            logger.warning("Unusable %s from the model: %s", schema.__name__, type(e).__name__)
            return None


def _conversation(state: AgentState) -> list[BaseMessage]:
    """Earlier turns and the latest question, as one message.

    Sent as a transcript, not as real chat turns: otherwise small models tend to continue
    the conversation instead of doing the routing or rewriting task.
    """
    turns = [f"{t['role']}: {t['content']}" for t in state.get("history") or []]
    earlier = "Conversation so far:\n" + "\n".join(turns) + "\n\n" if turns else ""
    return [HumanMessage(f"{earlier}Latest message from the user:\n{state['question']}")]


_MISSING = re.compile(
    r"\b(guides?|sources?)\b.*\b(do|does|did) not\b|\bnot (found|stated|covered|specified|in)\b",
    re.IGNORECASE,
)


def _is_missing_remark(statement: str, answer: str) -> bool:
    """True if the checker merely quoted the answer saying something is not in the guides.

    It must be a quote: an objection in the checker's own words ("the sources do not say the
    rate is 8%") reads the same but is a real problem.
    """
    return bool(_MISSING.search(statement)) and statement.strip(" .\"'") in answer


def _describe(part: SubQuestion) -> str:
    return part.query + (f" [{', '.join(part.guides)}]" if part.guides else "")
