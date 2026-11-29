"""Deterministic reading of short commands: yes, no, repeat, back, small talk. Forgives spelling slips."""
from __future__ import annotations

import difflib
import re

from .kb import KB, norm

FILLER = {"ji", "hai", "hain", "bilkul", "ekdum", "to", "toh", "main", "mai", "hoon", "ho", "gaya", "bhi", "jee", "please", "pls",
          "it", "is", "i", "think", "the", "that", "this", "so", "then", "जी", "है", "बिल्कुल", "तो", "भी"}


def collapse(w: str) -> str:
    """'haaan' -> 'han', 'yesss' -> 'yes', 'nooo' -> 'no': drop repeated letters so stretched words still match."""
    return re.sub(r"(.)\1+", r"\1", w)


def _words(text: str) -> list[str]:
    return norm(text).split()


def _contains(t: str, phrase: str) -> bool:
    return f" {norm(phrase)} " in f" {t} "


def _vocab(kb: KB, key: str) -> tuple[set[str], list[str]]:
    cache = kb.__dict__.setdefault("_vocab_cache", {})
    if key not in cache:
        words = {collapse(norm(w)) for w in kb.lexicon[key] if " " not in norm(w)}
        cache[key] = (words, sorted(w for w in words if len(w) >= 4 and w.isascii()))
    return cache[key]


def is_word(kb: KB, key: str, word: str) -> bool:
    """Exact match after collapsing repeats, or a close spelling of a word of 4 or more letters ('hnji', 'nahee')."""
    w = collapse(word)
    exact, fuzzy = _vocab(kb, key)
    if w in exact:
        return True
    return len(w) >= 4 and w.isascii() and bool(difflib.get_close_matches(w, fuzzy, n=1, cutoff=0.8))


def parse_yes_no(kb: KB, text: str, loose: bool = False) -> str | None:
    """'yes' | 'no' | 'unsure' | None. Strict: the whole reply is yes/no words (spelling slips forgiven).
    Loose: a longer sentence that clearly leans one way, with no question in it."""
    t = norm(text)
    if not t:
        return None
    lex = kb.lexicon
    if any(_contains(t, p) for p in lex["unsure_words"]):
        return "unsure"
    words = [w for w in t.split() if w not in FILLER] or t.split()  # "ji", "bilkul" alone are answers
    yes_hits = [w for w in words if is_word(kb, "yes_words", w) and not is_word(kb, "no_words", w)]
    no_hits = [w for w in words if is_word(kb, "no_words", w)]
    if bool(yes_hits) == bool(no_hits):
        return None  # none, or both ("haan nahi"): ask again
    rest = [w for w in words if w not in yes_hits and w not in no_hits]
    if loose:
        if any(w in {norm(q) for q in lex["question_words"]} for w in t.split()) or "?" in text:
            return None  # "nahi, will ka matlab kya hai" is a question, not an answer
        return "yes" if yes_hits else "no"
    if rest or len(words) > 4:
        return None
    return "yes" if yes_hits else "no"


def parse_nav(kb: KB, text: str) -> str | None:
    """next | repeat | back | stop | help | None, for short walkthrough commands."""
    t = norm(text)
    if not t or len(t.split()) > 5:
        return None
    nav = kb.lexicon["nav_words"]
    for action in ("back", "repeat", "stop", "help", "next"):  # next last: 'haan' is generic
        if any(_contains(t, w) for w in nav[action]):
            return action
    if parse_yes_no(kb, text) == "yes":
        return "next"  # 'yess', 'hnji', 'ok ji'
    return None


def wants_repeat(kb: KB, text: str) -> bool:
    t = norm(text)
    if not t or len(t.split()) > 7:
        return False
    return any(_contains(t, w) for w in kb.lexicon["repeat_words"])


def wants_back(kb: KB, text: str) -> bool:
    t = norm(text)
    if not t or len(t.split()) > 3:
        return False
    return any(_contains(t, w) for w in kb.lexicon["back_words"])


def smalltalk(kb: KB, text: str) -> str | None:
    """'hello' | 'thanks' | None. Only for short messages that say nothing else."""
    t = norm(text)
    if not t or len(t.split()) > 4:
        return None
    for kind, words in kb.lexicon["smalltalk"].items():
        if any(_contains(t, w) for w in words):
            return kind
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
