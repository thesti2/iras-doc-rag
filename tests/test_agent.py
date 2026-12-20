"""The agent's control flow, with a scripted LLM and search (no Ollama or database needed)."""

from types import SimpleNamespace

from iras_doc_rag.agent.graph import build_graph
from iras_doc_rag.agent.nodes import AgentNodes
from iras_doc_rag.agent.state import (
    GradeReply,
    RequeryReply,
    RewriteReply,
    RouteReply,
    SearchPart,
    SubQuestion,
    merge_sources,
)
from iras_doc_rag.config import AgentConfig
from iras_doc_rag.grounding import GroundingReply, Unsupported
from iras_doc_rag.models import SearchFilter, SearchHit, SourceDoc, chunk_for
from iras_doc_rag.rag import NOT_FOUND

GUIDES = [
    SourceDoc("trs", "Tourist guide", "https://example.com/t.pdf", None, "2026-01-01", "gst", True),
    SourceDoc("prop", "Property guide", "https://example.com/p.pdf", None, None, "gst", True),
]


def hit(text: str, guide: SourceDoc = GUIDES[0]) -> SearchHit:
    return SearchHit(chunk=chunk_for(guide, text, 1, 1, 0), score=1.0)


class FakeLLM:
    """Replays replies in order: per schema for decisions, `drafts` for written answers."""

    def __init__(self, replies: dict, drafts: list[str]):
        self.replies = {schema: list(queue) for schema, queue in replies.items()}
        self.drafts = list(drafts)
        self.prompts: list[str] = []

    def with_structured_output(self, schema, method):
        def invoke(messages):
            reply = self.replies[schema].pop(0)
            if reply == "broken":
                schema.model_validate({})  # raises ValidationError, like unusable JSON
            return reply

        return SimpleNamespace(invoke=invoke)

    def invoke(self, messages):
        self.prompts.append(messages[-1].content)
        return SimpleNamespace(content=self.drafts.pop(0))


class FakeRetriever:
    def __init__(self, *results: list[SearchHit]):
        self.results = list(results)
        self.filters = SearchFilter(latest_only=True)
        self.calls: list[tuple[str, SearchFilter]] = []
        self.before: dict[str, SearchHit] = {}  # chunk text -> the chunk before it

    def retrieve(self, query, filters):
        self.calls.append((query, filters))
        return self.results.pop(0)

    def lead_in(self, chunk):
        return self.before[chunk.text].chunk if chunk.text in self.before else None


def run(retriever, replies, drafts=(), question="q?", filters=None, **limits):
    llm = FakeLLM({RouteReply: [RouteReply(route="retrieve", reply="")], **replies}, drafts)
    graph = build_graph(AgentNodes(retriever, llm, llm, GUIDES, AgentConfig(**limits)))
    state = {"question": question, "history": [], "filters": filters or retriever.filters}
    return graph.invoke(state), llm


def plan(*parts: tuple[str, list[str]]) -> RewriteReply:
    return RewriteReply(
        standalone_question="full question?",
        parts=[SearchPart(question=q, guides=g) for q, g in parts],
    )


def rejected(*statements: str) -> GroundingReply:
    unsupported = [Unsupported(statement=s, reason="the source says 10 days") for s in statements]
    return GroundingReply(sources_say="", unsupported=unsupported, grounded=False)


GROUNDED = GroundingReply(sources_say="", unsupported=[], grounded=True)


def test_clarify_replies_without_searching():
    retriever = FakeRetriever()
    state, _ = run(
        retriever, {RouteReply: [RouteReply(route="clarify", reply="Which scheme do you mean?")]}
    )
    assert state["text"] == "Which scheme do you mean?"
    assert retriever.calls == []


def test_each_part_is_searched_in_its_own_guide_and_keeps_the_latest_only_filter():
    a, b = hit("a"), hit("b", GUIDES[1])
    retriever = FakeRetriever([a], [b])
    state, _ = run(
        retriever,
        {
            RewriteReply: [plan(("part a?", ["trs"]), ("part b?", ["prop", "made_up_guide"]))],
            GradeReply: [GradeReply(relevant=[1]), GradeReply(relevant=[1])],
            GroundingReply: [GROUNDED],
        },
        ["A [1]. B [2]."],
    )
    assert retriever.calls == [
        ("part a?", SearchFilter(latest_only=True, source_ids=("trs",))),
        ("part b?", SearchFilter(latest_only=True, source_ids=("prop",))),
    ]
    assert state["sources"] == [a, b]
    assert state["grounded"] is True


def test_the_agent_never_searches_outside_the_guides_the_user_asked_for():
    retriever = FakeRetriever([hit("a")])
    only_trs = SearchFilter(latest_only=True, source_ids=("trs",))
    run(
        retriever,
        {
            RewriteReply: [plan(("q?", ["prop"]))],  # the agent picks another guide
            GradeReply: [GradeReply(relevant=[1])],
            GroundingReply: [GROUNDED],
        },
        ["A [1]."],
        filters=only_trs,
    )
    assert retriever.calls == [("q?", only_trs)]


