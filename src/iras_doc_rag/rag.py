"""Single-step RAG: retrieve the top chunks, then ask the LLM to answer from them only.

Citations are made deterministically: the LLM only marks which numbered source it
used ([1], [2], ...), and the code maps those numbers back to guide + section + page.
The LLM never writes page numbers itself, so it cannot invent them.

`build_rag` picks between this single step and the LangGraph agent (agent/graph.py),
which reuses the source formatting and citation code below.
"""

import re

from langchain_core.messages import HumanMessage, SystemMessage

from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.llm import build_chat_model
from iras_doc_rag.models import Answer, Citation, SearchFilter, SearchHit
from iras_doc_rag.retrieval.retriever import Retriever

NOT_FOUND = "Not found in the guides."

SYSTEM_PROMPT = f"""You answer questions about Singapore tax using ONLY the numbered \
sources from IRAS e-Tax Guides provided by the user.

Rules:
- Use only facts stated in the sources. Do not use outside knowledge.
- After each sentence that uses a source, cite it with its number in square brackets, e.g. [2].
- Quote figures, dates and conditions exactly as written in the sources.
- If the sources do not contain the answer, reply with exactly: {NOT_FOUND}"""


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


class BaselineRAG:
    def __init__(self, cfg: PipelineConfig):
        self.retriever = Retriever.from_config(cfg)
        self.llm = build_chat_model(cfg.llm)

    def answer(
        self,
        question: str,
        history: list[dict] | None = None,
        filters: SearchFilter | None = None,
    ) -> Answer:
        # `history` is ignored: resolving follow-ups ("this scheme") is the agent's job.
        hits = self.retriever.retrieve(question, filters=filters)
        messages = [
            SystemMessage(SYSTEM_PROMPT),
            HumanMessage(f"Sources:\n\n{format_sources(hits)}\n\nQuestion: {question}"),
        ]
        text = str(self.llm.invoke(messages).content).strip()
        found = not is_not_found(text)
        citations = citations_from_markers(text, hits) if found else []
        return Answer(question=question, text=text, citations=citations, hits=hits, found=found)


def build_rag(cfg: PipelineConfig) -> RAGPipeline:
    """The pipeline a config asks for: the agent if it has an `agent` block."""
    if cfg.agent is None:
        return BaselineRAG(cfg)
    from iras_doc_rag.agent.graph import AgentRAG  # here, because it imports this module

    return AgentRAG(cfg)
