"""End-to-end through HTTP in guided mode: no model, no keys, no .env (this is what judges run)."""
import json
import re

import pytest

from .conftest import HEIR_SMALL, NOMINEE, PARA, reach_result, start, tap, taps, turn


def walk(c, sid, action, lang="en"):
    return turn(c, sid, lang, action=action)


def test_home_page_is_served_with_no_env_and_no_keys(client):
    r = client.get("/")
    assert r.status_code == 200 and "Bank Saathi" in r.text and "/static/app.js" in r.text
    assert client.get("/static/style.css").status_code == 200 and client.get("/static/app.js").status_code == 200


def test_config_and_health_without_any_keys(client):
    cfg = client.get("/api/config").json()
    assert cfg["mode"] == "basic" and cfg["voice"]["stt"] == "browser" and cfg["voice"]["tts"] == "browser"
    assert [s["value"] for s in cfg["situations"]] == ["deposit", "locker", "delayed"]
    assert set(cfg["strings"]) == {"ui", "msg", "values", "tags"} and cfg["langs"] == ["en", "hinglish", "hi"]
    assert client.get("/api/health").json()["ok"] is True


def test_nominee_path_gives_a_green_result_with_three_documents(client):
    sid = start(client)
    env = reach_result(client, sid)
    assert (env["phase"], env["status"]) == ("RESULT", "green") and env["mode"] == "fallback"
    res = env["result"]
    assert res["required_count"] == 3 and res["outcome"] == "nominee"
    names = [d["name"] for d in res["documents"]]
    assert "Death certificate" in names and not any("succession" in n.lower() for n in names)
    assert "3" in env["say"] and env["can_walk"] is True and env["footer"].startswith("Checked on 29 Nov 2026")
    assert any(s["id"] == "s.timeline_15d" for s in res["statements"])


def test_the_result_has_a_counter_script_and_sources(client):
    env = reach_result(client, start(client))
    sc = env["result"]["script"]
    assert len(sc["lines"]) >= 3 and sc["lines_en"][0].startswith("I am the registered nominee")
    assert "succession certificate" in " ".join(sc["lines"])
    urls = [s["url"] for s in env["result"]["sources"]]
    assert any("rbi.org.in" in u for u in urls) and any("sbi.bank.in" in u for u in urls)
    assert any(t["tag"] == "SBI" for d in env["result"]["documents"] for t in d["tags"])


def test_the_counter_script_is_in_the_chosen_language(client):
    env = reach_result(client, start(client, "hi"), "hi")
    assert any("ऀ" <= ch <= "ॿ" for ch in env["result"]["script"]["lines"][0])
    assert env["result"]["script"]["lines_en"][0].startswith("I am")


def test_court_order_goes_to_a_red_handoff(client):
    sid = start(client)
    env = taps(client, sid, NOMINEE[:-1] + [("conflict", "court_order")])
    assert (env["phase"], env["status"]) == ("HANDOFF", "red") and "court order" in env["handoff"]["text"]


def test_heir_under_and_over_the_limit(client):
    sid = start(client)
    env = taps(client, sid, HEIR_SMALL)
    ids = [d["id"] for d in env["result"]["documents"]]
    assert env["result"]["outcome"] == "heir_small" and "doc.indemnity_bond" in ids and "doc.heir_proof_small" in ids
    sid2 = start(client)
    env2 = taps(client, sid2, HEIR_SMALL[:-1] + [("amount_under_limit", "no")])
    assert env2["result"]["outcome"] == "heir_large" and "doc.surety_bond" in [d["id"] for d in env2["result"]["documents"]]


def test_will_and_dispute_have_documented_routes_not_handoffs(client):
    sid = start(client)
    env = taps(client, sid, HEIR_SMALL[:5] + [("will_exists", "yes")])
    assert env["result"]["outcome"] == "will" and env["phase"] == "RESULT"
    sid2 = start(client)
    env2 = taps(client, sid2, HEIR_SMALL[:4] + [("conflict", "heirs_dispute")])
    assert env2["result"]["outcome"] == "dispute"


