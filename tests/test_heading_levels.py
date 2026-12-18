from iras_doc_rag.ingest.chunkers.heading_levels import heading_level


def test_numbered_sections_and_annexes_are_top_level():
    assert heading_level("5 Qualifying Conditions for Tourist Refund", True) == 1
    assert heading_level("Annex E - GST Category Codes Accepted by IRAS", True) == 1


def test_dots_in_the_number_set_the_depth():
    assert heading_level("3.1 Completed properties", True) == 2
    assert heading_level('3.11 Temporary Occupation Permit ("TOP")', True) == 2
    assert heading_level("6.1.2 Something deeper", True) == 3


def test_unnumbered_headings_and_examples_sit_inside_their_section():
    assert heading_level("How to account for GST?", True) == 2
    assert heading_level("Example 24 (continued)", True) == 3


def test_front_matter_before_the_first_section_is_top_level():
    assert heading_level("Table of Contents", False) == 1
    assert heading_level("Example 1", False) == 1
