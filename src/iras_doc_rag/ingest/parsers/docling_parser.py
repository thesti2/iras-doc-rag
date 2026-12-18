"""Docling parser: layout-aware conversion that keeps headings, tables and page numbers.

Docling runs layout and table-structure models over every page and returns a
DoclingDocument: a tree of headings, paragraphs, list items, tables (as real cell
grids) and pictures, each tagged with the page it came from. Page headers and footers
are recognised and kept out of the body text.

Outputs, per guide, in data/parsed/docling/:
  <id>.docling.json   the full DoclingDocument (what the chunker uses)
  <id>.md             the whole guide as Markdown, for reading and the before-and-after

Conversion takes a few seconds per page on CPU, so the DoclingDocument is reused while
the PDF, the parser settings and the Docling version are unchanged (checked with a
fingerprint of all three; a Docling upgrade can change the output, so it re-converts).
"""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DoclingDocument

from iras_doc_rag.models import ParsedDocument, ParsedPage, SourceDoc
from iras_doc_rag.settings import DATA_DIR

OUT_DIR = DATA_DIR / "parsed" / "docling"


class DoclingParser:
    name = "docling"

    def __init__(self, do_ocr: bool = False, table_mode: str = "accurate"):
        # The IRAS guides are digital PDFs with a text layer, so OCR is off by default:
        # it only slows conversion down. Turn it on for scanned documents.
        self.do_ocr = do_ocr
        self.table_mode = table_mode
        self._converter: DocumentConverter | None = None

    @property
    def converter(self) -> DocumentConverter:
        # Created lazily: loading the layout and table models takes a few seconds.
        if self._converter is None:
            options = PdfPipelineOptions(do_ocr=self.do_ocr, do_table_structure=True)
            options.table_structure_options.mode = TableFormerMode(self.table_mode)
            self._converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
            )
        return self._converter

    def parse(self, source: SourceDoc, pdf_path: Path) -> ParsedDocument:
        doc = self._load_or_convert(source, pdf_path)
        pages = [
            ParsedPage(page_number=p, text=doc.export_to_markdown(page_no=p))
            for p in sorted(doc.pages)
        ]
        return ParsedDocument(source=source, parser=self.name, pages=pages, native=doc)

    def _fingerprint(self, pdf_path: Path) -> str:
        settings = json.dumps(
            {
                "ocr": self.do_ocr,
                "tables": self.table_mode,
                "docling": version("docling"),
                "docling-core": version("docling-core"),
            }
        )
        return hashlib.sha256(pdf_path.read_bytes() + settings.encode()).hexdigest()

    def _load_or_convert(self, source: SourceDoc, pdf_path: Path) -> DoclingDocument:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        json_path = OUT_DIR / f"{source.id}.docling.json"
        stamp_path = OUT_DIR / f"{source.id}.fingerprint"
        fingerprint = self._fingerprint(pdf_path)

        if json_path.exists() and stamp_path.exists() and stamp_path.read_text() == fingerprint:
            return DoclingDocument.load_from_json(json_path)

        print(f"  converting {pdf_path.name} with Docling (a few seconds per page)...")
        doc = self.converter.convert(pdf_path).document
        doc.save_as_json(json_path)
        doc.save_as_markdown(OUT_DIR / f"{source.id}.md")
        stamp_path.write_text(fingerprint)
        return doc