def test_locker_path(client):
    sid = start(client)
    env = taps(client, sid, [("topic", "locker"), ("bank", "SBI"), ("role", "nominee"), ("nominee_registered", "yes"), ("conflict", "none")])
    assert env["result"]["outcome"] == "locker_nominee"
    assert any(s["id"] == "s.locker_procedure" for s in env["result"]["statements"])


def test_delayed_claim_path(client):
    sid = start(client)
    env = taps(client, sid, [("topic", "delayed"), ("bank", "SBI"), ("docs_acknowledged", "yes"), ("delay_over_15", "yes")])
    assert env["result"]["outcome"] == "delay_late"
    assert "Bank Rate" in " ".join(s["text"] for s in env["result"]["statements"])
    assert "crh.sbi.bank.in" in " ".join(s["text"] for s in env["result"]["statements"])
    sid2 = start(client)
    env2 = taps(client, sid2, [("topic", "delayed"), ("bank", "SBI"), ("docs_acknowledged", "no")])
    assert env2["result"]["outcome"] == "delay_docs" and "0 things" not in env2["say"]


def test_a_living_nominee_goes_to_a_handoff(client):
    sid = start(client)
    env = taps(client, sid, [("topic", "deposit"), ("bank", "SBI"), ("role", "heir"), ("nominee_exists", "yes"), ("nominee_alive", "yes")])
    assert (env["phase"], env["status"]) == ("HANDOFF", "red")


def test_another_bank_is_blue(client):
    env = reach_result(client, start(client), bank="other")
    assert env["status"] == "blue" and any(s["id"] == "check.other_bank" for s in env["result"]["statements"])


def test_not_sure_twice_gives_amber(client):
    sid = start(client)
    taps(client, sid, [("topic", "deposit"), ("bank", "SBI"), ("role", "nominee")])
    first = tap(client, sid, "nominee_registered", "unsure")
    assert first["phase"] == "COLLECT" and "Nomination Registered" in first["ask"]["hint"]
    second = tap(client, sid, "nominee_registered", "unsure")
    assert (second["phase"], second["status"]) == ("HANDOFF", "amber")


def test_balance_request_is_declined_in_grey(client):
    env = turn(client, start(client), text="mera balance batao")
    assert env["status"] == "grey" and "can't" in env["say"]


def test_digits_are_blocked_and_never_stored(client, settings):
    sid = start(client)
    env = turn(client, sid, text="mera account 9876543210 hai")
    assert env["status"] == "grey" and "account numbers" in env["say"]
    log = settings.data_dir / "logs.jsonl"
    assert (not log.exists()) or "9876543210" not in log.read_text(encoding="utf-8")


# ---------------------------------------------------------------- guided mode reads whole sentences


def test_one_sentence_fills_several_answers(client):
    sid = start(client)
    env = turn(client, sid, text="my husband died, I am the nominee, the account is in SBI")
    assert env["ask"]["slot"] == "conflict" and env["mode"] == "fallback"


def test_a_sentence_with_negation_routes_to_the_heir_path(client):
    sid = start(client)
    env = turn(client, sid, "hinglish", text="mere paas koi nominee nahi hai, main legal heir hoon, SBI mein")
    assert env["ask"]["slot"] == "conflict"
    env = tap(client, sid, "conflict", "none", "hinglish")
    assert env["ask"]["slot"] == "will_exists"


def test_a_sentence_can_carry_the_amount_in_words(client):
    sid = start(client)
    turn(client, sid, "hinglish", text="mere paas koi nominee nahi hai, main legal heir hoon, SBI mein")
    tap(client, sid, "conflict", "none", "hinglish")
    tap(client, sid, "will_exists", "no", "hinglish")
    env = turn(client, sid, "hinglish", text="kul das lakh rupaye hain")
    assert env["phase"] == "RESULT" and env["result"]["outcome"] == "heir_small"
    sid2 = start(client)
    taps(client, sid2, HEIR_SMALL[:6], "hinglish")
    # (the amount question is now pending; a spoken 'bees lakh' answers it as over the limit)
    env2 = turn(client, sid2, "hinglish", text="bees lakh")
    assert env2["result"]["outcome"] == "heir_large"


