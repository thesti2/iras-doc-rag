"""Translate our SearchFilter to a filter expression (OData) for Azure AI Search.

The field names are the ones in the index (azure/definitions.py).
"""

from iras_doc_rag.models import SearchFilter


def to_azure_filter(filters: SearchFilter) -> str | None:
    """None = search everything. Example: "is_latest eq 'yes' and tax_type eq 'gst'" """
    conditions = []
    if filters.latest_only:
        conditions.append("is_latest eq 'yes'")
    if filters.source_ids:
        conditions.append(_any_of("guide_id", filters.source_ids))
    if filters.tax_types:
        conditions.append(_any_of("tax_type", filters.tax_types))
    # Dates are text like "2026-03-09", which sorts in date order.
    if filters.published_from:
        conditions.append(f"published_date ge {_quote(filters.published_from)}")
    if filters.published_to:
        conditions.append(f"published_date le {_quote(filters.published_to)}")
    return " and ".join(conditions) or None


def _any_of(field: str, values: tuple[str, ...]) -> str:
    return "(" + " or ".join(f"{field} eq {_quote(v)}" for v in values) + ")"


def _quote(value: str) -> str:
    """Values can come from an API request, so a quote in one must not end the text early."""
    return "'" + value.replace("'", "''") + "'"
