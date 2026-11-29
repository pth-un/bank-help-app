"""Acceptance tests from PRD section 17 that a server can check. None needs a model or a key."""
import json
import re

import pytest

from .conftest import HEIR_SMALL, JOINT, NOMINEE, PARA, reach_result, start, tap, taps, turn

DIGITS = re.compile(r"\d{6,}")


def spoken_words(env):
    return [len(t.split()) for t in env["turns"]]


# ---------------------------------------------------------------- 1 start


def test_home_page_is_served_with_no_env_and_no_keys(client):
    r = client.get("/")
    assert r.status_code == 200 and "Bank Saathi" in r.text
    cfg = client.get("/api/config").json()
    assert cfg["mode"] == "basic" and cfg["voice"]["tts"] == "browser" and cfg["voice"]["stt"] == "browser"
    assert [s["value"] for s in cfg["situations"]] == ["nominee", "joint", "heir"]
    assert [f["id"] for f in cfg["forms"]] == ["F1", "F2", "F3", "F4", "F5"]


# ---------------------------------------------------------------- 2 to 6 routing


def test_nominee_sentence_is_matched_confirmed_then_q_n(client):
    sid = start(client)
    env = turn(client, sid, text="mere pati ka FD claim karna hai, main nominee hoon")
    assert env["known"]["entry"] == "nominee" and env["ask"]["slot"] == "entry_ok"
    assert "nominee" in env["ask"]["question"].lower()
    env = tap(client, sid, "entry_ok", "yes")
    assert env["ask"]["slot"] == "bank"
    assert tap(client, sid, "bank", "SBI")["ask"]["slot"] == "nominee_registered"


def test_joint_sentence_starts_at_q_j1(client):
    sid = start(client)
    env = turn(client, sid, text="joint account mein survivor hoon")
    assert env["known"]["entry"] == "joint"
    tap(client, sid, "entry_ok", "yes")
    assert tap(client, sid, "bank", "SBI")["ask"]["slot"] == "survivorship"


def test_a_legal_heir_sentence_is_not_sent_to_the_nominee_pack(client):
    sid = start(client)
    env = turn(client, sid, text="mere paas koi nominee nahi hai, main legal heir hoon")
    assert env["known"]["entry"] == "heir"
    tap(client, sid, "entry_ok", "yes")
    assert tap(client, sid, "bank", "SBI")["ask"]["slot"] == "nominee_registered"  # Q-N is still asked


def test_the_first_sentence_picks_only_the_entry_point(client):
    sid = start(client)
    turn(client, sid, text="mere pati ka SBI FD claim, main nominee hoon, koi dispute nahi, koi will nahi")
    slots = client.app.state.store.get(sid).slots
    assert set(slots) <= {"entry", "bank"}


def test_unknown_topic_is_amber_and_only_a_topic_word_is_logged(client, settings):
    sid = start(client)
    env = turn(client, sid, text="mera ghar kahan hai")
    assert env["status"] == "amber"
    log = (settings.data_dir / "logs.json").read_text(encoding="utf-8")
    assert '"topic_terms": ["ghar"]' in log and "kahan" not in log


def test_balance_request_is_declined_in_grey(client):
    sid = start(client)
    assert turn(client, sid, text="mera balance batao")["status"] == "grey"


@pytest.mark.parametrize("text", ["mere pita ka locker hai", "NRI hoon", "woh laapata hain", "my brother is abroad"])
def test_out_of_scope_words_go_to_a_person_with_no_questions(client, text):
    sid = start(client)
    env = turn(client, sid, text=text)
    assert env["phase"] == "HANDOFF" and env["status"] == "red" and env["ask"] is None
    assert "needs a person" in env["say"]


# ---------------------------------------------------------------- 7 to 17 questions and results


def test_nominee_path_gives_r1_with_three_items_and_the_spoken_offer(client):
    sid = start(client)
    env = reach_result(client, sid)
    assert env["phase"] == "RESULT" and env["status"] == "green"
    docs = env["result"]["documents"]
    assert len(docs) == 3 and env["result"]["required_count"] == 3
    assert env["say"].startswith("You can claim without a court paper")
    assert env["offer"] == "Three things to bring. Would you like to hear them?"
    assert all(n <= 60 for n in spoken_words(env))
    hi = reach_result(client, start(client, "hinglish"), "hinglish")
    assert hi["offer"].startswith("Teen cheezein laayiye. Sunna chahenge?")


