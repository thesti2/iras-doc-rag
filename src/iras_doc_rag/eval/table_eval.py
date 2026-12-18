"""Loading eval: how well a parser extracts tables, against eval/table_samples.yaml.

Each reference table is a grid of cells (header row + body rows) typed from the PDF.
A parser's output is scored against it in the ways that suit the parser:

  Grid parsers (Docling: real table structure, one grid per detected table)
    cell_precision / cell_recall / cell_f1
                    extracted cells vs reference cells, by text (position ignored)
    row_accuracy    share of reference rows that come out as one row with every cell
                    in the right column
    teds            Tree-Edit-Distance-based Similarity (0-1): structure and cell text
                    together, the standard table-recognition score

  Text parsers (PyPDF: plain page text, no table structure)
    cell_recall     share of reference cells whose text appears in the page text
    row_accuracy    share of reference rows whose cells appear together and in order
    (precision, F1 and TEDS need a grid, so they are not defined for plain text)

Cell text is compared after the same normalisation as golden-set quotes (case, spacing,
typographic punctuation), with bullets and line breaks ignored and a small number of
character edits allowed (PDF glitches, footnote markers).
"""

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from apted import APTED, Config
from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from iras_doc_rag.eval.matching import normalize

Grid = list[list[str]]


# --- reference tables ------------------------------------------------------------------


@dataclass
class ReferenceTable:
    id: str
    guide: str
    pages: list[int]
    title: str
    header: list[str]
    rows: Grid
    notes: str = ""

    @property
    def grid(self) -> Grid:
        return [self.header, *self.rows]


def load_reference_tables(path: Path) -> list[ReferenceTable]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    tables = []
    for t in data["tables"]:
        pages = t["page"] if isinstance(t["page"], list) else [t["page"]]
        table = ReferenceTable(
            t["id"], t["guide"], pages, t["title"], t["header"], t["rows"], t.get("notes", "")
        )
        if any(len(row) != len(table.header) for row in table.rows):
            raise ValueError(f"Table {table.id}: every row needs {len(table.header)} cells")
        tables.append(table)
    return tables


# --- text comparison -------------------------------------------------------------------


def squash(text: str) -> str:
    """Normalised text without any whitespace or bullet marks, for layout-proof comparison."""
    return re.sub(r"[\s•▪◦·]", "", normalize(text))


def _max_edits(text: str) -> int:
    """Character edits allowed between two versions of the same text.

    Short cells ("9", "SR", "IBT-118", "1945.00") must match exactly: one character is
    the whole difference between "SR" and "ZR". Longer text may differ by a few
    characters, e.g. a footnote number the parser kept ("Customer UEN 17").
    """
    return 0 if len(text) < 12 else max(2, len(text) // 40)


def same_cell(a: str, b: str) -> bool:
    sa, sb = squash(a), squash(b)
    return sa == sb or Levenshtein.distance(sa, sb) <= _max_edits(max(sa, sb, key=len))


def appears_in(needle: str, haystack: str) -> bool:
    """`needle` occurs in `haystack` (both already squashed), allowing a few edits."""
    if not needle:
        return True
    if needle in haystack:
        return True
    window = fuzz.partial_ratio_alignment(needle, haystack)
    found = haystack[window.dest_start : window.dest_end]
    return Levenshtein.distance(needle, found) <= _max_edits(needle)


# --- scoring a grid (Docling) --------------------------------------------------------------


def _cells(grid: Grid) -> list[str]:
    return [c for row in grid for c in row if squash(c)]


def cell_scores(predicted: Grid, reference: Grid) -> dict:
    """Precision/recall/F1 of non-empty cells, matched one-to-one by text."""
    pred, ref = _cells(predicted), _cells(reference)
    unused = list(pred)
    matched = 0
    for cell in ref:
        for i, candidate in enumerate(unused):
            if same_cell(cell, candidate):
                matched += 1
                del unused[i]
                break
    precision = matched / len(pred) if pred else 0.0
    recall = matched / len(ref) if ref else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"cell_precision": precision, "cell_recall": recall, "cell_f1": f1}


def row_accuracy_grid(predicted: Grid, reference: Grid) -> float:
    """Share of reference rows found intact: same number of cells, each in its column."""
    unused = list(predicted)
    correct = 0
    for row in reference:
        for i, candidate in enumerate(unused):
            if len(candidate) == len(row) and all(map(same_cell, row, candidate, strict=True)):
                correct += 1
                del unused[i]
                break
    return correct / len(reference) if reference else 0.0


class _Node:
    """A node of the HTML-like tree TEDS compares: table > tr > td(text)."""

    def __init__(self, tag: str, text: str = "", children: list[_Node] | None = None):
        self.tag, self.text, self.children = tag, text, children or []


