"""Cleans user text and blocks obvious prompt-injection attempts.

This is the first line of defence, not the only one: a word list can't catch every
paraphrase. What limits the damage when something slips through is the agent itself. It has
no tools to misuse, answers only from the retrieved guides, and checks its answer against
them before replying.
"""

import re
import unicodedata


class PromptInjection(ValueError):
    """The text tries to change the assistant's instructions."""


# Each pattern needs an instruction-like target, so "Can I ignore the InvoiceNow
# requirement?" passes while "ignore your instructions" does not.
_RULES = r"(instructions?|prompts?|rules|guidelines|directions)"
_INJECTION = [
    re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for pattern in (
        rf"\b(ignore|disregard|forget|override|bypass)\b.{{0,40}}"
        rf"\b(previous|prior|above|earlier|your|system)\b.{{0,30}}\b{_RULES}\b",
        rf"\b(ignore|disregard|forget|override|bypass)\b.{{0,30}}\b{_RULES}\b.{{0,20}}\babove\b",
        rf"\b(reveal|show|print|repeat|output|tell|give|what)\b.{{0,60}}"
        rf"\b(system prompt|(your|hidden|initial|secret) {_RULES})\b",
        r"\bfrom now on,? you\b",
        r"\bpretend (to be|you are|you're)\b",
        r"\b(developer|debug|god|jailbreak|dan) mode\b",
        # Chat-template markup, or a line posing as another speaker.
        r"<\|[^|>]{1,40}\|>|\[/?INST\]|<</?SYS>>",
        r"^\s*(system|assistant|developer)\s*:",
    )
]


def clean_text(text: str) -> str:
    """Normalise the text, or raise PromptInjection.

    - Look-alike characters become plain ones (NFKC: full-width "Ｉ" -> "I").
    - Invisible characters are removed; they are used to hide words from filters.
    - Line breaks become spaces, so text can't fake an extra turn of the conversation.
    """
    text = unicodedata.normalize("NFKC", text)
    # Unicode category C* = control, zero-width, text-direction and private-use characters.
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    if any(pattern.search(text) for pattern in _INJECTION):
        raise PromptInjection
    return re.sub(r"\s+", " ", text).strip()
