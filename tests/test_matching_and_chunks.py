from iras_doc_rag.eval.golden import GoldenSource
from iras_doc_rag.eval.matching import contains_quote, match_source
from iras_doc_rag.ingest.chunkers.recursive import RecursiveChunker
from iras_doc_rag.models import ParsedDocument, ParsedPage, SourceDoc, chunk_for, make_chunk_id

SOURCE = SourceDoc(
    id="guide_a",
    title="Guide A",
    url="https://example.invalid/a.pdf",
    edition=None,
    published_date="2026-01-01",
    tax_type="gst",
    is_latest=True,
)


def test_quote_matching_ignores_layout_and_typography():
    text = "You are 16 years of age\n or above   on the date of the “purchase”"
    assert contains_quote('You are 16 years of age or above on the date of the "purchase"', text)


def test_quote_matching_tolerates_small_extraction_glitches():
    text = "1) You are 16 yeears of age or above on the date of the purchase;"
    assert contains_quote("You are 16 years of age or above on the date of the purchase", text)


def test_quote_matching_rejects_a_different_sentence():
    text = "exceed S$1 million at the end of any calendar quarter"
    assert not contains_quote("exceed S$1 million at the end of any calendar year", text)


def test_chunk_id_is_stable_and_ignores_context():
    chunk = chunk_for(SOURCE, "some text", page_start=3, page_end=3, chunk_index=0)
    assert chunk.chunk_id == make_chunk_id("guide_a", 3, "some text")
    chunk.context = "LLM-written context"
    assert chunk.chunk_id == make_chunk_id("guide_a", 3, "some text")
    assert chunk.embed_text.startswith("LLM-written context")


def test_recursive_chunks_stay_on_one_page_and_carry_metadata():
    doc = ParsedDocument(
        source=SOURCE,
        parser="test",
        pages=[ParsedPage(1, "alpha " * 100), ParsedPage(2, "beta " * 100)],
    )
    chunks = RecursiveChunker(chunk_size=200, chunk_overlap=20).chunk(doc)
    assert {c.page_start for c in chunks} == {1, 2}
    assert all(c.page_start == c.page_end for c in chunks)
    assert all(c.is_latest and c.source_id == "guide_a" for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_match_source_strict_and_lenient():
    chunks = [
        chunk_for(SOURCE, "Spend at least SGD100 (including GST).", 7, 7, 0),
        chunk_for(SOURCE, "Other text on the same page.", 7, 7, 1),
        chunk_for(SOURCE, "Spend at least SGD100 (including GST).", 9, 9, 2),
    ]
    label = GoldenSource(guide="guide_a", page=7, section="5", quote="Spend at least SGD100")
    match = match_source(label, chunks)
    assert match.strict == [chunks[0].chunk_id, chunks[2].chunk_id]
    assert match.lenient == [chunks[0].chunk_id, chunks[1].chunk_id]


def test_quote_matches_a_markdown_table_row():
    table = "| Code | Rate | Description |\n|---|---|---|\n| ZR | 0% | Zero-rated supplies |"
    assert contains_quote("ZR 0% Zero-rated supplies", table)


def test_a_quote_matches_an_html_table_row():
    html = (
        "<table>\n<tr>\n<td>ZR</td>\n<td>0%</td>\n<td>Zero-rated<br>supplies</td>\n</tr>\n</table>"
    )
    assert contains_quote("ZR 0% Zero-rated supplies", html)
    assert not contains_quote("SR 9% Standard-rated supplies", html)
    # A "smaller than" sign is not a tag.
    assert contains_quote(
        "if supplies < $1 million and > $500", "if supplies < $1 million and > $500"
    )