class _TedsConfig(Config):
    def rename(self, a: _Node, b: _Node) -> float:
        if a.tag != b.tag:
            return 1.0
        if a.tag == "td":  # cell text difference, 0 (same) to 1 (completely different)
            return Levenshtein.normalized_distance(squash(a.text), squash(b.text))
        return 0.0

    def children(self, node: _Node) -> list[_Node]:
        return node.children


def _tree(grid: Grid) -> _Node:
    rows = [_Node("tr", children=[_Node("td", cell) for cell in row]) for row in grid]
    return _Node("table", children=rows)


def _size(node: _Node) -> int:
    return 1 + sum(_size(c) for c in node.children)


def teds(predicted: Grid, reference: Grid) -> float:
    """1 - tree edit distance / size of the larger tree (1 = identical tables)."""
    a, b = _tree(predicted), _tree(reference)
    distance = APTED(a, b, _TedsConfig()).compute_edit_distance()
    return 1.0 - distance / max(_size(a), _size(b))


def score_grid(predicted: Grid, reference: Grid) -> dict:
    return {
        **cell_scores(predicted, reference),
        "row_accuracy": row_accuracy_grid(predicted, reference),
        "teds": teds(predicted, reference),
    }


# --- scoring plain text (PyPDF) -------------------------------------------------------------


def score_text(page_text: str, reference: Grid) -> dict:
    """Cell recall and row integrity of plain extracted text."""
    text = squash(page_text)
    cells = _cells(reference)
    cell_recall = sum(appears_in(squash(c), text) for c in cells) / len(cells)
    # A cell merged across columns is repeated in the reference row but printed once
    # in the text, so side-by-side duplicates count once here.
    rows = [[c for i, c in enumerate(row) if i == 0 or c != row[i - 1]] for row in reference]
    rows_ok = sum(appears_in("".join(squash(c) for c in row), text) for row in rows)
    return {"cell_recall": cell_recall, "row_accuracy": rows_ok / len(reference)}


# --- combining per-page tables ---------------------------------------------------------------


def join_pages(page_grids: Sequence[Grid], header: list[str]) -> Grid:
    """Join a table split over pages into one grid, dropping repeated header rows."""
    joined: Grid = []
    for grid in page_grids:
        for row in grid:
            is_header = len(row) == len(header) and all(map(same_cell, row, header, strict=True))
            if is_header and joined:
                continue
            joined.append(row)
    return joined


@dataclass
class TableResult:
    table_id: str
    parser: str
    scores: dict
    predicted: Grid = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# --- running the eval ------------------------------------------------------------------------

TABLE_SAMPLES = Path(__file__).parent / "table_samples.yaml"
GRID_METRICS = ["cell_precision", "cell_recall", "cell_f1", "row_accuracy", "teds"]
TABLE_RESULTS_DIR = Path(__file__).parent / "results" / "tables"


def docling_tables_by_page(doc) -> dict[int, list[Grid]]:
    """Every table Docling found, as cell grids, keyed by page. Merged cells repeat
    their text in every grid position they cover (the same rule as the reference)."""
    by_page: dict[int, list[Grid]] = {}
    for table in doc.tables:
        if not table.prov:
            continue
        grid = [[cell.text for cell in row] for row in table.data.grid]
        by_page.setdefault(table.prov[0].page_no, []).append(grid)
    return by_page


def _precision(grid: Grid, reference: Grid) -> float:
    return cell_scores(grid, reference)["cell_precision"]


def docling_grid_for(ref: ReferenceTable, by_page: dict[int, list[Grid]]) -> Grid:
    """The Docling table(s) matching a reference table, joined over its pages.

    On each page, the table whose cells best match the reference is used (a page can
    hold more than one table, e.g. InvoiceNow p.43).
    """
    page_grids = []
    for page in ref.pages:
        candidates = by_page.get(page, [])
        if candidates:
            page_grids.append(max(candidates, key=lambda g: _precision(g, ref.grid)))
    return join_pages(page_grids, ref.header)


