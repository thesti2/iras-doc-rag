"""The AWS pipeline: Bedrock plans the searches and answers; we check and cite.

    agentic call -> citations as [n] -> check each part -> answer
                          └ none ────────┴ none supported ──> "not found"

Personal data and prompt injection are handled before this, by the Lambda function
(aws/lambda_handler.py), just as the local API does it before our own pipeline.
"""

from concurrent.futures import ThreadPoolExecutor

from iras_doc_rag.answers import DISCLAIMER, NOT_FOUND, citations_from_markers, is_not_found
from iras_doc_rag.aws.agentic import AgenticReply, add_markers, ask_bedrock, split_parts
from iras_doc_rag.aws.clients import aws_client, aws_setting
from iras_doc_rag.aws.filters import to_aws_filter
from iras_doc_rag.aws.guard import is_supported
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.models import Answer, SearchFilter, SearchHit, SourceDoc, chunk_for
from iras_doc_rag.sources import load_sources

# The same rule our own model gets (rag.py). Without it, AWS answers questions outside the guides
# from general knowledge. The API has no separate field for instructions.
RULE = f"""

Answer only from the retrieved documents, not from general knowledge. If they do not contain \
the answer, reply with exactly: {NOT_FOUND}"""


class AWSAgenticRAG:
    def __init__(self, cfg: PipelineConfig):
        if cfg.aws is None:
            raise ValueError(f"Config '{cfg.name}' has no `aws` block")
        self.max_iterations = cfg.aws.max_iterations
        self.top_k = cfg.retriever.top_k
        self.default_filters = cfg.retriever.filters()
        self.guides = {g.id: g for g in load_sources(cfg.path(cfg.sources))}
        self.knowledge_base_id = aws_setting("aws_knowledge_base_id")
        self.bedrock = aws_client("bedrock-agent-runtime")
        self.guardrail = aws_client("bedrock-runtime")

    def answer(
        self,
        question: str,
        history: list[dict] | None = None,
        filters: SearchFilter | None = None,
    ) -> Answer:
        request = self._request(question, history or [], filters or self.default_filters)
        reply = ask_bedrock(self.bedrock, request)
        hits = to_hits(reply, self.guides)
        text = add_markers(reply.answer, reply.citations)
        citations = citations_from_markers(text, hits)
        steps = [*reply.steps, f"{reply.searches} searches, {len(hits)} passages"]

        # Without a citation, AWS found nothing or answered from general knowledge.
        found = grounded = False
        units = 0
        if citations and not is_not_found(reply.answer):
            cited, uncited, units = self._check_parts(question, reply, hits)
            # Shown if the guides back up something it cites; "grounded" only if they back up
            # every part, including sentences without a citation.
            found, grounded = any(cited), all(cited + uncited)
            checks = cited + uncited
            steps.append(f"Grounding check: {sum(checks)} of {len(checks)} parts supported")
        return Answer(
            question=question,
            text=text if found else NOT_FOUND,
            citations=citations if found else [],
            hits=hits,
            found=found,
            grounded=grounded if found else None,
            disclaimer=DISCLAIMER if found else "",
            steps=steps,
            usage={"agentic_calls": 1, "searches": reply.searches, "grounding_units": units},
        )

    def _check_parts(
        self, question: str, reply: AgenticReply, hits: list[SearchHit]
    ) -> tuple[list[bool], list[bool], int]:
        """Do the guides support each part? Results for the cited parts, the uncited parts, and
        the guardrail units billed.
        """
        passages = [h.chunk.text for h in hits]
        parts = split_parts(reply.answer, reply.citations)

        def check(part: tuple[str, list[int]]) -> tuple[bool, int]:
            text, cited = part
            sources = [passages[i] for i in cited]
            supported, units = False, 0
            if sources:
                supported, units = is_supported(self.guardrail, question, text, sources)
            if not supported:
                # AWS sometimes cites the wrong passage for a fact it did find, so try them all.
                supported, more = is_supported(self.guardrail, question, text, passages)
                units += more
            return supported, units

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(check, parts))
        cited = [ok for (_, refs), (ok, _) in zip(parts, results, strict=True) if refs]
        uncited = [ok for (_, refs), (ok, _) in zip(parts, results, strict=True) if not refs]
        return cited, uncited, sum(units for _, units in results)

    def _request(self, question: str, history: list[dict], filters: SearchFilter) -> dict:
        turns = [*history, {"role": "user", "content": question + RULE}]
        search: dict = {"maxNumberOfResults": self.top_k}
        if aws_filter := to_aws_filter(filters):
            search["filter"] = aws_filter
        knowledge_base = {
            "knowledgeBaseId": self.knowledge_base_id,
            "retrievalOverrides": search,
        }
        return {
            "messages": [{"role": t["role"], "content": {"text": t["content"]}} for t in turns],
            "retrievers": [{"configuration": {"knowledgeBase": knowledge_base}}],
            "agenticRetrieveConfiguration": {
                "foundationModelType": "MANAGED",  # AWS picks the model and the reranker
                "rerankingModelType": "MANAGED",
                "maxAgentIteration": self.max_iterations,
            },
            "generateResponse": True,
        }


def to_hits(reply: AgenticReply, guides: dict[str, SourceDoc]) -> list[SearchHit]:
    """AWS's passages as our own chunks, in the same order (citations refer to positions)."""
    hits = []
    for i, result in enumerate(reply.results):
        metadata = result["metadata"]
        # Counted from 1, like a PDF viewer. A whole-document passage has no page of its own,
        # so it points to the start of the guide.
        page = int(metadata.get("_excerpt_page_number", 1))
        text = result["content"].get("text", "").strip()
        chunk = chunk_for(guides[metadata["guide_id"]], text, page, page, chunk_index=i)
        # The final result has no score; keep AWS's order.
        hits.append(SearchHit(chunk, score=1 / (i + 1)))
    return hits
