import json

from iras_doc_rag.config import load_config
from iras_doc_rag.eval.ablation import STEPS, build_report


def save(folder, recall=None, **answers):
    folder.mkdir()
    if recall is not None:
        summary = {"overall": {"strict": {"recall@5": recall, "mrr": 0.5, "ndcg@5": 0.5}}}
        (folder / "retrieval_summary.json").write_text(json.dumps(summary))
    if answers:
        seconds = answers.pop("seconds", None)
        summary = {"overall": answers} | ({"seconds_per_question": seconds} if seconds else {})
        (folder / "answers_summary.json").write_text(json.dumps(summary))


def row(report, config, section):
    lines = report.split(f"## {section}")[1].split("\n## ")[0].splitlines()
    line = next(x for x in lines if x.startswith(f"| {config} |"))
    return [cell.strip() for cell in line.strip("|").split("|")]


def test_every_step_has_a_config_and_builds_on_an_earlier_step():
    seen = set()
    for step in STEPS:
        assert load_config(f"configs/{step.config}.yaml").name == step.config
        assert not step.compared_to or step.compared_to in seen
        seen.add(step.config)


def test_report_shows_scores_changes_and_gaps(tmp_path):
    save(tmp_path / "baseline", recall=0.75, citation_recall=0.5)
    save(tmp_path / "docling", recall=0.8, citation_recall=0.75, source_recall=0.9, seconds=4.2)
    report = build_report(tmp_path)

    assert row(report, "baseline", "Retrieval")[2:] == ["0.75", "0.50", "0.50"]
    # Old results have no source_recall (strict recall@5 is the same number) and no time.
    assert row(report, "baseline", "Answers")[-3:] == ["0.75", "-", "-"]
    assert row(report, "docling", "Answers")[-3:] == ["0.90", "-", "4.2"]
    changes = row(report, "docling", "Change per step")
    assert changes == ["docling", "baseline", "-", "+0.25", "+0.15"]
    # Not evaluated: shown as gaps, not as zeros; the agent has no retrieval row at all.
    assert set(row(report, "hybrid", "Answers")[2:]) == {"-"}
    assert "| agent |" not in report.split("## Answers")[0]