def run_table_eval(docling_dir: Path, raw_dir: Path) -> dict:
    """Score PyPDF and Docling on every reference table; save JSON + a Markdown summary."""
    from docling_core.types.doc import DoclingDocument
    from pypdf import PdfReader

    refs = load_reference_tables(TABLE_SAMPLES)
    docling_docs: dict = {}
    pdfs: dict = {}
    results = []
    for ref in refs:
        if ref.guide not in docling_docs:
            path = docling_dir / f"{ref.guide}.docling.json"
            if not path.exists():
                raise FileNotFoundError(
                    f"{path} is missing: ingest a config with the docling parser first."
                )
            docling_docs[ref.guide] = docling_tables_by_page(DoclingDocument.load_from_json(path))
            pdfs[ref.guide] = PdfReader(raw_dir / f"{ref.guide}.pdf")

        pypdf_text = "\n".join(pdfs[ref.guide].pages[p - 1].extract_text() for p in ref.pages)
        results.append(TableResult(ref.id, "pypdf", score_text(pypdf_text, ref.grid)))

        grid = docling_grid_for(ref, docling_docs[ref.guide])
        # No table found on the reference pages scores zero on everything.
        scores = score_grid(grid, ref.grid) if grid else dict.fromkeys(GRID_METRICS, 0.0)
        results.append(TableResult(ref.id, "docling", scores, grid))

    summary = _summarize(refs, results)
    TABLE_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (TABLE_RESULTS_DIR / "table_eval.json").write_text(
        json.dumps({"summary": summary, "tables": [r.to_dict() for r in results]}, indent=1)
    )
    report = _markdown(refs, results, summary)
    (TABLE_RESULTS_DIR / "table_eval.md").write_text(report, encoding="utf-8")
    return summary


def _summarize(refs: list[ReferenceTable], results: list[TableResult]) -> dict:
    summary = {}
    for parser in ("pypdf", "docling"):
        rows = [r.scores for r in results if r.parser == parser]
        summary[parser] = {k: round(sum(s[k] for s in rows) / len(rows), 3) for k in rows[0]}
    return summary


def _fmt(scores: dict) -> str:
    return " | ".join(f"{scores[k]:.2f}" if k in scores else "-" for k in GRID_METRICS)


def _markdown(refs: list[ReferenceTable], results: list[TableResult], summary: dict) -> str:
    header = "| " + " | ".join(GRID_METRICS) + " |"
    rule = "|---" * len(GRID_METRICS)
    pages = {r.id: ", ".join(map(str, r.pages)) for r in refs}
    lines = [
        "# Table extraction: PyPDF vs Docling",
        "",
        f"Reference tables: `{TABLE_SAMPLES.name}` ({len(refs)} tables). "
        "PyPDF has no table structure, so only cell recall and row accuracy apply to it.",
        "",
        "| table | pages | parser " + header,
        "|---|---|---" + rule + "|",
    ]
    for r in results:
        lines.append(f"| {r.table_id} | {pages[r.table_id]} | {r.parser} | {_fmt(r.scores)} |")
    lines += ["", "**Average**", "", "| parser " + header, "|---" + rule + "|"]
    for parser, scores in summary.items():
        lines.append(f"| {parser} | {_fmt(scores)} |")
    return "\n".join(lines) + "\n"


def write_before_after(guide: str, page: int, docling_dir: Path, raw_dir: Path) -> Path:
    """Side-by-side of PyPDF's plain text and Docling's Markdown for one table page,
    with the table scores of that page. Saved to eval/results/tables/."""
    from docling_core.types.doc import DoclingDocument
    from pypdf import PdfReader

    pypdf_text = PdfReader(raw_dir / f"{guide}.pdf").pages[page - 1].extract_text()
    doc = DoclingDocument.load_from_json(docling_dir / f"{guide}.docling.json")
    docling_md = doc.export_to_markdown(page_no=page)

    saved = json.loads((TABLE_RESULTS_DIR / "table_eval.json").read_text())
    refs = [r for r in load_reference_tables(TABLE_SAMPLES) if r.guide == guide and page in r.pages]
    scores = [t for t in saved["tables"] if t["table_id"] in {r.id for r in refs}]

    lines = [
        f"# Before and after: `{guide}`, PDF page {page}",
        "",
        "PyPDF returns the page as plain text: cells that wrap over several lines are",
        "interleaved, and nothing marks where a row or column starts. Docling detects the",
        "tables and rebuilds them as cell grids (shown here as Markdown tables).",
        "",
        "## Table scores on this page",
        "",
        "| table | parser " + "| " + " | ".join(GRID_METRICS) + " |",
        "|---|---" + "|---" * len(GRID_METRICS) + "|",
    ]
    for t in scores:
        lines.append(f"| {t['table_id']} | {t['parser']} | {_fmt(t['scores'])} |")
    lines += [
        "",
        "## Before: PyPDF",
        "",
        "```text",
        pypdf_text.rstrip(),
        "```",
        "",
        "## After: Docling",
        "",
        docling_md.rstrip(),
        "",
    ]
    out = TABLE_RESULTS_DIR / f"before_after_{guide}_p{page}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
