"""Load the list of guides from data/sources.yaml."""

from pathlib import Path

import yaml

from iras_doc_rag.models import SourceDoc


def load_sources(path: str | Path) -> list[SourceDoc]:
    with Path(path).open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return [
        SourceDoc(
            id=d["id"],
            title=d["title"],
            url=d["url"],
            edition=d.get("edition"),
            published_date=str(d["published_date"]) if d.get("published_date") else None,
            tax_type=d["tax_type"],
            is_latest=bool(d.get("is_latest", True)),
            notes=d.get("notes", ""),
        )
        for d in data["documents"]
    ]
