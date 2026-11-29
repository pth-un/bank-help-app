"""The agent loop with a scripted fake model. No live model is needed."""
import json

from bank_saathi.agent import Agent, build_system, describe_flow
from bank_saathi.llm import LLMError, parse_action
from bank_saathi.state import SessionState
from bank_saathi.tools import ToolCtx, run_tool

from .conftest import FakeLLM, agent_client, start, tap, taps, turn

NOM = {"topic": "deposit", "bank": "SBI", "role": "nominee", "nominee_registered": "yes"}  # next question: conflict
HEIR_NO_WILL = {"topic": "deposit", "bank": "SBI", "role": "heir", "nominee_exists": "no", "conflict": "none", "will_exists": "no"}


def set_slots(*triples):
    """(slot, value, evidence): the model must quote the user's own words."""
    return {"tool": "set_slots", "args": {"slots": [{"slot": s, "value": v, "evidence": e} for s, v, e in triples]}}


def final(say, claims=(), ask=None):
    return {"final": {"say": say, "claims": list(claims), "ask_slot": ask}}


def final_with(slots, say, claims=(), ask=None):
    return {"final": {"slots": [{"slot": a, "value": b, "evidence": c} for a, b, c in slots], "say": say,
                      "claims": list(claims), "ask_slot": ask}}


def fresh_state(slots=None, lang="hinglish"):
    s = SessionState(id="t", lang=lang)
    s.slots = dict(slots or {})
    return s


def test_parse_action_variants():
    assert parse_action('{"tool":"assess","args":{}}').tool == "assess"
    assert parse_action('```json\n{"final":{"say":"hi","claims":[]}}\n```').say == "hi"
    assert parse_action('<think>hmm</think>{"say":"hi"}').say == "hi"
    assert parse_action('Sure! {"tool":"assess"} done').tool == "assess"
    for bad in ("", "no json here", "[1,2]", '{"foo":1}'):
        try:
            parse_action(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_tool_phase_gating(kb):
    state = fresh_state(NOM)
    ctx = ToolCtx(kb, state, "en")
    assert "not available" in run_tool(ctx, "walkthrough", {"action": "start"})["error"]
    assert "unknown tool" in run_tool(ctx, "delete_everything", {})["error"]
    assert state.cursor is None and state.phase == "COLLECT"


def test_set_slots_validates_values(kb):
    ctx = ToolCtx(kb, fresh_state(), "en")
    ctx.user_text = "money in the bank account, bank is HDFC"
    out = run_tool(ctx, "set_slots", {"slots": [{"slot": "bank", "value": "Citi", "evidence": "HDFC"},
                                                {"slot": "nope", "value": "x", "evidence": "money"},
                                                {"slot": "topic", "value": "deposit", "evidence": "bank account"}]})
    assert len(out["rejected"]) == 2 and out["accepted"][0]["slot"] == "topic"
    assert ctx.state.slots == {"topic": "deposit"}


def test_turn_extracts_slots_then_asks_the_next_question(kb):
    llm = FakeLLM([
        set_slots(("topic", "deposit", "FD"), ("bank", "SBI", "SBI"), ("role", "nominee", "main nominee hoon"),
                  ("nominee_registered", "yes", "main nominee hoon")),
        final("Samajh gaya: SBI mein nominee ke roop mein claim. Kya payment rokne ka court order hai, ya parivaar mein sahmati nahi hai?", [], "conflict"),
    ])
    state = fresh_state()
    res = Agent(kb, llm).run(state, "hinglish", "mere pati ka SBI mein FD tha, main nominee hoon")
    assert res.final and res.final.ask_slot == "conflict" and res.error is None
    assert state.slots["bank"] == "SBI" and len(llm.calls) == 2
    assert "TOOL_RESULT set_slots" in llm.calls[1][-1]["content"]


def test_result_reply_is_an_intro_only_and_retries_once(kb):
    llm = FakeLLM([
        set_slots(("conflict", "none", "koi jhagda nahi")),
        final("Aap nominee hain, 15 din mein paisa milta hai.", [], None),  # states a fact: rejected
        final("Samajh gaya. Neeche zaroori baatein aur list hain.", [], None),
    ])
    state = fresh_state(NOM)
    res = Agent(kb, llm).run(state, "hinglish", "nahi, koi jhagda nahi hai")
    assert res.final is not None and state.phase == "RESULT"
    assert "CHECK FAILED" in llm.calls[2][-1]["content"] and "unsupported_number" in llm.calls[2][-1]["content"]


def test_two_violations_end_in_failure(kb):
    bad = final("Apna OTP bataiye.", [], "conflict")
    llm = FakeLLM([bad, bad])
    res = Agent(kb, llm).run(fresh_state(NOM), "hinglish", "hello")
    assert res.final is None and res.error == "verify" and {v.code for v in res.violations} >= {"forbidden_ask"}


def test_bad_json_and_timeouts_fail_closed(kb):
    assert Agent(kb, FakeLLM(["nonsense", "still nonsense"])).run(fresh_state(), "en", "hi").error == "bad_json"
    assert Agent(kb, FakeLLM([LLMError("Timeout")])).run(fresh_state(), "en", "hi").error.startswith("llm:")


def test_step_limit(kb):
    llm = FakeLLM([{"tool": "assess", "args": {}}] * 6)
    res = Agent(kb, llm, max_steps=4).run(fresh_state(), "en", "hi")
    assert res.error == "max_steps" and len(llm.calls) == 4


# ---------------------------------------------------------------- through the API


def test_api_agent_mode_uses_the_model_sentence(settings):
    c, llm = agent_client(settings, [
        set_slots(("topic", "deposit", "claim")),
        final("Samajh gaya, claim karna hai. Yeh kis bank mein hai?", [], "bank"),
    ])
    sid = start(c, "hinglish")
    env = turn(c, sid, "hinglish", text="mere pati ka claim karna hai")
    assert env["mode"] == "agent" and env["say"].startswith("Samajh gaya")
    assert env["ask"]["slot"] == "bank" and [o["value"] for o in env["ask"]["options"]] == ["SBI", "other"]


def test_api_falls_back_to_guided_mode_when_the_model_fails(settings):
    c, _ = agent_client(settings, [LLMError("down")])
    sid = start(c, "en")
    env = turn(c, sid, "en", text="joint account mein survivor hoon")
    assert env["mode"] == "fallback" and env["ask"]["slot"] == "bank" and env["say"] == "Which bank is it in?"


def test_api_unknown_topic_is_amber_and_logged_as_a_topic_word(settings):
    c, _ = agent_client(settings, [
        {"tool": "lookup_kb", "args": {"query": "ghar kahan"}},
        final("Mujhe pata nahi, branch mein poochhiye.", [], "topic"),
    ])
    sid = start(c, "hinglish")
    env = turn(c, sid, "hinglish", text="mera ghar kahan hai")
    assert env["status"] == "amber" and "nahi pata" in env["say"].lower()
    log = (settings.data_dir / "logs.jsonl").read_text(encoding="utf-8")
    assert '"topic_terms": ["ghar"]' in log and "kahan" not in log


def test_api_side_question_is_answered_from_a_cited_atom(settings):
    c, _ = agent_client(settings, [
        set_slots(("topic", "deposit", "nominee"), ("role", "nominee", "nominee"), ("nominee_registered", "yes", "nominee")),
        final("Ek sawaal: yeh kis bank mein hai?", [], "bank"),
        {"tool": "lookup_kb", "args": {"query": "will matlab"}},
        final("Will, yaani vasiyat, ek likhi hui hidayat hai ki property kise milegi. Yeh kis bank mein hai?", ["term.will"], "bank"),
    ])
    sid = start(c, "hinglish")
    turn(c, sid, "hinglish", text="main nominee hoon")
    env = turn(c, sid, "hinglish", text="will matlab kya hota hai?")
    assert env["claims"] == ["term.will"] and env["ask"]["slot"] == "bank"


# ---------------------------------------------------------------- evidence and one-call turns


def test_a_bank_the_user_never_named_is_rejected(kb):
    ctx = ToolCtx(kb, fresh_state(), "hinglish")
    ctx.user_text = "mere pati ka FD claim karna hai, main nominee hoon"
    out = run_tool(ctx, "set_slots", {"slots": [
        {"slot": "bank", "value": "other", "evidence": "main nominee hoon"},   # quoted words, but they are not a bank
        {"slot": "bank", "value": "SBI", "evidence": "SBI"},                    # a bank nobody mentioned
        {"slot": "topic", "value": "deposit", "evidence": "FD"}]})
    assert len(out["rejected"]) == 2 and ctx.state.slots == {"topic": "deposit"}


def test_evidence_is_required_and_must_be_the_users_words(kb):
    ctx = ToolCtx(kb, fresh_state(), "en")
    ctx.user_text = "I am the nominee"
    out = run_tool(ctx, "set_slots", {"slots": [
        {"slot": "role", "value": "nominee"},                                      # no evidence
        {"slot": "role", "value": "nominee", "evidence": "my husband died"}]})     # not said
    assert len(out["rejected"]) == 2 and not ctx.state.slots


def test_slots_inside_the_final_reply_need_only_one_model_call(kb):
    llm = FakeLLM([final_with([("topic", "deposit", "account")], "Samajh gaya. Yeh kis bank mein hai?", [], "bank")])
    state = fresh_state()
    res = Agent(kb, llm).run(state, "hinglish", "pati ki mrityu ho gayi, account band karna hai")
    assert res.final and res.final.ask_slot == "bank" and len(llm.calls) == 1
    assert state.slots == {"topic": "deposit"}


def test_a_wrong_question_is_corrected_on_the_retry(kb):
    llm = FakeLLM([
        final_with([("topic", "deposit", "account")], "Kya woh nominee jeevit hain?", [], "nominee_alive"),
        final_with([], "Yeh kis bank mein hai?", [], "bank"),
    ])
    res = Agent(kb, llm).run(fresh_state(), "hinglish", "pati ka account hai")
    assert res.final and res.final.ask_slot == "bank" and len(llm.calls) == 2
    assert "Slots still unknown: ['bank'" in llm.calls[1][-1]["content"]


def test_slots_that_complete_the_case_show_the_result_before_the_reply(kb):
    llm = FakeLLM([
        final_with([("conflict", "none", "koi jhagda nahi")], "ok", [], None),
        final_with([], "Samajh gaya. Neeche zaroori baatein aur list hain.", [], None),
    ])
    state = fresh_state(NOM)
    res = Agent(kb, llm).run(state, "hinglish", "nahi, koi jhagda nahi hai")
    assert res.final and state.phase == "RESULT" and len(llm.calls) == 2
    assert "TOOL_RESULT set_slots" in llm.calls[1][-1]["content"] and "s.nominee_no_succession" in llm.calls[1][-1]["content"]


def test_the_prompt_contains_the_question_order_from_the_flow_file(kb):
    flow = describe_flow(kb)
    assert "nominee_registered  (only if role=nominee)" in flow
    assert "nominee_alive  (only if role=heir and nominee_exists=yes)" in flow
    assert flow in build_system(kb, "hinglish", "COLLECT")


def test_slots_in_a_reply_to_a_tap_are_ignored_not_looped_on(kb):
    llm = FakeLLM([final_with([("bank", "SBI", "SBI")], "Aap kaun hain: nominee, joint account ke doosre holder, ya parivaar ke sadasya?", [], "role")])
    state = fresh_state({"topic": "deposit", "bank": "SBI"})
    res = Agent(kb, llm).run(state, "hinglish", None, note="The user tapped the button: bank = SBI")
    assert res.final is not None and res.error is None and len(llm.calls) == 1


def test_the_amount_question_with_15_lakh_passes_the_verifier(kb):
    llm = FakeLLM([final("Kya byaj milakar kul raashi 15 lakh rupaye se kam hai?", [], "amount_under_limit")])
    res = Agent(kb, llm).run(fresh_state({k: v for k, v in HEIR_NO_WILL.items()}), "hinglish", "koi will nahi hai")
    assert res.final is not None and res.error is None


def test_a_result_reached_by_a_tap_still_requires_an_intro_without_facts(settings):
    c, llm = agent_client(settings, [])
    sid = start(c, "hinglish")
    taps(c, sid, [("topic", "deposit"), ("bank", "SBI"), ("role", "nominee"), ("nominee_registered", "yes")], "hinglish")
    llm.replies = [final("Isliye succession certificate nahi chahiye.", [], None), final("Samajh gaya. Ab dekhiye kya laana hai.", [], None)]
    llm.calls.clear()
    env = c.post("/api/turn", json={"session": sid, "lang": "hinglish", "tap": {"slot": "conflict", "value": "none"}}).json()
    assert env["phase"] == "RESULT" and env["mode"] == "agent" and env["say"].startswith("Samajh gaya")
    assert "CHECK FAILED" in llm.calls[1][-1]["content"] and "ASSESSMENT:" in llm.calls[0][-1]["content"]
    # the voice reads the model's sentence, then the rules verbatim from the knowledge base
    assert env["speak"].startswith("Samajh gaya") and "succession certificate" in env["speak"]


def test_history_roles_alternate_and_never_repeat(settings):
    c, llm = agent_client(settings, [
        set_slots(("topic", "deposit", "claim")), final("Yeh kis bank mein hai?", [], "bank"),
        final("Phir se: yeh kis bank mein hai?", [], "bank"),
        final("Theek hai. Yeh kis bank mein hai?", [], "bank"),
    ])
    sid = start(c, "hinglish")
    turn(c, sid, "hinglish", text="mere pati ka claim karna hai")
    turn(c, sid, "hinglish", text="pata nahi kaise karte hain")
    turn(c, sid, "hinglish", text="samajh nahi aaya")
    roles = [m["role"] for m in llm.calls[-1][1:]]
    assert roles[-1] == "user" and all(a != b for a, b in zip(roles, roles[1:])), roles
    user_texts = [m["content"] for m in llm.calls[-1] if m["role"] == "user"]
    assert sum("samajh nahi aaya" in t for t in user_texts) == 1


def test_the_plain_rules_reader_fills_in_what_the_sentence_says_before_the_model_runs(settings):
    c, llm = agent_client(settings, [final("Samajh gaya. Yeh kis bank mein hai?", [], "bank")])
    sid = start(c, "hinglish")
    env = turn(c, sid, "hinglish", text="mere paas koi nominee nahi hai, main legal heir hoon")  # a case the model missed live
    state = c.app.state.store.get(sid)
    assert state.slots["role"] == "heir" and state.slots["nominee_exists"] == "no" and state.slots["topic"] == "deposit"
    assert "Already recorded from the user's words" in llm.calls[0][-1]["content"]
    assert env["mode"] == "agent" and env["ask"]["slot"] == "bank"


def test_a_result_reached_by_the_reader_alone_still_gets_a_short_intro(settings):
    c, llm = agent_client(settings, [final("Samajh gaya. Neeche list aur zaroori baatein hain.", [], None)])
    sid = start(c, "hinglish")
    taps(c, sid, [("topic", "deposit"), ("bank", "SBI"), ("role", "nominee"), ("nominee_registered", "yes")], "hinglish")
    llm.calls.clear()
    llm.replies = [final("Samajh gaya. Neeche list aur zaroori baatein hain.", [], None)]
    env = turn(c, sid, "hinglish", text="koi dispute nahi hai")
    assert env["phase"] == "RESULT" and env["speak"].startswith("Samajh gaya") and "succession certificate" in env["speak"]
    assert "ASSESSMENT:" in llm.calls[0][-1]["content"]
