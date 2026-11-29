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


CODE_IN_TEXT = re.compile(r"\b(?:annexure|annex)\s*(viii|vii|vi|v|ix|i\s*[a-e]|1|2)\b")
LETTER_ONLY = re.compile(r"\b(?:annexure|annex)\s*[a-e]\b")
FILLED = re.compile(r"\b\d{10}\b|\b\d{8,}\b|[\w.]+@[\w.]+\.\w{2,}")


def recognise(kb: KB, text: str, confidence: float | None = None) -> dict:
    """Read the OCR text of a photo (never stored). -> {"outcome": matched|unrecognised|filled|unclear|old_sbi|not_covered, "form"?}"""
    t = norm(text or "")
    if len(t) < 20 or (confidence is not None and confidence < 35):
        return {"outcome": "unclear"}
    if len(FILLED.findall(text or "")) >= 2:
        return {"outcome": "filled"}
    m = match_form(kb, t)  # titles and the not-covered / old SBI forms
    if m:
        if m.get("form"):
            return {"outcome": "matched", "form": m["form"]}
        return {"outcome": "old_sbi" if m.get("old_sbi") else "not_covered"}
    for hit in CODE_IN_TEXT.finditer(t):
        found = match_form(kb, "annex " + hit.group(1))
        if found and found.get("form"):
            return {"outcome": "matched", "form": found["form"]}
    return {"outcome": "unrecognised"}
