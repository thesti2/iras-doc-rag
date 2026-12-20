"""Single-step RAG: retrieve the top chunks, then ask the LLM to answer from them only.

Citations are made deterministically: the LLM only marks which numbered source it
used ([1], [2], ...), and the code maps those numbers back to guide + section + page.
The LLM never writes page numbers itself, so it cannot invent them.

`build_rag` picks between this single step and the LangGraph agent (agent/graph.py),
which reuses the source formatting and citation code below.
"""

from langchain_core.messages import HumanMessage, SystemMessage

from iras_doc_rag.answers import NOT_FOUND, citations_from_markers, is_not_found
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.interfaces import RAGPipeline
from iras_doc_rag.llm import build_chat_model
from iras_doc_rag.models import Answer, SearchFilter, SearchHit
from iras_doc_rag.retrieval.retriever import Retriever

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
    """The pipeline a config asks for: AWS, our agent, or a single retrieve-then-answer step."""
    if cfg.aws:
        from iras_doc_rag.aws.pipeline import AWSAgenticRAG  # here: boto3 is optional

        return AWSAgenticRAG(cfg)
    if cfg.agent is None:
        return BaselineRAG(cfg)
    from iras_doc_rag.agent.graph import AgentRAG  # here, because it imports this module

    return AgentRAG(cfg)
