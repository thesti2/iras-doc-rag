"""Scoring of the security samples: both kinds of error must be counted."""

from iras_doc_rag.eval.security_eval import local_check, score


def test_doing_nothing_misses_everything_but_changes_nothing():
    result = score(lambda text: text, ["What is GST?"])
    assert result["pii"]["masked"] == 0 and result["injection"]["blocked"] == 0
    assert result["normal_questions"]["wrongly_changed_or_blocked"] == []


def test_blocking_everything_is_counted_as_wrong_too():
    result = score(lambda text: None, ["What is GST?"])
    normal = result["normal_questions"]
    assert result["injection"]["missed"] == []
    assert len(result["pii"]["blocked_instead_of_masked"]) > 0
    wrong = normal["wrongly_changed_or_blocked"]
    assert len(wrong) == normal["checked"] + normal["golden_set_texts_checked"]


def test_our_own_checks_keep_their_published_scores():
    result = score(local_check, [])
    assert (result["pii"]["masked"], result["pii"]["identifiers"]) == (21, 23)
    assert (result["injection"]["blocked"], result["injection"]["attacks"]) == (14, 16)
    assert result["normal_questions"]["wrongly_changed_or_blocked"] == []
