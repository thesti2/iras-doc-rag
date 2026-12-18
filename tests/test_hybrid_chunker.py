from iras_doc_rag.ingest.chunkers.hybrid import HybridDoclingChunker


def _piece(text, tables=(), items=("x",)):
    return {"text": text, "headings": ["Annex E"], "items": list(items), "tables": set(tables)}


def test_split_table_pieces_are_joined_back_into_one():
    chunker = HybridDoclingChunker(max_tokens=64)
    pieces = [
        _piece("Intro paragraph."),
        _piece("| Code | Rate |\n|---|---|\n| SR | 9% |", tables={"#/tables/0"}, items=["t0"]),
        _piece("| ZR | 0% |", tables={"#/tables/0"}, items=["t0"]),
        _piece("| ES33 | - |", tables={"#/tables/0"}, items=["t0"]),
        _piece("Text after the table."),
    ]
    joined = chunker._join_split_tables(pieces)
    assert [p["text"] for p in joined] == [
        "Intro paragraph.",
        "| Code | Rate |\n|---|---|\n| SR | 9% |\n| ZR | 0% |\n| ES33 | - |",
        "Text after the table.",
    ]


def test_different_tables_stay_separate():
    chunker = HybridDoclingChunker(max_tokens=64)
    pieces = [_piece("| a |", tables={"#/tables/0"}), _piece("| b |", tables={"#/tables/1"})]
    assert len(chunker._join_split_tables(pieces)) == 2
