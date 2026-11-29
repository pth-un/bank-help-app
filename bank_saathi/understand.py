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


def understand(kb: KB, text: str) -> dict:
    """Return {slot: value} for everything the sentence clearly says."""
    t = norm(text)
    if not t:
        return {}
    lex, ex = kb.lexicon, kb.lexicon["extract"]
    found: dict[str, str] = {}

    # topic: a locker or a delay is explicit; otherwise a claim about money
    for topic in ("locker", "delayed", "deposit"):
        if _has(t, ex["topic"][topic]):
            found["topic"] = topic
            break

    # bank
    if re.search(r"\bsbi\b|state bank|एसबीआई", t):
        found["bank"] = "SBI"
    elif re.search(BANK_OTHER, t) or _has(t, ["doosra bank", "dusra bank", "another bank", "other bank", "दूसरा बैंक"]):
        found["bank"] = "other"

    # who is claiming. 'I am not the nominee' and 'there is no nominee' are checked before 'nominee'
    if _has(t, lex["not_me_phrases"]):
        found["role"] = "heir"
        found["nominee_exists"] = "yes"
    elif _has(t, lex["no_nominee_phrases"]):
        found["role"] = "heir"
        found["nominee_exists"] = "no"
    elif _has(t, ex["role"]["nominee"]):
        found["role"] = "nominee"
        found["nominee_registered"] = "yes"
    elif _has(t, ex["role"]["heir"]):
        found["role"] = "heir"
    elif _has(t, ex["role"]["survivor"]):
        found["role"] = "survivor"
    if "nominee_exists" not in found and _has(t, ex["nominee_exists"]["yes"]) and found.get("role") != "nominee":
        found["nominee_exists"] = "yes"
    if "topic" not in found and "role" in found:
        found["topic"] = "deposit"  # a nominee, survivor or heir with no mention of a locker or a delay: money in an account

    for slot in ("survivorship", "nominee_alive", "will_exists", "docs_acknowledged"):
        for value in ("no", "yes"):  # 'no X' phrases are more specific, so they win
            if _has(t, ex[slot].get(value, [])):
                found[slot] = value
                break

    if _has(t, ex["conflict"]["none"]):
        found["conflict"] = "none"
    elif _has(t, ex["conflict"]["court_order"]):
        found["conflict"] = "court_order"
    elif _has(t, ex["conflict"]["heirs_dispute"]):
        found["conflict"] = "heirs_dispute"

    amount = parse_amount(text)
    if amount is not None:
        found["amount_under_limit"] = "yes" if amount < LIMIT_RUPEES else "no"
    days = parse_days(text)
    if days is not None and found.get("topic", "delayed") == "delayed" and ("delay" in t or "din" in t or "days" in t or "दिन" in t or "mahine" in t or "महीने" in t):
        found["delay_over_15"] = "yes" if days > 15 else "no"
    return found


def match_option(kb: KB, slot: str, text: str) -> str | None:
    """For a multiple-choice question: which option does a short reply name? None if unclear or ambiguous."""
    words = kb.lexicon.get("options", {}).get(slot)
    if not words:
        return None
    t = norm(text)
    questions = {norm(q) for q in kb.lexicon["question_words"]}
    if "?" in text or any(w in questions for w in t.split()):
        return None  # "nahi, will ka matlab kya hai?" is a question, not an answer
    hits = [v for v, ws in words.items() if _has(t, ws)]
    if slot == "conflict" and len(hits) > 1 and "none" in hits:
        hits.remove("none")  # 'no, the family disagrees' is a dispute
    return hits[0] if len(hits) == 1 else None
