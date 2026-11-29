"""Deterministic reading of short commands and a keyword fallback for free text (no-model mode)."""
from __future__ import annotations

from .kb import KB, norm

FILLER = {"ji", "hai", "hain", "bilkul", "ekdum", "to", "toh", "main", "mai", "hoon", "ho", "gaya", "bhi", "jee", "जी", "है", "बिल्कुल"}


def _words(text: str) -> list[str]:
    return norm(text).split()


def _contains(t: str, phrase: str) -> bool:
    return f" {norm(phrase)} " in f" {t} "


def parse_yes_no(kb: KB, text: str, loose: bool = False) -> str | None:
    """'yes' | 'no' | 'unsure' | None. Strict: the whole reply must be yes/no words."""
    t = norm(text)
    if not t:
        return None
    lex = kb.lexicon
    if any(_contains(t, p) for p in lex["unsure_words"]):
        return "unsure"
    yes = {norm(w) for w in lex["yes_words"]}
    no = {norm(w) for w in lex["no_words"]}
    words = [w for w in t.split() if w not in FILLER or w in yes]
    has_yes = any(w in yes for w in words)
    has_no = any(w in no for w in words)
    if has_yes and has_no:
        return None
    if not (has_yes or has_no):
        return None
    if loose:
        if any(w in {norm(q) for q in lex["question_words"]} for w in t.split()) or "?" in text:
            return None  # "nahi, will ka matlab kya hai" is a question, not an answer
        first = words[0] if words else ""
        if first in no:
            return "no"
        if first in yes:
            return "yes"
        return None
    rest = [w for w in words if w not in yes and w not in no]
    if rest or len(words) > 3:
        return None
    return "no" if has_no else "yes"


def parse_nav(kb: KB, text: str) -> str | None:
    """next | repeat | back | stop | help | None, for short walkthrough commands."""
    t = norm(text)
    if not t or len(t.split()) > 4:
        return None
    nav = kb.lexicon["nav_words"]
    for action in ("back", "repeat", "stop", "help", "next"):  # next last: 'haan' is generic
        if any(_contains(t, w) for w in nav[action]):
            return action
    return None


def wants_walk(kb: KB, text: str) -> bool:
    t = norm(text)
    return any(norm(w) in t for w in kb.lexicon["walk_words"])


def wants_handoff(kb: KB, text: str) -> bool:
    t = norm(text)
    return any(_contains(t, w) for w in kb.lexicon["handoff_words"])


def wants_restart(kb: KB, text: str) -> bool:
    t = norm(text)
    return any(_contains(t, w) for w in kb.lexicon["restart_words"])
