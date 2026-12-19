"""The agentic RAG pipeline: a LangGraph workflow around the Phase 3 retriever.

    route ── direct / clarify ─────────────────────────────────────────> end
      └─ retrieve
    rewrite -> search -> grade ── relevant ──> generate -> check ── grounded ──> end
                 ^         │                      ^          │
                 └ requery ┤ nothing relevant     └──────────┤ not grounded: try again
                           └ out of retries -> not_found <───┘ out of drafts

Every loop has a limit (the config's `agent` block), so a question always ends.
"""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from iras_doc_rag.agent.nodes import AgentNodes
from iras_doc_rag.agent.state import AgentState
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.llm import build_chat_model
from iras_doc_rag.models import Answer, SearchFilter
from iras_doc_rag.rag import citations_from_markers, is_not_found
from iras_doc_rag.retrieval.retriever import Retriever
from iras_doc_rag.sources import load_sources

DISCLAIMER = (
    "General information from IRAS e-Tax Guides, not tax advice. "
    "Check the cited guide or ask IRAS before acting on it."
)

# Longest JSON reply allowed. Without a cap, a small model that gets stuck repeating itself
# would keep going until the context window is full.
DECISION_MAX_TOKENS = 1024


def build_graph(nodes: AgentNodes) -> CompiledStateGraph:
    graph = StateGraph(AgentState)
    graph.add_node("route", nodes.route)
    graph.add_node("rewrite", nodes.rewrite)
    graph.add_node("search", nodes.search)
    graph.add_node("grade", nodes.grade)
    graph.add_node("requery", nodes.requery)
    graph.add_node("generate", nodes.generate)
    graph.add_node("check", nodes.check)
    graph.add_node("not_found", nodes.not_found)

    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", nodes.after_route, {"rewrite": "rewrite", "end": END})
    graph.add_edge("rewrite", "search")
    graph.add_edge("search", "grade")
    graph.add_conditional_edges("grade", nodes.after_grade, ["requery", "generate", "not_found"])
    graph.add_edge("requery", "search")
    graph.add_conditional_edges("generate", nodes.after_generate, {"check": "check", "end": END})
    graph.add_conditional_edges(
        "check",
        nodes.after_check,
        {"generate": "generate", "not_found": "not_found", "end": END},
    )
    graph.add_edge("not_found", END)
    return graph.compile(name="iras-agent")


class AgentRAG:
    def __init__(self, cfg: PipelineConfig):
        if cfg.agent is None:
            raise ValueError(f"Config '{cfg.name}' has no `agent` block")
        guides = load_sources(cfg.path(cfg.sources))
        if cfg.retriever.latest_only:
            guides = [g for g in guides if g.is_latest]
        self.default_filters = cfg.retriever.filters()
        decider_cfg = cfg.llm.model_copy(update={"max_tokens": DECISION_MAX_TOKENS})
        self.graph = build_graph(
            AgentNodes(
                retriever=Retriever.from_config(cfg),
                writer=build_chat_model(cfg.llm),
                decider=build_chat_model(decider_cfg),
                guides=guides,
                limits=cfg.agent,
            )
        )

    def answer(
        self,
        question: str,
        history: list[dict] | None = None,
        filters: SearchFilter | None = None,
    ) -> Answer:
        state = self.graph.invoke(
            {
                "question": question,
                "history": history or [],
                "filters": filters or self.default_filters,
            }
        )
        text, sources = state["text"], state.get("sources", [])
        # Greetings and clarifying questions are replies, not answers from the guides.
        found = state["route"] == "retrieve" and not is_not_found(text)
        return Answer(
            question=question,
            text=text,
            citations=citations_from_markers(text, sources) if found else [],
            hits=sources,
            found=found,
            route=state["route"],
            grounded=state.get("grounded") if found else None,
            disclaimer=DISCLAIMER if found else "",
            steps=state["steps"],
        )
