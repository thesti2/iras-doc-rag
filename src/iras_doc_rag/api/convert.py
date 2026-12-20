"""Between the HTTP bodies (schemas.py) and the pipeline's own objects (models.py).

Used by the local API and by the cloud functions (cloud.py), so all speak the same format.
"""

from iras_doc_rag.api.schemas import AskRequest, AskResponse, Source
from iras_doc_rag.config import PipelineConfig
from iras_doc_rag.models import Answer, Citation, SearchFilter, SourceDoc


def ask_response(
    answer: Answer,
    guides: dict[str, SourceDoc],
    masked: list[str],
    cached: bool,
    request_id: str | None,
) -> AskResponse:
    return AskResponse(
        answer=answer.text,
        found=answer.found,
        route=answer.route,
        grounded=answer.grounded,
        sources=[_source(c, guides) for c in answer.citations],
        disclaimer=answer.disclaimer,
        masked=masked,
        cached=cached,
        request_id=request_id or "",
    )


def search_filter(cfg: PipelineConfig, body: AskRequest) -> SearchFilter:
    """The config's filter, replaced field by field by what the request sets."""
    default, asked = cfg.retriever.filters(), body.filters
    return SearchFilter(
        latest_only=default.latest_only and not asked.include_superseded,
        source_ids=tuple(asked.guides) or default.source_ids,
        tax_types=tuple(asked.tax_types) or default.tax_types,
        published_from=(
            asked.published_from.isoformat() if asked.published_from else default.published_from
        ),
        published_to=asked.published_to.isoformat() if asked.published_to else default.published_to,
    )


def _source(citation: Citation, guides: dict) -> Source:
    guide = guides.get(citation.source_id)
    return Source(
        marker=citation.marker,
        guide=citation.source_id,
        title=citation.title,
        edition=citation.edition,
        is_latest=citation.is_latest,
        section=citation.section,
        page_start=citation.page_start,
        page_end=citation.page_end,
        # #page=N opens the PDF on the cited page in most browsers.
        url=f"{guide.url}#page={citation.page_start}" if guide else None,
    )
