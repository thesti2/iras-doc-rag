from iras_doc_rag.eval.table_eval import (
    cell_scores,
    join_pages,
    row_accuracy_grid,
    score_text,
    teds,
)

REF = [["Code", "Rate"], ["SR", "9%"], ["ZR", "0%"]]


def test_perfect_grid_scores_one():
    assert cell_scores(REF, REF)["cell_f1"] == 1.0
    assert row_accuracy_grid(REF, REF) == 1.0
    assert teds(REF, REF) == 1.0


def test_swapped_columns_keep_cells_but_lose_rows_and_structure():
    swapped = [[b, a] for a, b in REF]
    assert cell_scores(swapped, REF)["cell_f1"] == 1.0  # same cell texts
    assert row_accuracy_grid(swapped, REF) == 0.0  # but not in the right columns
    assert teds(swapped, REF) < 1.0


def test_missing_row_lowers_recall_not_precision():
    scores = cell_scores(REF[:2], REF)
    assert scores["cell_precision"] == 1.0
    assert scores["cell_recall"] == 4 / 6


def test_plain_text_scores_cells_and_row_order():
    text = "Code Rate\nSR 9%\n0% ZR"  # last row scrambled
    scores = score_text(text, REF)
    assert scores["cell_recall"] == 1.0
    assert scores["row_accuracy"] == 2 / 3


def test_join_pages_drops_repeated_header():
    page1 = [["Code", "Rate"], ["SR", "9%"]]
    page2 = [["Code", "Rate"], ["ZR", "0%"]]
    assert join_pages([page1, page2], ["Code", "Rate"]) == REF


def test_short_cells_must_match_exactly():
    assert cell_scores([["SR", "9"]], [["ZR", "0"]])["cell_recall"] == 0.0


def test_long_cells_tolerate_a_footnote_number():
    ref = [["Customer Endpoint Identifier"]]
    assert cell_scores([["Customer Endpoint Identifier 15"]], ref)["cell_recall"] == 1.0


def test_plain_text_counts_a_column_spanning_cell_once():
    ref = [["For the shoes", "For the shoes"], ["IBT-126", "3"]]
    assert score_text("For the shoes\nIBT-126 3", ref)["row_accuracy"] == 1.0
