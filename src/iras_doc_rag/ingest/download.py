"""Download the guides listed in data/sources.yaml into data/raw/.

Each PDF is saved as data/raw/<source id>.pdf. A manifest (data/raw/manifest.json)
records the URL, SHA-256 hash, size and download time of each file. IRAS often reuses
the same URL for a new edition, so a changed hash is reported: check the cover page and
update `edition` / `published_date` in sources.yaml when that happens.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from iras_doc_rag.sources import load_sources

USER_AGENT = "iras-doc-rag/0.1 (document downloader)"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download_sources(sources_path: Path, force: bool = False) -> dict:
    sources = load_sources(sources_path)
    raw_dir = sources[0].raw_path.parent if sources else Path("data/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}

    with httpx.Client(
        follow_redirects=True, timeout=60, headers={"User-Agent": USER_AGENT}
    ) as client:
        for src in sources:
            path = src.raw_path
            if path.exists() and not force:
                print(f"skip   {src.id} (already downloaded; use --force to refresh)")
                continue

            response = client.get(src.url)
            response.raise_for_status()
            data = response.content
            if not data.startswith(b"%PDF"):
                raise ValueError(f"{src.id}: {src.url} did not return a PDF")

            digest = _sha256(data)
            previous = manifest.get(src.id, {}).get("sha256")
            path.write_bytes(data)
            manifest[src.id] = {
                "url": src.url,
                "file": path.name,
                "sha256": digest,
                "bytes": len(data),
                "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            status = "CHANGED" if previous and previous != digest else "saved"
            print(f"{status:6} {src.id} ({len(data) / 1024:.0f} KiB)")
            if status == "CHANGED":
                print("       The file changed: confirm edition/published_date on the cover.")

    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest
