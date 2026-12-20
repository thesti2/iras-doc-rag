"""Masks personal data in user text: "S1234567D" -> "[NRIC]".

Runs before anything else sees the text, so identifiers never reach the LLM, the OpenAI
embedding call, LangSmith traces, the cache or the logs.

It works by pattern, so it finds identifiers with a fixed shape. It does NOT find names or
street addresses in free text; that needs a language model trained for it (e.g. Microsoft
Presidio), which would also mask guide terms by mistake. `eval-security` measures both
misses and wrong masks.
"""

import re
from collections import Counter


def _is_card_number(match: re.Match) -> bool:
    """Luhn checksum: true for real card numbers, false for 9 in 10 other long numbers."""
    digits = [int(d) for d in match.group() if d.isdigit()][::-1]
    total = sum(digits[0::2]) + sum(sum(divmod(2 * d, 10)) for d in digits[1::2])
    return total % 10 == 0


# Not part of a longer number or word, and not an amount ("$80000000", "SGD 90000000").
_START = r"(?<![\w$.#/-])(?<!\$ )(?<!SGD )"
_END = r"(?![\w/-]|[.,]\d)"

# (label, pattern, extra check). Order matters: the more specific patterns come first.
# A pattern with a group masks only the group, e.g. the name after "my name is".
_PATTERNS: list[tuple[str, re.Pattern, object]] = [
    (label, re.compile(pattern, flags), check)
    for label, pattern, flags, check in (
        ("EMAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", 0, None),
        ("CARD", _START + r"\d(?:[ -]?\d){12,18}" + _END, 0, _is_card_number),
        # NRIC / FIN: a letter, 7 digits, a letter. Masked even with a wrong check letter,
        # because a mistyped NRIC is still personal.
        ("NRIC", r"\b[STFGM]\d{7}[A-Z]\b", re.I, None),
        ("PASSPORT", r"\b[EK]\d{7}[A-Z]\b", re.I, None),
        (
            "PASSPORT",
            r"\bpassport(?: (?:no\.?|number))?(?: is)?[ :#]+([A-Z]{0,2}\d{6,9}[A-Z]?)\b",
            re.I,
            None,
        ),
        # Company identifiers: UEN and GST registration number.
        ("UEN", r"\b(?:\d{8,9}[A-Z]|[TSR]\d{2}[A-Z]{2}\d{4}[A-Z])\b", 0, None),
        ("UEN", r"\bM[A-Z0-9]-?\d{7}-?[A-Z0-9]\b", 0, None),
        # Singapore numbers: 8 digits starting with 3, 6, 8 or 9; then other countries with +.
        ("PHONE", _START + r"(?:\+?65[ -]?)?[3689]\d{3}[ -]?\d{4}" + _END, re.I, None),
        ("PHONE", r"\+\d{1,3}(?:[ -]?\d{2,5}){2,4}" + _END, 0, None),
        ("ADDRESS", r"#\d{2,3}-\d{2,5}\b", 0, None),
        ("ADDRESS", r"\bSingapore \d{6}\b", re.I, None),
        ("NAME", r"\b[Mm]y name is ([A-Z][\w'-]*(?: [A-Z][\w'-]*){0,4})", 0, None),
    )
]


def mask_pii(text: str, only: set[str] | None = None) -> tuple[str, Counter]:
    """The masked text, and how many identifiers of each kind were masked.

    `only` limits it to some labels, for use next to another detector (azure/guard.py).
    """
    counts: Counter = Counter()
    for label, pattern, check in _PATTERNS:
        if only is not None and label not in only:
            continue

        def replace(match: re.Match, label=label, check=check) -> str:
            if check and not check(match):
                return match.group()
            counts[label] += 1
            if match.re.groups:
                before = match.group()[: match.start(1) - match.start()]
                return f"{before}[{label}]"
            return f"[{label}]"

        text = pattern.sub(replace, text)
    return text, counts