def test_nominee_and_joint_paths_never_ask_about_a_will(client):
    for pairs in (NOMINEE, JOINT):
        sid = start(client)
        asked = []
        for slot, value in pairs:
            env = tap(client, sid, slot, "SBI" if slot == "bank" else value)
            asked.append(env["ask"]["slot"] if env["ask"] else None)
        assert "will_exists" not in asked and env["phase"] == "RESULT"


def test_dispute_on_the_nominee_route_is_a_red_hand_off_with_a_summary_card(client):
    sid = start(client)
    env = taps(client, sid, [("entry", "nominee"), ("bank", "SBI"), ("nominee_registered", "yes"), ("dispute", "yes")])
    assert env["status"] == "red" and env["phase"] == "HANDOFF"
    card = env["handoff"]["summary"]
    assert card["situation"] and card["bank"] == "SBI" and card["time"] and card["reason"]
    assert not DIGITS.search(json.dumps(card))


def test_joint_branches(client):
    sid = start(client)
    env = taps(client, sid, [("entry", "joint"), ("bank", "SBI"), ("survivorship", "no")])
    assert env["ask"]["slot"] == "nominee_registered"
    env = tap(client, sid, "nominee_registered", "no")
    assert env["ask"]["slot"] == "dispute"  # Q-S3a
    sid = start(client)
    env = taps(client, sid, [("entry", "joint"), ("bank", "SBI"), ("survivorship", "no"), ("nominee_registered", "yes")])
    assert env["status"] == "amber" and "Confirm at your branch" in env["say"]


