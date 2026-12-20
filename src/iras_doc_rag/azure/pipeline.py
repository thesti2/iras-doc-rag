"""The Azure pipeline: agentic retrieval searches and answers; we check and cite.

    agentic call -> citations as [n] -> grounding check -> answer
                          └ none ──────────┴ not grounded ──> "not found"

With `ask_again_without_sources` (configs/azure_fixes.yaml), an answer that cites nothing gets
one more agentic call before it counts as "not found".

Personal data is handled before this, by the Azure Function, just as the local API does it
before our own pipeline.
"""

from openai import ContentFilterFinishReasonError, LengthFinishReasonError, OpenAI, OpenAIError
from pydantic import ValidationError

from iras_doc_rag.answers import DISCLAIMER, NOT_FOUND, citations_from_markers, is_not_found
from iras_doc_rag.azure import definitions
from iras_doc_rag.azure.agentic import (
    ask_knowledge_base,
    count_usage,
    describe,
    to_markers,
)
from iras_doc_rag.azure.clients import (
    AzureError,
    azure_setting,
    knowledge_base_client,
    model_client,
)
from iras_doc_rag.azure.filters import to_azure_filter
from iras_doc_rag.azure.tracing import add_activity, step
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.grounding import CHECK, GroundingReply, check_request, find_problems
from iras_doc_rag.models import Answer, SearchFilter, SearchHit, SourceDoc, chunk_for
from iras_doc_rag.sources import load_sources


class AzureAgenticRAG:
    def __init__(self, cfg: PipelineConfig):
        if cfg.azure is None:
            raise ValueError(f"Config '{cfg.name}' has no `azure` block")
        self.settings = cfg.azure
        self.default_filters = cfg.retriever.filters()
        self.guides = {g.id: g for g in load_sources(cfg.path(cfg.sources))}
        self.knowledge_base = knowledge_base_client(definitions.KNOWLEDGE_BASE)
        self.checker = GroundingChecker(model_client(), azure_setting("azure_chat_deployment"))

    def answer(
        self,
        question: str,
        history: list[dict] | None = None,
        filters: SearchFilter | None = None,
    ) -> Answer:
        request = self._request(question, history or [], filters or self.default_filters)
        hits, text, steps, usage = self._retrieve(request)
        citations = citations_from_markers(text, hits)
        # Azure sometimes writes an answer without citing anything, though the guides have it.
        # Asked again, it nearly always cites. Refusals are not asked again: they cost a call each
        # and are mostly right.
        if self.settings.ask_again_without_sources and not citations and not is_not_found(text):
            steps.append("no citations: asking again")
            hits, text, more_steps, more_usage = self._retrieve(request)
            citations = citations_from_markers(text, hits)
            steps += more_steps
            usage = {key: usage.get(key, 0) + more_usage.get(key, 0) for key in usage | more_usage}

        # Without a citation, Azure found nothing or answered from general knowledge.
        grounded = None
        found = bool(citations) and not is_not_found(text)
        if found:
            with step("grounding check"):
                grounded, note, tokens = self.checker.check(question, text, hits)
            found = grounded is not False
            steps.append(f"grounding check: {note}")
            usage |= tokens
        else:
            steps.append("no answer in the guides" if is_not_found(text) else "no citations")
        return Answer(
            question=question,
            text=text if found else NOT_FOUND,
            citations=citations if found else [],
            hits=hits,
            found=found,
            grounded=grounded if found else None,
            disclaimer=DISCLAIMER if found else "",
            steps=steps,
            usage=usage,
        )

    def _retrieve(self, request: dict) -> tuple[list[SearchHit], str, list[str], dict[str, int]]:
        """One agentic call: the chunks, the answer with [n] markers, the steps and the usage."""
        with step("agentic retrieval"):
            reply = ask_knowledge_base(self.knowledge_base, request)
            add_activity(reply.activity)
        hits = to_hits(reply.references, self.guides)
        text = to_markers(reply.answer, reply.references)
        return hits, text, describe(reply.activity), count_usage(reply.activity)

    def _request(self, question: str, history: list[dict], filters: SearchFilter) -> dict:
        turns = [*history, {"role": "user", "content": question}]
        source = {
            "knowledgeSourceName": definitions.KNOWLEDGE_SOURCE,
            "kind": "searchIndex",
            "includeReferences": True,
            "includeReferenceSourceData": True,  # the chunk texts, for the grounding check
            # Always search the guides, also when the model thinks it knows the answer.
            "alwaysQuerySource": True,
            "failOnError": True,
        }
        if azure_filter := to_azure_filter(filters):
            source["filterAddOn"] = azure_filter
        return {
            "messages": [
                {"role": t["role"], "content": [{"type": "text", "text": t["content"]}]}
                for t in turns
            ],
            "retrievalReasoningEffort": {"kind": self.settings.reasoning_effort},
            "maxRuntimeInSeconds": self.settings.max_runtime_seconds,
            "includeActivity": True,
            "knowledgeSourceParams": [source],
        }


def to_hits(references: list[dict], guides: dict[str, SourceDoc]) -> list[SearchHit]:
    """Azure's references as our own chunks, in the same order (citations refer to positions)."""
    hits = []
    for i, reference in enumerate(references):
        data = reference["sourceData"]
        chunk = chunk_for(
            guides[data["guide_id"]],
            data["chunk"].strip(),
            data["page_start"],
            data["page_end"],
            chunk_index=i,
        )
        # The score is for the sub-question that found the chunk, so keep Azure's own order.
        hits.append(SearchHit(chunk, score=1 / (i + 1)))
    return hits


class GroundingChecker:
    """The same check as our own agent (grounding.py), with the Azure model."""

    def __init__(self, client: OpenAI, deployment: str):
        self.client = client
        self.deployment = deployment

    def check(
        self, question: str, answer: str, hits: list[SearchHit]
    ) -> tuple[bool | None, str, dict[str, int]]:
        """(grounded, what to note in the steps, tokens used). None = no usable verdict."""
        try:
            reply = self.client.chat.completions.parse(
                model=self.deployment,
                messages=[
                    {"role": "system", "content": CHECK},
                    {"role": "user", "content": check_request(question, answer, hits)},
                ],
                response_format=GroundingReply,
            )
        except ValidationError, LengthFinishReasonError, ContentFilterFinishReasonError:
            return None, "no verdict", {}
        except OpenAIError as e:
            raise AzureError(f"The grounding check failed: {e}") from e
        tokens = {
            "check_input_tokens": reply.usage.prompt_tokens,
            "check_output_tokens": reply.usage.completion_tokens,
        }
        verdict = reply.choices[0].message.parsed
        if verdict is None:  # the model refused to judge
            return None, "no verdict", tokens
        problems = find_problems(verdict, answer)
        return not problems, "; ".join(problems) or "grounded", tokens
