"""Guided mode: read a free sentence into answers with plain rules, no model.

It only records what the words clearly say. Anything unclear is left for the next question.
"""
from __future__ import annotations

import re

from .guard import DEVANAGARI_DIGITS
from .kb import KB, norm

BANK_OTHER = r"hdfc|icici|axis|pnb|punjab national|canara|baroda|union bank|kotak|idbi|indusind|yes bank|bank of india|central bank|एचडीएफसी|आईसीआईसीआई|पीएनबी|कैनरा"

NUM_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "chhah": 6, "saat": 7, "aath": 8, "nau": 9,
    "das": 10, "gyarah": 11, "barah": 12, "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18, "unnees": 19,
    "bees": 20, "pachees": 25, "tees": 30, "chalis": 40, "pachas": 50, "saath_": 60, "sattar": 70, "assi": 80, "nabbe": 90, "sau": 100,
    "dedh": 1.5, "dhai": 2.5, "adhai": 2.5, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "पंद्रह": 15, "बीस": 20,
    "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "सौ": 100, "डेढ़": 1.5, "ढाई": 2.5,
}
UNITS = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "लाख": 1e5, "crore": 1e7, "crores": 1e7, "karod": 1e7, "करोड़": 1e7, "करोड": 1e7,
         "hazaar": 1e3, "hazar": 1e3, "thousand": 1e3, "हज़ार": 1e3, "हजार": 1e3}
LIMIT_RUPEES = 15 * 1e5


def _has(t: str, phrases: list[str]) -> bool:
    return any(f" {norm(p)} " in f" {t} " for p in phrases)


def parse_amount(text: str) -> float | None:
    """Rupees from phrases like '10 lakh', 'das lakh', 'dedh crore', '50 hazaar'. None if there is no amount."""
    t = norm(text.translate(DEVANAGARI_DIGITS)).split()
    best = None
    for i, w in enumerate(t[:-1]):
        unit = UNITS.get(t[i + 1])
        if not unit:
            continue
        num = None
        if re.fullmatch(r"\d+(?:\.\d+)?", w):
            num = float(w)
        elif w in NUM_WORDS:
            num = float(NUM_WORDS[w])
        if num is not None:
            val = num * unit
            best = val if best is None else max(best, val)
    return best


def parse_days(text: str) -> int | None:
    t = norm(text.translate(DEVANAGARI_DIGITS)).split()
    for i, w in enumerate(t[:-1]):
        if not (re.fullmatch(r"\d+", w) or w in NUM_WORDS):
            continue
        n = int(w) if w.isdigit() else NUM_WORDS[w]
        unit = t[i + 1]
        if unit in ("din", "days", "day", "दिन"):
            return int(n)
        if unit in ("hafte", "hafta", "week", "weeks", "हफ़्ते", "हफ्ते"):
            return int(n * 7)
        if unit in ("mahine", "mahina", "month", "months", "महीने", "महीना"):
            return int(n * 30)
    if any(x in t for x in ("mahine", "mahina", "months", "month", "महीने", "महीना")):
        return 30
    return None


def _fuzzy_has(t: str, phrases: list[str]) -> bool:
    """A one-word keyword of 6 or more letters also matches a close misspelling ('nominy', 'survivar')."""
    import difflib

    singles = [norm(p) for p in phrases if " " not in norm(p) and len(norm(p)) >= 6 and norm(p).isascii()]
    return any(difflib.get_close_matches(w, singles, n=1, cutoff=0.84) for w in t.split() if w.isascii() and len(w) >= 5)


def route_entry(kb: KB, text: str) -> str | None:
    """PRD 8.1: the first sentence picks the entry point only. Legal heir, then joint, then nominee.
    Common misspellings are forgiven."""
    t = norm(text)
    router, typos = kb.lexicon["router"], kb.lexicon.get("typos", {})
    for key in router["order"]:
        if _has(t, router[key]) or _has(t, typos.get(key, [])):
            return key
    for key in router["order"]:
        if _fuzzy_has(t, router[key]):
            return key
    return None


def out_of_scope(kb: KB, text: str) -> bool:
    """PRD 8.1 rule 1a: locker, missing person, NRI or abroad. Goes straight to a person."""
    return _has(norm(text), kb.lexicon["out_of_scope"])


def understand(kb: KB, text: str, have_entry: bool = False, pending: str | None = None) -> dict:
    """Return {slot: value} for what the sentence clearly says: the entry point (until one is set) and the bank.
    No other answer is ever read from a free sentence: the questions decide the path."""
    t = norm(text)
    if not t:
        return {}
    found: dict[str, str] = {}
    if not have_entry:
        entry = route_entry(kb, text)
        if entry:
            found["entry"] = entry
    if re.search(r"\bsbi\b|\bs b i\b|\bsbii\b|state bank|एसबीआई", t):
        found["bank"] = "SBI"
    elif re.search(BANK_OTHER, t) or _has(t, ["doosra bank", "dusra bank", "another bank", "other bank", "दूसरा बैंक"]):
        found["bank"] = "other"
    elif pending == "bank" and re.search(r"\bbank\b|बैंक", t):
        found["bank"] = "other"  # "Punjab and Sind bank": a bank was named and it is not SBI
    return found


def match_answer_phrase(kb: KB, slot: str, text: str) -> str | None:
    """A whole phrase that answers a yes/no question, such as 'koi dispute nahi hai'. 'No' phrases are checked first."""
    phrases = kb.lexicon.get("answers", {}).get(slot)
    if not phrases:
        return None
    t = norm(text)
    questions = {norm(q) for q in kb.lexicon["question_words"]}
    if "?" in text or any(w in questions for w in t.split()):
        return None
    for value in ("no", "yes"):
        if _has(t, phrases.get(value, [])):
            return value
    return None


def match_option(kb: KB, slot: str, text: str) -> str | None:
    """For a multiple-choice question: which option does a short reply name? None if unclear or ambiguous."""
    words = kb.lexicon.get("options", {}).get(slot)
    if not words:
        return None
    t = norm(text)
    questions = {norm(q) for q in kb.lexicon["question_words"]}
    if "?" in text or any(w in questions for w in t.split()):
        return None  # "will ka matlab kya hai?" is a question, not an answer
    hits = [v for v, ws in words.items() if _has(t, ws)]
    return hits[0] if len(hits) == 1 else None
