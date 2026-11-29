"""Deterministic limits around the model: the input guard (before) and the verifier (after)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .kb import KB, norm

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# ---------------------------------------------------------------- input guard


def has_long_digits(text: str) -> bool:
    """6 or more digits in a row, ignoring spaces and dashes between digits."""
    t = text.translate(DEVANAGARI_DIGITS)
    t = re.sub(r"(?<=\d)[\s\-.,]+(?=\d)", "", t)
    return re.search(r"\d{6,}", t) is not None


def decline_topic(kb: KB, text: str) -> str | None:
    """Return the declined topic (balance, otp, ...) or None."""
    t = " " + norm(text) + " "
    t = t.replace(" pin code ", " ").replace(" pincode ", " ").replace(" पिन कोड ", " ")
    for topic, words in kb.topics["decline_words"].items():
        for w in words:
            wn = norm(w)
            if not wn:
                continue
            if all("a" <= ch <= "z" or ch == " " or ch.isdigit() for ch in wn):
                if f" {wn} " in t:
                    return topic
            elif wn in t:
                return topic
    return None


def topic_terms(kb: KB, text: str) -> list[str]:
    """Up to three words from the fixed topic list, else ['other']. Never the raw text."""
    t = " " + norm(text) + " "
    found: list[str] = []
    for w in kb.topics["topic_words"]:
        wn = norm(w)
        if wn and f" {wn} " in t and wn not in found:
            found.append(wn)
        if len(found) == 3:
            break
    return found or ["other"]


# ---------------------------------------------------------------- verifier

# Document and legal terms: if the reply names one, a cited atom must contain it.
TERM_VOCAB = [
    "succession certificate", "probate", "letter of administration", "indemnity", "no-objection", "no objection",
    "legal heir certificate", "death certificate", "passbook", "fd receipt", "pan card", "aadhaar", "passport",
    "driving licence", "voter id", "nrega", "affidavit", "notary", "notarised", "surety", "stamp paper",
    "claim form", "witness", "thumb impression", "cheque book", "atm card", "photograph", "gawaah", "gawah",
    "क्लेम फॉर्म", "क्लेम फ़ॉर्म", "सक्सेशन", "प्रोबेट", "क्षतिपूर्ति", "अनापत्ति", "मृत्यु प्रमाण", "पासबुक", "आधार", "पैन कार्ड", "पासपोर्ट",
    "नोटरी", "शपथ", "गवाह", "अँगूठा", "हलफ़नामा", "उत्तराधिकार",
]

FORBIDDEN_ASK = [
    r"account\s*(number|no\b|num)", r"khata\s*(number|no\b)", r"खाता\s*(नंबर|संख्या)", r"\botp\b", r"\bpin\b",
    r"password", r"\bcvv\b", r"ओटीपी", r"पिन\b", r"पासवर्ड", r"(phone|mobile)\s*(number|no\b)", r"मोबाइल\s*नंबर",
    r"aadhaar\s*(number|no\b)", r"आधार\s*(नंबर|संख्या)",
]
FORBIDDEN_RE = re.compile("|".join(FORBIDDEN_ASK), re.I)
PARA_IN_SAY = re.compile(r"\bparas?\.?\s*\d|\bparagraph\s*\d|RBI/\d{4}|\b\d+\([a-z]\)", re.I)
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
MAX_WORDS = 60
# Roman-script Hindi words that are not English. An English reply must not contain them.
HINGLISH_MARKERS = set("hai hain hoon kya aap aapko aapka bataiye batayein bataiye samajh nahi nahin kripya mein chahiye dijiye kaun kis kahan paisa parivaar sahmati theek".split())
INTERNAL_NAME = re.compile(r"\b[a-z]+_[a-z0-9_]+\b")

INTRO_MAX_WORDS = 25


@dataclass
class Violation:
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


def question_sentence(say: str) -> str:
    parts = [p for p in re.split(r"(?<=[.!?।])\s+", say.strip()) if p]
    for p in reversed(parts):
        if "?" in p:
            return p
    return parts[-1] if parts else ""


def question_mismatch(say: str, ask_slot: str, markers: dict[str, list[str]]) -> bool:
    """True when the question sentence clearly asks about a different slot than ask_slot."""
    q = question_sentence(say).lower()
    own = markers.get(ask_slot) or []
    if not own or any(m.lower() in q for m in own):
        return False
    return any(m.lower() in q for slot, ms in markers.items() if slot != ask_slot for m in ms)


@dataclass
class VerifyCtx:
    lang: str
    phase: str
    missing: list[str]
    seen: dict[str, str]  # atom id -> all text (all languages), registered by tools this turn
    required_claim_ids: set[str] = field(default_factory=set)  # at least one of these must be cited
    lookup_hit_ids: set[str] = field(default_factory=set)
    extra_numbers: set[str] = field(default_factory=set)
    slot_markers: dict[str, list[str]] = field(default_factory=dict)
    intro_only: bool = False  # a result or hand-off reply is one short friendly sentence; the system adds the facts


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER_RE.findall(text.translate(DEVANAGARI_DIGITS))}


def _devanagari_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha() or "ऀ" <= c <= "ॿ"]
    if not letters:
        return 0.0
    dev = [c for c in letters if "ऀ" <= c <= "ॿ"]
    return len(dev) / len(letters)


def verify(say: str, claims: list[str], ask_slot: str | None, ctx: VerifyCtx) -> list[Violation]:
    out: list[Violation] = []
    say = (say or "").strip()
    if not say:
        return [Violation("empty", "the reply is empty")]
    if len(say.split()) > MAX_WORDS:
        out.append(Violation("too_long", f"reply has {len(say.split())} words; the limit is {MAX_WORDS}"))

    unknown = [c for c in claims if c not in ctx.seen]
    if unknown:
        out.append(Violation("unknown_claim", f"these ids were not returned by a tool this turn: {unknown}"))
    cited_text = " ".join(ctx.seen.get(c, "") for c in claims).lower()

    allowed_numbers = _numbers(cited_text) | ctx.extra_numbers
    stray = sorted(n for n in _numbers(say) if n not in allowed_numbers)
    if stray:
        out.append(Violation("unsupported_number", f"numbers {stray} are not in the cited atoms"))

    say_lower = say.lower()
    for term in TERM_VOCAB:
        if term in say_lower and term not in cited_text:
            out.append(Violation("unsupported_term", f"'{term}' is named but no cited atom contains it"))
            break

    if INTERNAL_NAME.search(say):
        out.append(Violation("internal_name", "never show internal names such as legal_heir; use plain words"))
    if ctx.intro_only and len(say.split()) > INTRO_MAX_WORDS:
        out.append(Violation("too_long", f"write one short sentence (at most {INTRO_MAX_WORDS} words); the system adds the rules"))

    if PARA_IN_SAY.search(say):
        out.append(Violation("paragraph_reference", "never mention paragraph numbers"))

    if ctx.phase in ("COLLECT", "RESULT") and FORBIDDEN_RE.search(say):
        out.append(Violation("forbidden_ask", "never mention or ask for account numbers, OTP, PIN, password or phone numbers"))

    if ctx.lang == "en" and sum(1 for w in norm(say).split() if w in HINGLISH_MARKERS) >= 2:
        out.append(Violation("wrong_language", "reply in English, not Hinglish"))
    ratio = _devanagari_ratio(say)
    if ctx.lang == "hi" and ratio < 0.5:
        out.append(Violation("wrong_script", "reply must be in Hindi, written in Devanagari"))
    if ctx.lang in ("en", "hinglish") and ratio > 0.05:
        out.append(Violation("wrong_script", "reply must be in Roman letters only, not Devanagari"))

    if ctx.phase == "COLLECT":
        if ctx.missing:
            if ask_slot not in ctx.missing:
                out.append(Violation("bad_ask_slot", f"ask_slot must be one of {ctx.missing}, got {ask_slot!r}"))
            elif question_mismatch(say, ask_slot, ctx.slot_markers):
                out.append(Violation("question_mismatch", f"your question does not ask about {ask_slot}; the buttons shown are for {ask_slot}"))
    elif ask_slot:
        out.append(Violation("bad_ask_slot", "ask_slot must be null in this phase"))

    if ctx.required_claim_ids and not (set(claims) & ctx.required_claim_ids):
        out.append(Violation("missing_claims", f"cite at least one of: {sorted(ctx.required_claim_ids)}"))
    if ctx.lookup_hit_ids and not (set(claims) & ctx.lookup_hit_ids):
        out.append(Violation("missing_claims", f"you looked something up; cite one of: {sorted(ctx.lookup_hit_ids)}"))
    return out