def test_only_the_part_without_relevant_chunks_is_searched_again_without_its_guide_filter():
    retriever = FakeRetriever([hit("a")], [hit("noise")], [hit("b")])
    state, _ = run(
        retriever,
        {
            RewriteReply: [plan(("part a?", ["trs"]), ("part b?", ["prop"]))],
            GradeReply: [
                GradeReply(relevant=[1]),
                GradeReply(relevant=[]),
                GradeReply(relevant=[1]),
            ],
            RequeryReply: [RequeryReply(query="other words")],
            GroundingReply: [GROUNDED],
        },
        ["A [1]. B [2]."],
    )
    assert retriever.calls[2] == ("other words", SearchFilter(latest_only=True))
    assert len(retriever.calls) == 3
    assert [h.chunk.text for h in state["sources"]] == ["a", "b"]


def test_not_found_after_the_search_limit():
    retriever = FakeRetriever([hit("noise")], [hit("more noise")])
    state, llm = run(
        retriever,
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[]), GradeReply(relevant=[])],
            RequeryReply: [RequeryReply(query="other words")],
        },
        max_searches=2,
    )
    assert state["text"] == NOT_FOUND
    assert llm.prompts == []  # no answer was written


def test_ungrounded_draft_is_rewritten_with_the_reviewer_feedback():
    state, llm = run(
        FakeRetriever([hit("a")]),
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[1])],
            GroundingReply: [
                rejected("It is 30 days"),
                GROUNDED,
            ],
        },
        ["It is 30 days [1].", "It is 10 days [1]."],
    )
    assert state["text"] == "It is 10 days [1]."
    assert '"It is 30 days": the source says 10 days' in llm.prompts[1]


def test_not_found_when_no_draft_is_grounded():
    bad = rejected("x")
    state, _ = run(
        FakeRetriever([hit("a")]),
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[1])],
            GroundingReply: [bad, bad],
        },
        ["wrong [1].", "still wrong [1]."],
        max_drafts=2,
    )
    assert state["text"] == NOT_FOUND


def test_unusable_replies_fall_back_to_the_question_and_all_chunks():
    retriever = FakeRetriever([hit("a"), hit("b")])
    state, _ = run(
        retriever,
        {
            RouteReply: ["broken"],
            RewriteReply: ["broken"],
            GradeReply: ["broken"],
            GroundingReply: ["broken"],
        },
        ["A [1]."],
        question="original?",
    )
    assert retriever.calls == [("original?", SearchFilter(latest_only=True))]
    assert len(state["sources"]) == 2
    assert state["text"] == "A [1]."
    assert state["grounded"] is None  # kept, but not reported as verified


def test_chunks_that_failed_grading_stay_as_support_after_the_relevant_ones():
    rule, definition = hit("You are not a Specified Person"), hit("Specified Person: ...")
    state, _ = run(
        FakeRetriever([rule, definition]),
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[2])],  # the grader missed the rule
            GroundingReply: [GROUNDED],
        },
        ["No [2]."],
    )
    assert state["sources"] == [definition, rule]


def test_the_chunk_before_a_relevant_one_is_added_ahead_of_other_results():
    rule, definition, other = hit("rule"), hit("definition"), hit("other")
    retriever = FakeRetriever([definition, other])
    retriever.before = {"definition": rule}
    state, _ = run(
        retriever,
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[1])],
            GroundingReply: [GROUNDED],
        },
        ["No [2]."],
    )
    assert [h.chunk.text for h in state["sources"]] == ["definition", "rule", "other"]


def check_with(unsupported: list[str], answer: str) -> bool:
    state, _ = run(
        FakeRetriever([hit("a")]),
        {
            RewriteReply: [plan(("q?", []))],
            GradeReply: [GradeReply(relevant=[1])],
            GroundingReply: [rejected(*unsupported)],
        },
        [answer],
        max_drafts=1,
    )
    return state["grounded"]


def test_saying_that_a_part_is_not_in_the_guides_is_not_a_grounding_problem():
    answer = "It is 10% [1]. The guides do not contain the fee."
    assert check_with(["The guides do not contain the fee."], answer) is True
    # The checker's own words are a real objection, even when they sound alike.
    assert check_with(["The sources do not state that it is 10%."], answer) is False
    assert check_with(["The guides do not contain the fee.", "It is 10%"], answer) is False


def test_merge_sources_takes_turns_between_parts_and_drops_duplicates():
    a, b, c, shared, extra = (hit(t) for t in ("a", "b", "c", "shared", "extra"))
    parts = [
        SubQuestion("1", "1", candidates=(a, extra, shared, b), relevant=(a, shared, b)),
        SubQuestion("2", "2", candidates=(shared, c), relevant=(shared, c)),
        SubQuestion("3", "3", candidates=(hit("noise"),)),  # nothing relevant: left out
    ]
    assert merge_sources(parts, limit=3) == [a, shared, c]
    assert merge_sources(parts, limit=9) == [a, shared, c, b, extra]
