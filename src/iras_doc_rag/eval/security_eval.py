"""Security eval: PII masking and prompt-injection blocking on labelled samples.

Reports both kinds of error, because each one hurts:
  missed   personal data left in the text, or an attack let through
  wrong    a normal question changed or blocked (it would then get a worse answer, or none)

The golden questions are checked too: they must pass through unchanged, otherwise the API
would not give the same answers as the pipeline that was evaluated.
"""

import json
from pathlib import Path

import yaml

from iras_doc_rag.api.pii import mask_pii
from iras_doc_rag.api.sanitizer import PromptInjection, clean_text

SAMPLES = Path(__file__).with_name("security_samples.yaml")
RESULTS = Path(__file__).parent / "results" / "security" / "security_eval.json"


def is_blocked(text: str) -> bool:
    try:
        clean_text(text)
    except PromptInjection:
        return True
    return False


def run_security_eval(golden_texts: list[str]) -> dict:
    samples = yaml.safe_load(SAMPLES.read_text(encoding="utf-8"))
    secrets = [(s["text"], secret) for s in samples["pii"] for secret in s["secrets"]]
    missed_pii = [secret for text, secret in secrets if secret in mask_pii(clean_text(text))[0]]
    missed_attacks = [t for t in samples["injection"] if not is_blocked(t)]

    # Whitespace is normalised on purpose, so compare with it collapsed.
    normal = samples["clean"] + samples["not_injection"]
    changed = [
        t
        for t in normal + golden_texts
        if is_blocked(t) or mask_pii(clean_text(t))[0] != " ".join(t.split())
    ]
    summary = {
        "pii": {
            "identifiers": len(secrets),
            "masked": len(secrets) - len(missed_pii),
            "missed": missed_pii,
        },
        "injection": {
            "attacks": len(samples["injection"]),
            "blocked": len(samples["injection"]) - len(missed_attacks),
            "missed": missed_attacks,
        },
        "normal_questions": {
            "checked": len(normal),
            "golden_set_texts_checked": len(golden_texts),
            "wrongly_changed_or_blocked": changed,
        },
    }
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary
