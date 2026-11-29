import pytest

from bank_saathi.commands import parse_nav, parse_yes_no
from bank_saathi.understand import match_option, parse_amount, parse_days, understand
from bank_saathi.guard import VerifyCtx, decline_topic, has_long_digits, topic_terms, verify


@pytest.mark.parametrize("text,expected", [
    ("9876543210", True), ("98765 43210", True), ("98765-43210", True), ("९८७६५४३२१०", True), ("123456", True),
    ("12345", False), ("main 15 lakh", False), ("mera naam Sunita hai", False),
])
def test_long_digits_blocked(text, expected):
    assert has_long_digits(text) is expected


@pytest.mark.parametrize("text,topic", [
    ("mera balance batao", "balance"), ("OTP aaya hai", "otp"), ("बैलेंस कितना है", "balance"),
    ("password bhool gaya", "password"), ("mere statement chahiye", "statement"), ("ओटीपी bata do", "otp"),
])
def test_decline_topics(kb, text, topic):
    assert decline_topic(kb, text) == topic


@pytest.mark.parametrize("text", ["nominee claim karna hai", "PIN code kya hai", "will matlab kya hota hai"])
def test_not_declined(kb, text):
    assert decline_topic(kb, text) is None


def test_topic_terms_are_from_a_fixed_list(kb):
    assert topic_terms(kb, "mera ghar kahan hai") == ["ghar"]
    assert topic_terms(kb, "kuch bhi aur") == ["other"]
    assert len(topic_terms(kb, "ghar loan passbook fd cheque")) == 3


@pytest.mark.parametrize("text,expected", [
    ("haan", "yes"), ("ji haan", "yes"), ("हाँ", "yes"), ("nahi", "no"), ("नहीं", "no"), ("pata nahi", "unsure"),
    ("nahi, koi will nahi hai", None), ("kya hota hai", None),
])
def test_yes_no(kb, text, expected):
    assert parse_yes_no(kb, text) == expected


def test_yes_no_loose_takes_the_first_word(kb):
    assert parse_yes_no(kb, "nahi koi will nahi", loose=True) == "no"
    assert parse_yes_no(kb, "haan sab theek hai", loose=True) == "yes"
    assert parse_yes_no(kb, "haan nahi", loose=True) is None  # contradiction


@pytest.mark.parametrize("text,expected", [
    ("next", "next"), ("haan", "next"), ("dobara", "repeat"), ("pichhla", "back"), ("go back", "back"),
    ("band karo", "stop"), ("madad", "help"), ("tell me about the weather today please", None),
])
def test_nav(kb, text, expected):
    assert parse_nav(kb, text) == expected


@pytest.mark.parametrize("text,expected", [
    ("mere pati ka FD claim karna hai, main nominee hoon", {"topic": "deposit", "role": "nominee", "nominee_registered": "yes"}),
    ("pati ki mrityu ho gayi, unka account band karna hai", {"topic": "deposit"}),
    ("joint account mein survivor hoon, either or survivor", {"role": "survivor", "survivorship": "yes"}),
    ("mere paas koi nominee nahi hai, main legal heir hoon", {"role": "heir", "nominee_exists": "no"}),
    ("main nominee nahi hoon meri beti nominee hai", {"role": "heir", "nominee_exists": "yes"}),
    ("SBI mein locker kholna hai", {"topic": "locker", "bank": "SBI"}),
    ("HDFC mein nominee claim", {"bank": "other"}),
    ("claim kiya tha, 20 din ho gaye, abhi tak paisa nahi mila", {"topic": "delayed", "delay_over_15": "yes"}),
    ("I submitted my claim 20 days ago and the bank still has not paid", {"topic": "delayed", "delay_over_15": "yes"}),
    ("my father died, I am the nominee", {"topic": "deposit", "role": "nominee"}),
    ("I want to claim", {}),
    ("koi will nahi hai", {"will_exists": "no"}),
    ("vasiyat hai", {"will_exists": "yes"}),
    ("family mein jhagda hai", {"conflict": "heirs_dispute"}),
    ("court order aaya hai", {"conflict": "court_order"}),
    ("koi dispute nahi hai", {"conflict": "none"}),
    ("कोई वसीयत नहीं है, 50 लाख हैं", {"will_exists": "no", "amount_under_limit": "no"}),
    ("kul das lakh hain", {"amount_under_limit": "yes"}),
    ("mera ghar kahan hai", {}),
])
def test_the_sentence_reader_handles_negation_and_amounts(kb, text, expected):
    got = understand(kb, text)
    for k, v in expected.items():
        assert got.get(k) == v, got
    if not expected:
        assert got == {}


@pytest.mark.parametrize("text,rupees", [("10 lakh", 1e6), ("das lakh", 1e6), ("dedh crore", 1.5e7), ("50 hazaar", 5e4), ("15 lakh", 1.5e6), ("kuch nahi", None)])
def test_amounts_in_words_and_numbers(text, rupees):
    assert parse_amount(text) == rupees


@pytest.mark.parametrize("text,days", [("20 din", 20), ("2 hafte", 14), ("ek mahina", 30), ("10 days", 10), ("kuch nahi", None)])
def test_days(text, days):
    assert parse_days(text) == days


