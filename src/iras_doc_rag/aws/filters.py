"""Translate our SearchFilter to the knowledge base's filter format.

The field names are the ones written by aws/ingest.py (`guide_metadata`).
"""

from iras_doc_rag.aws.ingest import date_number, yes_no
from iras_doc_rag.models import SearchFilter


def to_aws_filter(filters: SearchFilter) -> dict | None:
    """None = search everything."""
    conditions = []
    if filters.latest_only:
        conditions.append({"equals": {"key": "is_latest", "value": yes_no(True)}})
    if filters.source_ids:
        conditions.append({"in": {"key": "guide_id", "value": list(filters.source_ids)}})
    if filters.tax_types:
        conditions.append({"in": {"key": "tax_type", "value": list(filters.tax_types)}})
    if filters.published_from:
        value = date_number(filters.published_from)
        conditions.append({"greaterThanOrEquals": {"key": "published_date", "value": value}})
    if filters.published_to:
        value = date_number(filters.published_to)
        conditions.append({"lessThanOrEquals": {"key": "published_date", "value": value}})

    if len(conditions) > 1:  # AWS refuses "andAll" with a single condition
        return {"andAll": conditions}
    return conditions[0] if conditions else None
