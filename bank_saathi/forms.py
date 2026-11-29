"""Form recognition by code or title (PRD section 13.2). Banks print the same annexes under other labels.

A bare "Annexure A", "B", "C" or "D" is never matched by code: older SBI forms use those letters for other things.
"""
from __future__ import annotations

import re

from .kb import KB, norm

# Codes that are safe on their own (a person types "V" or "I-A" into the form code box).
BARE = {
    "F1": {"v", "i a", "ia"},
    "F2": {"vi", "i b", "ib"},
    "F3": {"vii", "i c", "ic"},
    "F4": {"viii", "i d", "id"},
    "F5": {"ix", "i e", "ie"},
}
# After the word "annex" or "annexure" digits 1 and 2 are the ICICI labels. The bare letters a to e are NOT accepted.
PREFIXED_EXTRA = {"F1": {"1"}, "F2": {"2"}}
TITLES = [
    ("F4", ["letter of disclaimer", "disclaimer", "letter of no objection", "no objection letter"]),
    ("F5", ["affidavit", "declaration by an independent", "declaration on the legal heirs"]),
    ("F3", ["letter of indemnity", "bond of indemnity", "indemnity bond"]),
]
NOT_COVERED = ["opinion report on the surety", "opinion report on surety", "opinion report"]
OLD_SBI = "application form for settlement of claim of deceased constituents"
PREFIX = re.compile(r"^(annexure|annex|form)\s+")


def match_form(kb: KB, text: str) -> dict | None:
    """-> {"form": "F4"} | {"not_covered": True} | {"old_sbi": True} | None."""
    t = norm(text)
    if not t:
        return None
    padded = f" {t} "
    if any(f" {norm(x)} " in padded for x in NOT_COVERED):
        return {"not_covered": True}
    if OLD_SBI in t:
        return {"old_sbi": True}
    for form, phrases in TITLES:
        if any(f" {norm(x)} " in padded for x in phrases):
            return {"form": form}
    code = t
    prefixed = False
    m = PREFIX.match(code)
    if m:
        code, prefixed = code[m.end():], True
    code = code.strip()
    if prefixed and code in {"a", "b", "c", "d", "e"}:
        return None  # "Annexure A" alone is not the nominee claim form
    for form, codes in BARE.items():
        allowed = set(codes) | (PREFIXED_EXTRA.get(form, set()) if prefixed else set())
        if code in allowed:
            return {"form": form}
    return None
