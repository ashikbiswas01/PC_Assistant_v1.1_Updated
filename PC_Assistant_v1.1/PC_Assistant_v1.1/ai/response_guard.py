"""
Post-generation response guard for JARVIS companion replies.

Enforces the absolute addressing law:
- Never address Ashik with আপনি / তুই / বস / Boss / Sir / রে / অ্যাই forms.
Applies light deterministic corrections; does not invent full new replies.
"""

from __future__ import annotations

import re
from typing import Tuple


# Patterns that must not appear when addressing the user.
_FORBIDDEN_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    # Formal আপনি paradigm → তুমি paradigm
    (re.compile(r"আপনি"), "তুমি"),
    (re.compile(r"আপনাকে"), "তোমাকে"),
    (re.compile(r"আপনার"), "তোমার"),
    (re.compile(r"আপনাদের"), "তোমাদের"),
    # তুই paradigm → তুমি paradigm
    (re.compile(r"\bতুই\b"), "তুমি"),
    (re.compile(r"\bতোকে\b"), "তোমাকে"),
    (re.compile(r"\bতোর\b"), "তোমার"),
    (re.compile(r"\bতোদের\b"), "তোমাদের"),
    # Hierarchical / servant address
    (re.compile(r"\bBoss\b", re.IGNORECASE), ""),
    (re.compile(r"\bSir\b", re.IGNORECASE), ""),
    (re.compile(r"স্যার"), ""),
    (re.compile(r"(?:^|[\s,।!?])বস(?:[\s,।!?]|$)", re.UNICODE), " "),
]

# Trailing colloquial particles often paired with তুই (not always wrong alone,
# but "রে"/"অ্যাই" as address is banned when used as vocative).
_VOCATIVE_BAN = re.compile(
    r"(?:^|[\s,])(?:রে|অ্যাই|এই\s*ছেলে)(?:[\s,।!?]|$)",
    re.UNICODE,
)

_STOCK_BANS = [
    (re.compile(r"কী\s*করতে\s*বলবেন\??", re.UNICODE), "কী বলবে?"),
    (re.compile(r"আপনার\s*সেবায়?\s*প্রস্তুত", re.UNICODE), "আমি আছি"),
    (re.compile(r"Yes\s*Boss\.?", re.IGNORECASE), "হ্যাঁ!"),
    (re.compile(r"Standing\s*by\.?", re.IGNORECASE), "আমি আছি।"),
    (re.compile(r"Command\s*received\.?", re.IGNORECASE), "ঠিক আছে।"),
]


def contains_forbidden_address(text: str) -> bool:
    t = text or ""
    checks = (
        "আপনি", "আপনার", "আপনাকে",
        "তুই", "তোর", "তোকে",
        "স্যার",
    )
    if any(c in t for c in checks):
        return True
    if re.search(r"\bBoss\b", t, re.IGNORECASE):
        return True
    if re.search(r"\bSir\b", t, re.IGNORECASE):
        return True
    # Standalone বস as address (rough)
    if re.search(r"(?:^|[\s,।])বস(?:[\s,।!?]|$)", t):
        return True
    return False


def sanitize_companion_response(text: str) -> Tuple[str, bool]:
    """
    Return (cleaned_text, changed_flag).
    Deterministic repairs only — never a full canned personality reply.
    """
    if not text:
        return "", False

    original = text
    out = text

    for pattern, repl in _FORBIDDEN_REPLACEMENTS:
        out = pattern.sub(repl, out)

    for pattern, repl in _STOCK_BANS:
        out = pattern.sub(repl, out)

    out = _VOCATIVE_BAN.sub(" ", out)

    # Collapse leftover whitespace / empty punctuation artifacts
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\s+([,।!?])", r"\1", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = out.strip(" \t\r\n")

    # If still clearly servant-tone openers, soften lightly
    out = re.sub(
        r"^(?:Yes[,.]?\s*)+(Boss|Sir)?\s*",
        "",
        out,
        flags=re.IGNORECASE,
    ).strip()

    changed = out != original.strip()
    return out, changed


def guard_response(text: str) -> str:
    """Public helper used by AIEngine / Jarvis / TTS path."""
    cleaned, _ = sanitize_companion_response(text or "")
    return cleaned
