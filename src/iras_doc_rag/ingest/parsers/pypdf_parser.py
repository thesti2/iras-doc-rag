"""Naive baseline parser: plain text per page with PyPDF.

No headings, no table structure: tables come out as loose lines of text. This is the
"before" in the PyPDF-vs-Docling comparison.
"""

from pathlib import Path

from pypdf import PdfReader

from iras_doc_rag.models import ParsedDocument, ParsedPage, SourceDoc


class PyPDFParser:
    name = "pypdf"

    def parse(self, source: SourceDoc, pdf_path: Path) -> ParsedDocument:
        reader = PdfReader(pdf_path)
        pages = [
            ParsedPage(page_number=i, text=page.extract_text() or "")
            for i, page in enumerate(reader.pages, start=1)
        ]
        return ParsedDocument(source=source, parser=self.name, pages=pages)