def test_a_multiple_choice_question_accepts_a_spoken_option(client):
    sid = start(client)
    taps(client, sid, [("topic", "deposit"), ("bank", "SBI")])
    env = turn(client, sid, text="I am the nominee")
    assert env["ask"]["slot"] == "conflict"  # role and nominee_registered were read from the sentence


def test_spoken_sentence_answers_the_pending_yes_no_question(client):
    sid = start(client, "hinglish")
    taps(client, sid, HEIR_SMALL[:4], "hinglish")
    env = turn(client, sid, "hinglish", text="nahi, koi will nahi hai")
    assert env["ask"]["slot"] == "amount_under_limit"


def test_a_question_that_starts_with_no_is_not_taken_as_an_answer(client):
    sid = start(client, "hinglish")
    taps(client, sid, HEIR_SMALL[:4], "hinglish")
    env = turn(client, sid, "hinglish", text="nahi, will ka matlab kya hai?")
    assert env["claims"] == ["term.will"] and env["ask"]["slot"] == "conflict"


def test_unknown_topic_is_amber_and_two_failures_hand_off(client, settings):
    sid = start(client)
    first = turn(client, sid, "hinglish", text="mera ghar kahan hai")
    assert first["status"] == "amber"
    second = turn(client, sid, "hinglish", text="mera ghar kahan hai")
    assert (second["phase"], second["status"]) == ("HANDOFF", "red")
    raw = (settings.data_dir / "logs.jsonl").read_text(encoding="utf-8")
    assert '"topic_terms": ["ghar"]' in raw and "kahan" not in raw
    assert client.get("/api/admin/gaps").json()["gaps"][0]["term"] == "ghar"


def test_glossary_question_is_answered_from_the_kb_without_a_model(client):
    sid = start(client)
    tap(client, sid, "topic", "deposit")
    env = turn(client, sid, "hinglish", text="will matlab kya hota hai?")
    assert env["claims"] == ["term.will"] and "vasiyat" in env["say"].lower()
    assert env["ask"]["slot"] == "bank"


def test_talk_to_a_person_restart_and_back(client):
    sid = start(client)
    reach_result(client, sid)
    env = walk(client, sid, "handoff")
    assert (env["phase"], env["status"]) == ("HANDOFF", "red")
    assert walk(client, sid, "restart")["ask"]["slot"] == "topic"
    sid2 = start(client)
    taps(client, sid2, [("topic", "deposit"), ("bank", "SBI")])
    assert walk(client, sid2, "back")["ask"]["slot"] == "bank"


# ---------------------------------------------------------------- walkthrough


def test_walkthrough_follows_the_real_form_and_the_route(client):
    sid = start(client)
    reach_result(client, sid)
    env = walk(client, sid, "walk_start")
    assert env["phase"] == "WALKTHROUGH" and env["walk"]["annex"] == "Annex I-A" and env["walk"]["total"] == 14
    assert "Annex I-A" in env["say"] and "filled by hand" in env["say"]
    for _ in range(3):
        env = walk(client, sid, "walk_next")
    assert env["walk"]["index"] == 4
    assert walk(client, sid, "walk_back")["walk"]["index"] == 3 and walk(client, sid, "walk_repeat")["walk"]["index"] == 3
    while env["walk"]["index"] < 14:
        env = walk(client, sid, "walk_next")
    assert env["walk"]["bank_only"] is True
    assert walk(client, sid, "walk_next")["phase"] == "RESULT"
    sid2 = start(client)
    taps(client, sid2, HEIR_SMALL)
    env2 = walk(client, sid2, "walk_start")
    assert env2["walk"]["annex"] == "Annex I-B" and env2["walk"]["total"] == 18


