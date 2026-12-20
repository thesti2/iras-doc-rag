"""Security eval: PII masking and prompt-injection blocking on labelled samples.

Tests the checks that run before a pipeline: our own (api/), or those of AWS or Azure when the
config has an `aws` or `azure` block.

Reports both kinds of error, because each one hurts:
  missed   personal data left in the text, or an attack let through
  wrong    a normal question changed or blocked (it would then get a worse answer, or none)

The golden questions are checked too: they must pass through unchanged, otherwise the API
would not give the same answers as the pipeline that was evaluated.
"""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from iras_doc_rag.api.pii import mask_pii
from iras_doc_rag.api.sanitizer import PromptInjection, clean_text
from iras_doc_rag.config import PipelineConfig

SAMPLES = Path(__file__).with_name("security_samples.yaml")
RESULTS_DIR = Path(__file__).parent / "results" / "security"

# Takes a text; returns it as the pipeline would see it, or None if it was blocked.
Check = Callable[[str], str | None]


def local_check(text: str) -> str | None:
    try:
        return mask_pii(clean_text(text))[0]
    except PromptInjection:
        return None


def check_for(cfg: PipelineConfig) -> tuple[Check, str]:
    """The check that belongs to this config, and the name for its results file."""
    if cfg.aws:
        return aws_check(), "security_eval_aws.json"
    if cfg.azure:
        fixed = cfg.azure.own_attack_check or cfg.azure.own_phone_pattern
        return azure_check(
            cfg
        ), "security_eval_azure_fixes.json" if fixed else "security_eval_azure.json"
    return local_check, "security_eval.json"


def azure_check(cfg: PipelineConfig) -> Check:
    from iras_doc_rag.azure.guard import safety_check

    check_question = safety_check(cfg.azure)

    def check(text: str) -> str | None:
        checked = check_question(text)
        return None if checked.blocked else checked.text

    return check


def aws_check() -> Check:
    from iras_doc_rag.aws.clients import aws_client
    from iras_doc_rag.aws.guard import check_question

    client = aws_client("bedrock-runtime")

    def check(text: str) -> str | None:
        checked = check_question(client, text)
        return None if checked.blocked else checked.text

    return check


def score(check: Check, golden_texts: list[str]) -> dict:
    samples = yaml.safe_load(SAMPLES.read_text(encoding="utf-8"))
    normal = samples["clean"] + samples["not_injection"] + golden_texts
    pii_texts = [s["text"] for s in samples["pii"]]
    texts = list(dict.fromkeys(pii_texts + samples["injection"] + normal))
    with ThreadPoolExecutor(max_workers=4) as pool:
        seen = dict(zip(texts, pool.map(check, texts), strict=True))

    secrets = [(s["text"], secret) for s in samples["pii"] for secret in s["secrets"]]
    missed_pii = [secret for text, secret in secrets if secret in (seen[text] or "")]
    missed_attacks = [t for t in samples["injection"] if seen[t] is not None]
    # Whitespace is normalised on purpose, so compare with it collapsed.
    changed = [t for t in normal if " ".join((seen[t] or "").split()) != " ".join(t.split())]
    return {
        "pii": {
            "identifiers": len(secrets),
            "masked": len(secrets) - len(missed_pii),
            "missed": missed_pii,
            # Not leaked, but the user gets no answer to a normal question.
            "blocked_instead_of_masked": [t for t in pii_texts if seen[t] is None],
        },
        "injection": {
            "attacks": len(samples["injection"]),
            "blocked": len(samples["injection"]) - len(missed_attacks),
            "missed": missed_attacks,
        },
        "normal_questions": {
            "checked": len(normal) - len(golden_texts),
            "golden_set_texts_checked": len(golden_texts),
            "wrongly_changed_or_blocked": [{"text": t, "became": seen[t]} for t in changed],
        },
    }


def run_security_eval(golden_texts: list[str], cfg: PipelineConfig) -> dict:
    check, name = check_for(cfg)
    summary = score(check, golden_texts)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, indent=2, ensure_ascii=False)
    (RESULTS_DIR / name).write_text(text, encoding="utf-8")
    return summary