def test_q_n_no_asks_about_a_joint_account(client):
    sid = start(client)
    env = taps(client, sid, [("entry", "nominee"), ("bank", "SBI"), ("nominee_registered", "no")])
    assert env["ask"]["slot"] == "joint_account"
    assert tap(client, sid, "joint_account", "yes")["ask"]["slot"] == "survivorship"
    sid = start(client)
    env = taps(client, sid, [("entry", "nominee"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no")])
    assert env["ask"]["slot"] == "dispute"


def test_not_sure_twice_gives_amber_with_a_hint_first(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    first = tap(client, sid, "nominee_registered", "unsure")
    assert first["ask"]["hint"] and "Nomination Registered" in first["ask"]["hint"]
    second = tap(client, sid, "nominee_registered", "unsure")
    assert second["status"] == "amber" and second["phase"] == "HANDOFF"


def test_heir_path_gives_r2_with_six_items_and_an_rbi_tagged_bond(client):
    sid = start(client)
    env = reach_result(client, sid, pairs=HEIR_SMALL)
    docs = env["result"]["documents"]
    assert env["result"]["outcome"] == "heir_small" and len(docs) == 6
    bond = next(d for d in docs if d["id"] == "doc.indemnity_bond")
    assert [t["tag"] for t in bond["tags"]] == ["RBI", "FORM"]
    text = json.dumps(env).lower()
    assert "many banks" not in text
    assert [f["id"] for f in env["result"]["forms"]] == ["F2", "F3", "F4", "F5"]
    assert env["offer"].startswith("Six things")


@pytest.mark.parametrize("answers,status", [
    ([("dispute", "yes")], "red"),
    ([("dispute", "no"), ("will_exists", "yes")], "red"),
    ([("dispute", "no"), ("will_exists", "no"), ("amount_under_limit", "no")], "red"),
])
def test_heir_hand_offs_in_question_order(client, answers, status):
    sid = start(client)
    env = taps(client, sid, [("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no")] + answers)
    assert env["status"] == status and env["phase"] == "HANDOFF" and env["handoff"]["summary"]["answers"]


def test_sbi_is_green_and_another_bank_is_blue(client):
    assert reach_result(client, start(client))["status"] == "green"
    other = reach_result(client, start(client), bank="other")
    assert other["status"] == "blue"
    assert any("Confirm at your branch" in s["text"] for s in other["result"]["statements"])


def test_some_banks_also_ask_is_one_untickable_uncounted_line(client):
    for pairs in (NOMINEE, HEIR_SMALL):
        res = reach_result(client, start(client), pairs=pairs)["result"]
        also = res["also_ask"]
        assert also["text"].startswith("Some banks also ask for photographs, a PAN card or the passbook")
        assert {t["tag"] for t in also["tags"]} == {"COMMON", "CHECK"}
        assert not any("PAN" in d["name"] for d in res["documents"])
        assert res["required_count"] == len(res["documents"])


def test_timeline_and_acknowledgment_lines_on_both_results(client):
    for pairs in (NOMINEE, HEIR_SMALL):
        res = reach_result(client, start(client), pairs=pairs)["result"]
        texts = {t["id"]: t for t in res["timeline"]}
        assert "within 15 days" in texts["s.t_15"]["text"]
        assert "CHECK" not in [x["tag"] for x in texts["s.t_15"]["tags"]]
        assert "acknowledgment" in texts["s.t_ack"]["text"] and "any branch" in texts["s.t_ack"]["text"]


# ---------------------------------------------------------------- 18 to 22 voice and language


@pytest.mark.parametrize("pairs", [NOMINEE, HEIR_SMALL])
@pytest.mark.parametrize("lang", ["en", "hinglish", "hi"])
def test_no_spoken_turn_is_over_60_words_and_the_list_is_read_one_item_per_turn(client, pairs, lang):
    sid = start(client, lang)
    env = reach_result(client, sid, lang, pairs=pairs)
    assert max(spoken_words(env)) <= 60
    n = len(env["result"]["documents"])
    env = turn(client, sid, lang, text="haan")
    seen = []
    while env.get("reading"):
        seen.append(env["reading"]["index"])
        assert max(spoken_words(env)) <= 60 and env["say"].count(". ") <= 2
        env = turn(client, sid, lang, action="read_next")
    assert seen == list(range(1, n + 1))


def test_reading_supports_repeat_back_and_stop(client):
    sid = start(client)
    reach_result(client, sid, pairs=HEIR_SMALL)
    env = turn(client, sid, text="haan")
    assert env["reading"]["index"] == 1
    assert turn(client, sid, action="read_next")["reading"]["index"] == 2
    assert turn(client, sid, text="repeat")["reading"]["index"] == 2
    assert turn(client, sid, text="go back")["reading"]["index"] == 1
    assert "reading" not in turn(client, sid, text="stop")


def test_hindi_answers_carry_the_english_line_beside_them(client):
    sid = start(client, "hi")
    env = turn(client, sid, "hi", text="mere pati ka claim karna hai, main nominee hoon")
    assert env["ask"]["question_en"] and env["say_en"]
    env = reach_result(client, start(client, "hi"), "hi")
    assert env["say_en"] == env["result"]["plain_en"] and env["result"]["documents"][0]["name_en"]
    cfg = client.get("/api/config").json()["strings"]["ui"]["hindi_note"]
    assert cfg["hi"] == "Hindi wording is being improved. English is the reference."


def test_digits_are_blocked_and_never_stored(client, settings):
    sid = start(client)
    env = turn(client, sid, text="9876543210")
    assert env["status"] == "grey" and "account numbers" in env["say"]
    assert "9876543210" not in (settings.data_dir / "logs.json").read_text(encoding="utf-8") if (settings.data_dir / "logs.json").exists() else True


# ---------------------------------------------------------------- 24 to 36 forms


@pytest.mark.parametrize("code,form", [
    ("V", "F1"), ("Annex V", "F1"), ("Annex I-A", "F1"), ("Annex 1", "F1"), ("Annexure-I-A", "F1"),
    ("VI", "F2"), ("I-B", "F2"), ("Annex 2", "F2"), ("VII", "F3"), ("I-C", "F3"),
    ("VIII", "F4"), ("I-D", "F4"), ("IX", "F5"), ("I-E", "F5"),
])
def test_form_codes_open_the_right_form(client, code, form):
    sid = start(client)
    env = turn(client, sid, action="form_code", text=code)
    assert env["form_confirm"]["id"] == form
    first = turn(client, sid, text="haan")
    assert first["phase"] == "WALKTHROUGH" and first["walk"]["form"] == form and first["walk"]["index"] == 1
    assert first["walk"]["annex"] in first["say"] or first["walk"]["title"] in first["say"]


def test_a_bare_annexure_letter_never_opens_f1_and_titles_are_matched(client):
    sid = start(client)
    env = turn(client, sid, action="form_code", text="Annexure A")
    assert "form_confirm" not in env and env["pick_forms"] and env["status"] == "amber"
    assert turn(client, sid, action="form_code", text="Letter of Disclaimer")["form_confirm"]["id"] == "F4"
    env = turn(client, sid, action="form_code", text="Opinion Report on Surety")
    assert "not covered" in env["say"] and "form_confirm" not in env
    env = turn(client, sid, action="form_code", text="Application Form for Settlement of Claim of Deceased Constituents")
    assert "SBI ka purana form" not in env["say"] and "older form" in env["say"]
    hi = turn(client, sid, "hinglish", action="form_code", text="Application Form for Settlement of Claim of Deceased Constituents")
    assert "SBI ka purana form lagta hai" in hi["say"]


@pytest.mark.parametrize("form", ["F1", "F2", "F3", "F4", "F5"])
def test_walkthrough_navigation_works_on_every_form(client, form, kb):
    n = len(kb.form_fields(form))
    sid = start(client)
    code = {"F1": "V", "F2": "VI", "F3": "VII", "F4": "VIII", "F5": "IX"}[form]
    turn(client, sid, action="form_code", text=code)
    env = turn(client, sid, text="haan")
    assert env["walk"]["index"] == 1 and "by hand" in env["say"]
    assert turn(client, sid, text="back")["walk"]["index"] == 1                    # first field
    assert turn(client, sid, text="haan")["walk"]["index"] == 2
    mid = turn(client, sid, text="dobara")
    assert mid["walk"]["index"] == 2 and "by hand" not in mid["say"]
    assert turn(client, sid, text="madad")["say"].startswith("Please ask the branch")
    assert turn(client, sid, text="go back")["walk"]["index"] == 1
    for _ in range(n - 1):
        env = turn(client, sid, text="next")
    assert env["walk"]["index"] == n                                               # last field
    done = turn(client, sid, text="haan")
    assert done["phase"] == "COLLECT" and "All fields" in done["say"]


def test_bank_office_fields_are_skipped_with_the_spoken_explanation(client, kb):
    sid = start(client)
    turn(client, sid, action="form_code", text="V")
    turn(client, sid, text="haan")
    office = [i for i, f in enumerate(kb.form_fields("F1")) if f.extra.get("fill") == "office"]
    assert office
    env = None
    for _ in range(office[0]):
        env = turn(client, sid, text="haan")
    assert env["walk"]["bank_only"] and "You do not fill it" in env["say"]


def test_every_field_has_an_explanation_and_a_fill_mark(kb):
    for form in ("F1", "F2", "F3", "F4", "F5"):
        fields = kb.form_fields(form)
        assert fields
        for f in fields:
            assert f.extra.get("fill") in ("hand", "office")
            for lang in ("en", "hinglish", "hi"):
                assert f.t("explain", lang) and f.t("label", lang)


def test_walkthrough_from_a_result_walks_only_forms_of_that_route(client):
    sid = start(client)
    reach_result(client, sid, pairs=HEIR_SMALL)
    env = turn(client, sid, action="walk_start:F4")
    assert env["walk"]["form"] == "F4" and env["result"]
    assert turn(client, sid, action="walk_stop")["phase"] == "RESULT"
    nominee = start(client)
    reach_result(client, nominee)
    assert "walk" not in turn(client, nominee, action="walk_start:F4")


def test_walkthrough_needs_no_values_and_logs_none(client, settings):
    sid = start(client)
    turn(client, sid, action="form_code", text="IX")
    turn(client, sid, text="haan")
    env = turn(client, sid, text="12345")
    assert "walk" in env
    log = (settings.data_dir / "logs.json").read_text(encoding="utf-8")
    assert "12345" not in log and '"form_code": "F5"' in log


def test_language_switch_mid_walkthrough_keeps_the_position(client):
    sid = start(client, "en")
    turn(client, sid, action="form_code", text="VII")
    turn(client, sid, text="haan")
    turn(client, sid, text="haan")
    env = turn(client, sid, "hi", action="refresh")
    assert env["walk"]["index"] == 2 and env["lang"] == "hi" and env["walk"]["label"] != env["walk"]["label_en"]


def test_unrecognised_form_offers_the_five_forms_and_is_counted_for_admin(client):
    sid = start(client)
    env = turn(client, sid, action="form_code", text="Form 1100")
    assert env["pick_forms"] and env["status"] == "amber"
    gaps = client.get("/api/admin/gaps").json()["gaps"]
    assert any(g["term"] == "photo:unrecognised" and g["count"] == 1 and g["first_seen"] for g in gaps)
    assert client.post("/api/admin/verify", json={"term": "photo:unrecognised", "verified": True}).json()["ok"]
    assert client.get("/api/admin/gaps").json()["gaps"][0]["verified"] is True
    assert "Coverage gaps" in client.get("/admin").text


# ---------------------------------------------------------------- 37 to 40 print, logs, privacy


def test_print_summary_is_a_conversation_summary_with_next_steps_and_no_repeated_line(client):
    sid = start(client)
    reach_result(client, sid, bank="other", pairs=HEIR_SMALL)
    s = client.get(f"/api/summary?session={sid}&lang=en").json()
    assert s["situation"] == "Claim as a legal heir (no nominee)" and s["bank"].startswith("Another bank")
    assert {"question": "Is there a will?", "answer": "No"} in s["told"]
    assert s["meaning"].startswith("Because the amount is small")
    assert len(s["documents"]) == 6 and all(not d["detail"] for d in s["documents"] if d["form"])
    assert [f["annex"] for f in s["forms"]] == ["Annex VI", "Annex VII", "Annex VIII", "Annex IX"]
    assert "Annex I-B" in s["forms"][0]["also"]
    steps = " ".join(s["steps"])
    for needle in ("any branch", "acknowledgment", "15 days", "stamped", "notarised", "succession certificate",
                   "Annex V or Annex I-A", "photographs, a PAN card or the passbook", "thumb impression"):
        assert needle in steps, needle
    assert s["footer"] and s["staff_line"] and s["staff_line_en"] is None       # English is printed once
    lines = [x.strip().lower() for x in s["steps"] + [d["name"] for d in s["documents"]] + [s["meaning"]]]
    assert len(lines) == len(set(lines))
    personal = {k: v for k, v in s.items() if k not in ("sources", "footer")}
    assert not DIGITS.search(json.dumps(personal))


def test_summary_steps_for_each_hand_off_say_what_to_ask(client):
    cases = [
        ([("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no"), ("dispute", "yes")], "court document"),
        ([("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no"), ("dispute", "no"), ("will_exists", "yes")], "probate"),
        ([("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no"), ("dispute", "no"), ("will_exists", "no"), ("amount_under_limit", "no")], "sureties"),
        ([("entry", "joint"), ("bank", "SBI"), ("survivorship", "no"), ("nominee_registered", "yes")], "survivor clause"),
    ]
    for pairs, needle in cases:
        sid = start(client)
        taps(client, sid, pairs)
        s = client.get(f"/api/summary?session={sid}&lang=en").json()
        assert s["steps"] and needle in " ".join(s["steps"]) and s["meaning"]


def test_summary_midway_says_what_is_left(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    s = client.get(f"/api/summary?session={sid}&lang=en").json()
    assert s["unanswered"] and s["steps"] and "Finish the questions" in s["steps"][0]


def test_outcome_is_logged_as_categories_only(client, settings):
    sid = start(client)
    r = client.post("/api/outcome", json={"session": sid, "worked": "no", "reason": "missing_document",
                                          "another_visit": "yes", "walkthrough_useful": "did_not_use"})
    assert r.json()["ok"]
    rec = json.loads((settings.data_dir / "logs.json").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["worked"] == "no" and rec["reason"] == "missing_document" and rec["walkthrough_useful"] == "did_not_use"
    assert client.post("/api/outcome", json={"session": sid, "worked": "no", "reason": "free text here"}).status_code == 422


def test_no_paragraph_numbers_anywhere(client):
    blobs = []
    for pairs in (NOMINEE, HEIR_SMALL):
        for lang in ("en", "hinglish", "hi"):
            sid = start(client, lang)
            blobs.append(json.dumps(reach_result(client, sid, lang, pairs=pairs), ensure_ascii=False))
            blobs.append(json.dumps(client.get(f"/api/summary?session={sid}&lang={lang}").json(), ensure_ascii=False))
    blobs.append(json.dumps(client.get("/api/config").json(), ensure_ascii=False))
    for b in blobs:
        assert not PARA.search(b), PARA.search(b).group(0)
        assert "para 28" not in b.lower() and "paragraph" not in b.lower()


def test_the_privacy_and_speech_service_lines_are_in_the_config(client):
    ui = client.get("/api/config").json()["strings"]["ui"]
    assert ui["privacy"]["en"] == "Never share your PIN, OTP or password here."
    assert ui["voice_privacy"]["hinglish"].startswith("Aapki awaaz browser ki speech service se shabd mein badli ja sakti hai")
    assert "Microsoft" not in json.dumps(ui) and "Sarvam" not in json.dumps(ui)


# ---------------------------------------------------------------- general


def test_talk_to_a_person_restart_and_back(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    env = turn(client, sid, action="handoff")
    assert env["status"] == "red" and env["phase"] == "HANDOFF"
    env = turn(client, sid, action="restart")
    assert env["phase"] == "COLLECT" and env["ask"]["slot"] == "entry"
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    assert turn(client, sid, action="back")["ask"]["slot"] == "bank"


def test_not_understood_asks_the_same_question_again_and_only_the_fourth_try_suggests_the_branch(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    for n in range(1, 4):
        env = turn(client, sid, text="blah blah kuch bhi")
        assert env["phase"] == "COLLECT" and env["ask"]["slot"] == "nominee_registered", n
        assert env["say"].startswith("Sorry, I didn't catch that.") and "Was a nominee registered?" in env["say"]
    assert "tap a button" in env["say"]                      # a hint from the second try on
    env = turn(client, sid, text="phir kuch aur")
    assert env["phase"] == "HANDOFF" and "start again" in env["say"]


def test_a_correct_answer_resets_the_failure_count(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    turn(client, sid, text="xyz"); turn(client, sid, text="xyz")
    assert turn(client, sid, text="haan")["ask"]["slot"] == "dispute"
    assert client.app.state.store.get(sid).failures == 0


def test_no_at_the_confirm_line_is_a_failure_and_forgets_the_entry(client):
    sid = start(client)
    turn(client, sid, text="legal heir hoon")
    env = tap(client, sid, "entry_ok", "no")
    assert env["ask"]["slot"] == "entry" and "entry" not in client.app.state.store.get(sid).slots


@pytest.mark.parametrize("bad", [{"text": ""}, {"tap": {"slot": "nope", "value": "x"}}, {"action": "zzz"}, {"tap": {"slot": "bank", "value": "Citi"}}])
def test_bad_input_never_crashes(client, bad):
    sid = start(client)
    r = client.post("/api/turn", json={"session": sid, "lang": "en", **bad})
    assert r.status_code == 200 and r.json()["say"] is not None


def test_after_an_unrecognised_code_the_next_text_is_another_try(client):
    sid = start(client)
    assert turn(client, sid, action="form_code", text="Annexure A")["pick_forms"]
    env = turn(client, sid, text="I-A")                       # a retry, not a new request and not a failure
    assert env["form_confirm"]["id"] == "F1"
    assert client.app.state.store.get(sid).failures == 0


def test_a_form_code_typed_on_the_result_screen_returns_to_the_result(client):
    sid = start(client)
    reach_result(client, sid)
    env = turn(client, sid, text="Annex VIII")
    assert env["form_confirm"]["id"] == "F4"
    assert turn(client, sid, text="haan")["walk"]["form"] == "F4"
    env = turn(client, sid, action="walk_stop")
    assert env["phase"] == "RESULT" and env["result"] and env["say"]
    taps(client, start(client), [("entry", "nominee")])
    other = start(client)
    taps(client, other, [("entry", "nominee")])
    turn(client, other, text="Annex IX"); turn(client, other, text="haan")
    env = turn(client, other, action="walk_stop")
    assert env["phase"] == "COLLECT" and env["ask"]["slot"] == "bank"      # back to the open question


def test_the_spoken_turns_are_what_the_client_speaks(client):
    sid = start(client)
    env = reach_result(client, sid, pairs=HEIR_SMALL)
    assert len(env["turns"]) >= 2 and max(spoken_words(env)) <= 60
    assert " ".join(env["turns"]) == env["speak"]


# ---------------------------------------------------------------- edge cases: wording, spelling, repeat, retries


@pytest.mark.parametrize("word", ["yes", "Yes!", "yess", "yeah", "yep", "ok", "okay", "sure", "haan", "haa", "haaan", "hnji", "ji haan",
                                  "theek hai", "bilkul", "correct", "हाँ", "हां", "जी", "ठीक है", "yes it is", "i think yes"])
def test_many_ways_of_saying_yes(client, word):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    assert turn(client, sid, text=word)["ask"]["slot"] == "dispute"          # Q-N answered yes


@pytest.mark.parametrize("word", ["no", "nope", "nahi", "nahin", "nahii", "nahee", "nhi", "nai", "na", "नहीं", "नही", "no there is not", "koi nahi"])
def test_many_ways_of_saying_no(client, word):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    assert turn(client, sid, text=word)["ask"]["slot"] == "joint_account"    # Q-N answered no


def test_yes_and_no_together_is_asked_again(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    env = turn(client, sid, text="haan nahi")
    assert env["ask"]["slot"] == "nominee_registered" and env["say"].startswith("Sorry")


@pytest.mark.parametrize("text,entry", [
    ("main nominy hoon", "nominee"), ("nomini claim", "nominee"), ("legel heir", "heir"), ("legal hair hoon", "heir"),
    ("survivar hoon", "joint"), ("jointt account", "joint"), ("mere pati guzar gaye", "nominee"), ("my mother died", "nominee"),
])
def test_spelling_slips_in_the_first_sentence(client, text, entry):
    sid = start(client)
    assert turn(client, sid, text=text)["known"]["entry"] == entry


@pytest.mark.parametrize("text", ["repeat", "Repeat please", "dobara bolo", "phir se", "kya kaha", "say that again", "once more",
                                  "sunai nahi diya", "samajh nahi aaya", "दोबारा", "फिर से बोलो", "दोहराओ"])
def test_repeat_in_any_language_repeats_the_question_without_a_failure(client, text):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    env = turn(client, sid, text=text)
    assert env["ask"]["slot"] == "nominee_registered" and env["say"] == "Was a nominee registered?"
    assert client.app.state.store.get(sid).failures == 0


def test_repeat_on_a_result_in_the_list_and_in_a_form(client):
    sid = start(client)
    reach_result(client, sid)
    assert turn(client, sid, text="dobara")["say"].startswith("You can claim without a court paper")
    turn(client, sid, text="yes")                                           # "yes" to the offer reads item 1
    assert turn(client, sid, text="repeat karo")["reading"]["index"] == 1
    sid = start(client)
    turn(client, sid, action="form_code", text="V"); turn(client, sid, text="yes")
    first = turn(client, sid, text="yes")                                   # "yes" moves to the next field
    assert first["walk"]["index"] == 2
    assert turn(client, sid, text="फिर से")["walk"]["index"] == 2


def test_back_by_word_in_a_question(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    assert turn(client, sid, text="wapas")["ask"]["slot"] == "bank"


def test_a_correction_at_the_confirm_line_is_taken(client):
    sid = start(client)
    turn(client, sid, text="main nominee hoon")
    env = turn(client, sid, text="nahi, joint account hai")
    assert env["known"]["entry"] == "joint" and env["ask"]["slot"] == "entry_ok" and "joint account" in env["ask"]["question"].lower()


@pytest.mark.parametrize("text,expected", [
    ("15 lakh se kam", "yes"), ("10 lakh", "yes"), ("20 lakh", "no"), ("zyada hai", "no"), ("more than 15 lakh", "no"), ("under 15 lakh", "yes"),
])
def test_amount_answers_in_words(client, text, expected):
    sid = start(client)
    taps(client, sid, [("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no"), ("dispute", "no"), ("will_exists", "no")])
    env = turn(client, sid, text=text)
    assert (env["phase"] == "RESULT") == (expected == "yes")


def test_bank_name_typed_in_a_sentence(client):
    sid = start(client)
    turn(client, sid, text="main nominee hoon"); tap(client, sid, "entry_ok", "yes")
    env = turn(client, sid, text="Punjab and Sind bank")
    assert env["known"]["bank"] == "other" and env["ask"]["slot"] == "nominee_registered"
    sid = start(client)
    turn(client, sid, text="main nominee hoon"); tap(client, sid, "entry_ok", "yes")
    assert turn(client, sid, text="s b i")["known"]["bank"] == "SBI"


def test_small_talk_is_answered_and_the_question_is_asked_again(client):
    sid = start(client)
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")])
    env = turn(client, sid, text="thank you")
    assert env["say"].startswith("You're welcome.") and "Was a nominee registered?" in env["say"]
    assert turn(client, sid, text="namaste")["say"].startswith("Namaste.")
    assert client.app.state.store.get(sid).failures == 0


def test_unrelated_words_on_a_result_or_a_form_never_count_as_failures(client):
    sid = start(client)
    reach_result(client, sid)
    for _ in range(6):
        env = turn(client, sid, text="kuch bhi random xyz")
    assert env["phase"] == "RESULT" and "buttons below" in env["say"]
    turn(client, sid, action="walk_start:F1")
    for _ in range(6):
        env = turn(client, sid, text="blah xyz")
    assert env["phase"] == "WALKTHROUGH" and env["walk"]["index"] == 1 and env["say"].startswith("Sorry")


def test_the_not_understood_line_has_an_english_twin_in_hindi(client):
    sid = start(client, "hi")
    taps(client, sid, [("entry", "nominee"), ("bank", "SBI")], "hi")
    env = turn(client, sid, "hi", text="xyz abc")
    assert env["say_en"].startswith("Sorry, I didn't catch that.") and env["ask"]["question_en"]


# ---------------------------------------------------------------- photo of a blank form (text read on the phone)

BLANK = "ANNEX {code}  FORMAT OF CLAIM  To the Branch Manager Bank Branch Name of the deceased depositor Date of death Place of death"


@pytest.mark.parametrize("code,form", [("V", "F1"), ("I-A", "F1"), ("VI", "F2"), ("VII", "F3"), ("I-D", "F4"), ("IX", "F5"), ("1", "F1")])
def test_a_blank_form_photo_text_matches_its_annex(client, code, form):
    sid = start(client)
    env = turn(client, sid, action="photo", text=BLANK.format(code=code), confidence=80)
    assert env["form_confirm"]["id"] == form
    assert turn(client, sid, text="haan")["walk"]["form"] == form


def test_photo_titles_and_special_cases(client):
    sid = start(client)
    env = turn(client, sid, action="photo", text="ICICI BANK LETTER OF DISCLAIMER we the undersigned legal heirs of the deceased customer", confidence=70)
    assert env["form_confirm"]["id"] == "F4"
    env = turn(client, sid, action="photo", text="Application Form for Settlement of Claim of Deceased Constituents State Bank of India branch", confidence=70)
    assert "older form" in env["say"]
    env = turn(client, sid, action="photo", text="Annexure A  some bank heading and long other words here to pass", confidence=70)
    assert env["pick_forms"] and env["status"] == "amber" and "form_confirm" not in env


def test_photo_unclear_filled_and_unrecognised(client, settings):
    sid = start(client)
    assert "clearer photo" in turn(client, sid, action="photo", text="x", confidence=90)["say"]
    assert "clearer photo" in turn(client, sid, action="photo", text=BLANK.format(code="V"), confidence=10)["say"]
    filled = turn(client, sid, action="photo", text=BLANK.format(code="V") + " Ramesh 9876543210 ramesh@mail.com", confidence=90)
    assert "filled in" in filled["say"] and "form_confirm" not in filled
    other = turn(client, sid, action="photo", text="Some random page about gardening tips and plants, nothing else", confidence=90)
    assert other["pick_forms"]
    log = (settings.data_dir / "logs.json").read_text(encoding="utf-8")
    assert "9876543210" not in log and "gardening" not in log and '"photo_outcome": "filled"' in log
    assert any(g["term"] == "photo:unrecognised" for g in client.get("/api/admin/gaps").json()["gaps"])


def test_the_language_files_are_served_from_the_repo(client):
    r = client.get("/tessdata/eng.traineddata")
    assert r.status_code == 200 and len(r.content) > 1_000_000
    assert client.get("/static/vendor/tesseract/worker.min.js").status_code == 200