def test_walkthrough_voice_commands_and_needs_a_result_first(client):
    sid = start(client)
    assert "after you see the list" in walk(client, sid, "walk_start")["say"]
    reach_result(client, sid)
    turn(client, sid, text="walk me through the form")
    assert turn(client, sid, text="haan")["walk"]["index"] == 2
    assert turn(client, sid, text="dobara")["walk"]["index"] == 2
    assert turn(client, sid, text="pichhla")["walk"]["index"] == 1
    assert turn(client, sid, text="stop")["phase"] == "RESULT"


def test_a_route_with_no_form_walkthrough_cannot_start_one(client):
    sid = start(client)
    env = taps(client, sid, [("topic", "delayed"), ("bank", "SBI"), ("docs_acknowledged", "no")])
    assert env["can_walk"] is False
    assert "do not have a walkthrough" in walk(client, sid, "walk_start")["say"]


# ---------------------------------------------------------------- summary, outcome, privacy


def test_print_summary_has_documents_script_sources_and_no_personal_data(client):
    sid = start(client)
    reach_result(client, sid)
    s = client.get("/api/summary", params={"session": sid}).json()
    assert s["documents"] and s["forms"][0]["annex"] == "Annex I-A" and s["script"]["lines"] and s["sources"]
    assert s["staff_line_en"].startswith("This customer used Bank Saathi")
    blob = json.dumps(s)
    assert not PARA.search(blob) and not re.search(r"\d{6,}", re.sub(r"https?://[^\s\"]+", "", blob))  # links may hold ids
    assert client.get("/api/summary", params={"session": "nope"}).status_code == 404


def test_no_paragraph_numbers_in_any_response(client):
    sid = start(client, "hinglish")
    blobs = [json.dumps(client.get("/api/config").json(), ensure_ascii=False)]
    for lang in ("en", "hinglish", "hi"):
        env = reach_result(client, sid, lang)
        blobs.append(json.dumps(env, ensure_ascii=False))
        blobs.append(json.dumps(walk(client, sid, "walk_start", lang), ensure_ascii=False))
        walk(client, sid, "restart", lang)
    for b in blobs:
        assert not PARA.search(b)


def test_outcome_is_logged_as_categories_only(client, settings):
    sid = start(client)
    assert client.post("/api/outcome", json={"session": sid, "worked": "no", "reason": "missing_document", "another_visit": "yes"}).status_code == 200
    rec = [json.loads(x) for x in (settings.data_dir / "logs.jsonl").read_text().splitlines() if "visit_outcome" in x][0]
    assert rec["worked"] == "no" and rec["reason"] == "missing_document"
    assert client.post("/api/outcome", json={"worked": "free text here"}).status_code == 422


def test_logs_never_hold_what_the_user_said(client, settings):
    sid = start(client)
    turn(client, sid, "hinglish", text="mere pati ka SBI mein FD tha, main nominee hoon")
    reach_result(client, sid)
    raw = (settings.data_dir / "logs.jsonl").read_text(encoding="utf-8")
    assert "mere pati" not in raw and "nominee hoon" not in raw
    allowed = {"ts", "event", "sid", "lang", "mode", "route", "bank", "situation", "phase", "status", "outcome", "step",
               "topic_terms", "worked", "reason", "another_visit", "walkthrough_useful", "tool", "violation"}
    for line in raw.splitlines():
        assert set(json.loads(line)) <= allowed


def test_languages_switch_keeps_state_and_script(client):
    sid = start(client, "en")
    tap(client, sid, "topic", "deposit", "en")
    env = turn(client, sid, "hi", text="")
    assert env["ask"]["slot"] == "bank"
    hindi = tap(client, sid, "bank", "SBI", "hi")
    assert any("ऀ" <= ch <= "ॿ" for ch in hindi["say"]) and hindi["ask"]["options"][0]["label"]


@pytest.mark.parametrize("bad", [{"tap": {"slot": "bank", "value": "HDFC"}}, {"tap": {"slot": "zzz", "value": "x"}}, {"action": "explode"}])
def test_bad_input_never_crashes(client, bad):
    r = client.post("/api/turn", json={"session": start(client), **bad})
    assert r.status_code == 200 and r.json()["say"]
