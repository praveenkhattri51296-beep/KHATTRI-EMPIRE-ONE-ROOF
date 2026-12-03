"""Pure, channel-neutral text checks shared by the content quality gates.

This module reads no channel configuration, source media, credentials, or
runtime state. Importing it is safe for read-only preflights.
"""
from __future__ import annotations

import re

YOU_HOOK_RE = re.compile(r"\byou(?:r|rs|'re|'ve|'ll|'d)?\b", re.IGNORECASE)

# Refuse diagnostic or fear-based claims in viewer-facing packaging. A term
# is allowed inside a clear negative disclaimer ("without armchair diagnosis",
# "no diagnosis"), while an affirmative diagnosis remains a failure.
FEARBAIT_TERMS = (
    "disorder", "disease", "syndrome", "narcissis", "psychopath", "sociopath",
    "mental illness", "cure your", "trauma response", "diagnos",
    "toxic person",
)
FEARBAIT_NEGATORS = frozenset({"no", "not", "never", "without", "anti"})
FEARBAIT_FILLER = frozenset({
    "armchair", "any", "the", "a", "an", "cheap", "fake", "false", "quick",
    "instant", "lazy", "pop", "self", "internet", "amateur",
})


def fearbait_terms(text: str) -> set[str]:
    """Return banned diagnostic terms asserted in ``text``.

    A term counts only when it is not negated. The negator may sit up to two
    short filler words earlier, because "without armchair diagnosis" is a
    disclaimer and "get a diagnosis" is a claim. This intentionally uses a
    small, readable rule rather than one clever regex.
    """
    if not isinstance(text, str) or not text:
        return set()
    words = re.findall(r"[a-z']+", text.casefold())
    hit: set[str] = set()
    for term in FEARBAIT_TERMS:
        term_words = term.split()
        n = len(term_words)
        for i in range(len(words) - n + 1):
            # The final term word is a stem: "diagnos" also catches "diagnosis".
            window = words[i:i + n]
            if window[:-1] != term_words[:-1]:
                continue
            if not window[-1].startswith(term_words[-1]):
                continue
            # Look back up to three tokens for a negator, skipping filler words.
            negated = False
            for back in range(1, 4):
                j = i - back
                if j < 0:
                    break
                token = words[j]
                if token in FEARBAIT_NEGATORS:
                    negated = True
                    break
                if token not in FEARBAIT_FILLER:
                    break
            if not negated:
                hit.add(term)
    return hit