def test_a_question_is_never_taken_as_an_option(kb):
    assert match_option(kb, "role", "nominee") == "nominee"
    assert match_option(kb, "conflict", "family mein jhagda") == "heirs_dispute"
    assert match_option(kb, "conflict", "nahi") == "none"
    assert match_option(kb, "conflict", "nahi, will ka matlab kya hai?") is None


# ---------------------------------------------------------------- verifier

SEEN = {
    "rule.timeline_15d": "After the bank has all the documents, it must settle the claim within 15 calendar days.",
    "doc.succession_certificate": "Succession certificate. Many banks ask for it",
    "term.will": "A will (vasiyat) is a written instruction about who gets the property.",
}


def V(say, claims=(), ask=None, lang="en", phase="COLLECT", missing=("will_court_dispute",), **kw):
    ctx = VerifyCtx(lang=lang, phase=phase, missing=list(missing), seen=SEEN, **kw)
    return {v.code for v in verify(say, list(claims), ask, ctx)}


def test_verify_accepts_a_clean_question():
    assert V("Is there a will or a dispute about this money?", ask="will_court_dispute") == set()


def test_verify_checks_claims_numbers_terms():
    assert "unknown_claim" in V("Hello.", ["doc.fake"], "will_court_dispute")
    assert "unsupported_number" in V("It takes 30 days.", [], "will_court_dispute")
    assert "unsupported_number" not in V("The bank must pay within 15 days.", ["rule.timeline_15d"], "will_court_dispute")
    assert "unsupported_term" in V("You need a succession certificate.", [], "will_court_dispute")
    assert "unsupported_term" not in V("Many banks ask for a succession certificate.", ["doc.succession_certificate"], "will_court_dispute")


def test_verify_blocks_forbidden_asks_and_paragraph_refs():
    assert "forbidden_ask" in V("Please tell me your OTP.", ask="will_court_dispute")
    assert "forbidden_ask" in V("Aapka account number kya hai?", ask="will_court_dispute")
    assert "paragraph_reference" in V("As per para 8 of the rules.", ask="will_court_dispute")


def test_verify_language_script():
    assert "wrong_script" in V("Kya koi will hai?", lang="hi", ask="will_court_dispute")
    assert "wrong_script" in V("क्या कोई वसीयत है?", lang="hinglish", ask="will_court_dispute")
    assert "wrong_script" not in V("क्या कोई वसीयत है?", lang="hi", ask="will_court_dispute")


def test_verify_length_and_ask_slot_rules():
    assert "too_long" in V("word " * 61, ask="will_court_dispute")
    assert "empty" in V("  ", ask="will_court_dispute")
    assert "bad_ask_slot" in V("Question?", ask="bank")
    assert "bad_ask_slot" in V("Question?", ask=None)
    assert "bad_ask_slot" in V("Done.", ask="bank", phase="RESULT", missing=[])


def test_verify_requires_citations_where_needed():
    assert "missing_claims" in V("Here you go.", phase="RESULT", missing=[], required_claim_ids={"rule.timeline_15d"})
    assert "missing_claims" in V("It is a will.", ask="will_court_dispute", lookup_hit_ids={"term.will"})
    assert V("A will is an instruction.", ["term.will"], "will_court_dispute", lookup_hit_ids={"term.will"}) == set()


def test_a_question_must_match_the_slot_it_claims_to_ask():
    from bank_saathi.guard import question_mismatch

    m = {"nominee_registered": ["registered", "darj", "nomination"], "will_court_dispute": ["will", "court", "jhagda"], "bank": ["bank"]}
    # the real failure seen with the local model: a glossary answer, then the WRONG question
    wrong = "Will, yaani vasiyat, ek likhi hui hidayat hai. Ab bataiye: kya is paise par koi will, court order ya jhagda hai?"
    assert question_mismatch(wrong, "nominee_registered", m) is True
    assert question_mismatch(wrong, "will_court_dispute", m) is False
    assert question_mismatch("Will ek hidayat hai. Kya nominee darj tha?", "nominee_registered", m) is False  # will only in the answer part
    assert question_mismatch("Samajh gaya.", "bank", m) is False


def test_a_result_reply_is_one_short_intro_with_no_facts():
    ok = "Samajh gaya. Neeche zaroori baatein aur list hain."
    kw = dict(lang="hinglish", phase="RESULT", missing=[], intro_only=True)
    assert V(ok, **kw) == set()
    assert "too_long" in V("word " * 30, **kw)
    assert "unsupported_number" in V("15 din mein paisa milega.", **kw)
    assert "unsupported_term" in V("Aapko death certificate chahiye.", **kw)


def test_internal_slot_names_and_hindi_form_terms_are_blocked():
    assert "internal_name" in V("Aapki situation legal_heir hai.", ask="will_court_dispute")
    assert "unsupported_term" in V("बैंक आपको क्लेम फॉर्म देगा।", lang="hi", ask="will_court_dispute")


def test_an_english_reply_must_not_be_hinglish():
    assert "wrong_language" in V("Samajh gaya. Ab bataiye, kya koi court order hai?", lang="en", ask="will_court_dispute")
    assert "wrong_language" not in V("Is there a court order stopping payment?", lang="en", ask="will_court_dispute")
    assert "wrong_language" not in V("Samajh gaya. Kya koi court order hai?", lang="hinglish", ask="will_court_dispute")
