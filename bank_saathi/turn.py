"""One user event in, one envelope out. Runs the guards, deterministic shortcuts, the agent, and the fallback."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from .agent import Agent
from .commands import parse_nav, parse_yes_no, smalltalk, wants_back, wants_handoff, wants_repeat, wants_restart, wants_walk
from .understand import LIMIT_RUPEES
from .forms import match_form, recognise
from .understand import match_answer_phrase, match_option, out_of_scope, parse_amount, understand
import re
from datetime import datetime, timezone
from .engine import Assessment, prune
from .guard import decline_topic, has_long_digits, topic_terms
from .kb import KB, LANGS, norm
from .logs import EventLog
from .state import SessionState, SessionStore
from .tools import ToolCtx, apply_slot, current_assessment, run_tool, sync_phase


NUMBER_WORDS = {
    "en": ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"],
    "hinglish": ["Zero", "Ek", "Do", "Teen", "Char", "Paanch", "Chhe", "Saat", "Aath"],
    "hi": ["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ"],
}
THINGS = {"en": ("thing", "things"), "hinglish": ("cheez", "cheezein"), "hi": ("चीज़", "चीज़ें")}
MAX_TURN_WORDS = 55


# "how can I check", "kahan dekhun", "कैसे पता करूँ": a question about where to look, not an answer to the question asked
WHERE_RE = re.compile(
    r"\bhow\b.{0,25}\b(check|know|find|tell|verify|see)\b|\bwhere\b.{0,25}\b(check|find|look|see|written|mention)"
    r"|\bkaise\b.{0,25}\b(check|pata|pta|dekh|jaan|maalum|malum|verify)|\bkahan\b.{0,25}\b(dekh|check|likha|milega|pata)"
    r"|कैसे.{0,25}(चेक|पता|देख|जान|मालूम)|कहाँ.{0,25}(देख|चेक|लिखा|पता)|कहां.{0,25}(देख|चेक|लिखा|पता)",
    re.I,
)


def split_turns(text: str, limit: int = MAX_TURN_WORDS) -> list[str]:
    """PRD 5.1: no spoken turn is longer than 60 words. A longer block is split at sentence ends."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", text.strip()) if p.strip()]
    turns: list[str] = []
    for p in parts:
        if turns and len((turns[-1] + " " + p).split()) <= limit:
            turns[-1] += " " + p
        else:
            turns.append(p)
    return turns or [text]


def is_plain(atom_id: str) -> bool:
    return atom_id.startswith("s.plain")


def is_timeline(atom_id: str) -> bool:
    return atom_id.startswith("s.t_")


class TurnIn(BaseModel):
    session: str | None = None
    lang: str = "hinglish"
    text: str | None = None
    tap: dict | None = None
    action: str | None = None
    confidence: float | None = None  # OCR confidence of a photo, 0 to 100


class TurnController:
    def __init__(self, kb: KB, store: SessionStore, log: EventLog, agent: Agent | None):
        self.kb = kb
        self.store = store
        self.log = log
        self.agent = agent

    # ------------------------------------------------------------------ entry

    def handle(self, req: TurnIn) -> dict:
        lang = req.lang if req.lang in LANGS else "hinglish"
        state = self.store.get(req.session) or self.store.create(lang)
        state.lang = lang
        if req.action == "photo":
            return self._photo(state, (req.text or "")[:6000], req.confidence)
        if req.action == "form_code":
            return self._form_code(state, (req.text or "").strip()[:80])
        if req.action:
            return self._action(state, req.action)
        if req.tap:
            return self._tap(state, req.tap)
        text = (req.text or "").strip()[:500]
        if not text:
            return self._envelope(state, self.kb.s("didnt_catch", lang, "msg"), mode="system")
        return self._text(state, text)

    # ------------------------------------------------------------------ text path

    def _text(self, state: SessionState, text: str) -> dict:
        kb, lang = self.kb, state.lang
        if has_long_digits(text):  # never stored, never sent to a model
            return self._envelope(state, kb.s("blocked_digits", lang, "msg"), mode="system", status="grey")
        topic = decline_topic(kb, text)
        if topic:
            self.log.write("decline", sid=state.id, lang=lang, topic_terms=[topic])
            return self._envelope(state, kb.s("decline", lang, "msg"), mode="system", status="grey")
        if wants_restart(kb, text):
            return self._action(state, "restart")
        if wants_handoff(kb, text):
            return self._action(state, "handoff")
        if state.awaiting_form:  # the last code was not recognised: this is another try, not a new request
            return self._form_code(state, text)
        if state.phase == "COLLECT" and out_of_scope(kb, text):
            return self._out_of_scope(state)
        if "annex" in norm(text):
            return self._form_code(state, text)
        if wants_repeat(kb, text):  # "repeat", "dobara", "kya kaha", "फिर से": in any phase, never a failure
            return self._repeat(state)
        if wants_back(kb, text) and state.phase in ("COLLECT", "RESULT") and state.reading is None:
            return self._action(state, "back")
        talk = smalltalk(kb, text)
        if talk and state.phase != "WALKTHROUGH" and state.reading is None:
            return self._small_talk(state, talk)
        if state.pending_form:
            yn = parse_yes_no(kb, text)
            if yn == "yes":
                return self._action(state, "form_confirm")
            if yn == "no":
                state.pending_form = None
                return self._envelope(state, kb.s("form_unknown", lang, "msg"), mode="system", pick_forms=True)
        if state.reading is not None:
            nav = parse_nav(kb, text)
            if nav:
                return self._action(state, {"next": "read_next", "back": "read_back", "repeat": "read_repeat",
                                            "stop": "read_stop", "help": "read_stop"}[nav])
        if state.phase == "RESULT":
            if wants_walk(kb, text):
                return self._action(state, "walk_start")
            if state.offer:
                yn = parse_yes_no(kb, text)
                if yn == "yes":
                    return self._action(state, "read_start")
                if yn == "no":
                    return self._action(state, "offer_no")
        if state.phase == "WALKTHROUGH":
            nav = parse_nav(kb, text)
            if nav:
                return self._action(state, {"next": "walk_next", "back": "walk_back", "repeat": "walk_repeat",
                                            "stop": "walk_stop", "help": "ask_branch"}[nav])
        before = state.phase
        if state.phase == "COLLECT" and state.pending_slot and WHERE_RE.search(text):
            hint_id = kb.slots[state.pending_slot].get("hint_atom")
            if hint_id:  # "how do I check?": say where to look, and nothing else
                atom = kb.atoms[hint_id]
                return self._envelope(state, atom.t("text", lang), mode="system", claims=[atom.id])
        if state.phase == "COLLECT" and state.pending_slot:
            slot = state.pending_slot
            answer = None
            if slot == "entry_ok":
                other = understand(kb, text, have_entry=False).get("entry")
                if other and other != state.slots.get("entry") and not parse_yes_no(kb, text):
                    state.slots["entry"] = other  # "nahi, joint account hai": take the correction, ask to confirm again
                    state.slots.pop("entry_ok", None)
                    state.pending_slot = None
                    prune(kb, state.slots)
                    return self._envelope(state, None, mode="system")
            if slot == "amount_under_limit":
                answer = self._amount_answer(text)
            if answer is None:
                if "yes" in kb.slots[slot]["values"]:
                    answer = (match_answer_phrase(kb, slot, text) or parse_yes_no(kb, text)
                              or parse_yes_no(kb, text, loose=True))  # "koi dispute nahi hai", "nahi, koi will nahi hai"
                elif slot == "entry":
                    answer = None  # the router below reads the situation
                else:
                    answer = match_option(kb, slot, text)
            if answer:
                found = understand(kb, text, have_entry="entry" in state.slots, pending=slot)  # the sentence may also name the bank
                found.pop("entry", None)
                found.setdefault(slot, answer)
                ctx = ToolCtx(kb, state, state.lang)
                self._apply_found(ctx, found)
                state.pending_slot = None
                note = "The user answered " + ", ".join(f"{k} = {v}" for k, v in found.items())
                return self._respond(state, None, note, None, before, echo=text)
        return self._respond(state, text, None, text, before)

    def _out_of_scope(self, state: SessionState) -> dict:
        kb, lang = self.kb, state.lang
        state.forced_handoff = kb.flow["out_of_scope_atom"]
        state.cursor = None
        ctx = ToolCtx(kb, state, lang)
        sync_phase(ctx)
        self.log.write("scope", sid=state.id, lang=lang, situation="out_of_scope")
        atom = kb.atoms[kb.flow["out_of_scope_atom"]]
        return self._envelope(state, atom.t("text", lang), mode="system", claims=[atom.id])

    def _tap(self, state: SessionState, tap: dict) -> dict:
        state.awaiting_form = False
        before = state.phase
        ctx = ToolCtx(self.kb, state, state.lang)
        slot = str(tap.get("slot", ""))
        ok, msg = apply_slot(ctx, slot, tap.get("value"))
        if not ok:
            return self._envelope(state, self.kb.s("trouble", state.lang, "msg"), mode="system")
        if slot == "entry":
            state.slots["entry_ok"] = "yes"  # a button is its own confirmation
        prune(self.kb, state.slots)
        sync_phase(ctx)
        note = f"The user tapped the button: {slot} = {msg}"
        state.pending_slot = None
        return self._respond(state, None, note, None, before, echo=f"(button) {slot} = {msg}")

    # ------------------------------------------------------------------ forms by code

    def _form_code(self, state: SessionState, text: str) -> dict:
        kb, lang = self.kb, state.lang
        if has_long_digits(text):
            return self._envelope(state, kb.s("blocked_digits", lang, "msg"), mode="system", status="grey")
        m = match_form(kb, text)
        state.awaiting_form = False
        if m and m.get("form") and kb.form(m["form"]):
            state.pending_form = m["form"]
            self.log.write("form", sid=state.id, lang=lang, form_code=m["form"])
            title = kb.form(m["form"]).t("title", lang)
            return self._envelope(state, kb.s("form_found", lang, "msg", title=title), mode="system", form_confirm=m["form"])
        state.pending_form = None
        state.awaiting_form = True
        if m and m.get("old_sbi"):
            return self._envelope(state, kb.s("form_old_sbi", lang, "msg"), mode="system", status="blue", pick_forms=True)
        if m and m.get("not_covered"):
            state.awaiting_form = False
            return self._envelope(state, kb.s("form_not_covered", lang, "msg"), mode="system", status="amber")
        self.log.write("form", sid=state.id, lang=lang, form_code="unrecognised")
        return self._envelope(state, kb.s("form_unknown", lang, "msg"), mode="system", status="amber", pick_forms=True)

    def _photo(self, state: SessionState, text: str, confidence: float | None) -> dict:
        """The photo was read on the phone. Only its text arrives here, is matched, and is never stored or logged."""
        kb, lang = self.kb, state.lang
        r = recognise(kb, text, confidence)
        self.log.write("form", sid=state.id, lang=lang, photo_outcome=r["outcome"], form_code=r.get("form"))
        state.awaiting_form = False
        if r["outcome"] == "matched":
            state.pending_form = r["form"]
            title = kb.form(r["form"]).t("title", lang)
            return self._envelope(state, kb.s("form_found", lang, "msg", title=title), mode="system", form_confirm=r["form"])
        state.pending_form = None
        key = {"filled": "photo_filled", "unclear": "photo_unclear", "old_sbi": "form_old_sbi", "not_covered": "form_not_covered"}.get(r["outcome"], "form_unknown")
        return self._envelope(state, kb.s(key, lang, "msg"), mode="system", status="amber", pick_forms=key != "form_not_covered")

    def _start_walk(self, state: SessionState, form_id: str | None, standalone: bool) -> dict:
        from .tools import TOOLS

        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        args = {"action": "start", "standalone": standalone}
        if form_id:
            args["form"] = form_id
        res = TOOLS["walkthrough"](ctx, args)
        if res.get("error"):
            key = "walk_unavailable" if res["error"] == "not_available" else "trouble"
            return self._envelope(state, kb.s(key, lang, "msg"), mode="system")
        state.pending_form = None
        state.reading = None
        say = self._field_say(res["field"], True, lang, res.get("title") or res.get("annex") or "")
        return self._envelope(state, say, mode="system", claims=[res["field"]["id"]])

    # ------------------------------------------------------------------ actions (always deterministic)

    def _action(self, state: SessionState, action: str, lead: str | None = None) -> dict:
        state.awaiting_form = False
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        if action == "restart":
            state.reset()
            return self._envelope(state, kb.s("greeting", lang, "msg"), mode="system")
        if action == "handoff":
            run_tool_phase_free(ctx, "handoff")
            state.reading = None
            a = current_assessment(ctx)
            return self._envelope(state, kb.atoms[a.handoff_atom].t("text", lang), mode="system", claims=[a.handoff_atom])
        if action == "form_confirm":
            if not state.pending_form:
                return self._envelope(state, kb.s("trouble", lang, "msg"), mode="system")
            return self._start_walk(state, state.pending_form, standalone=True)
        if action.startswith("walk_start") and ":" in action:
            form_id = action.split(":", 1)[1]
            if state.phase in ("RESULT", "WALKTHROUGH"):
                return self._start_walk(state, form_id, standalone=False)
            return self._start_walk(state, form_id, standalone=True)
        if action in ("read_start", "read_next", "read_back", "read_repeat", "read_stop", "offer_no"):
            return self._reading(state, action)
        if action == "back" and state.phase != "WALKTHROUGH":
            if state.slot_order:
                last = state.slot_order.pop()
                state.slots.pop(last, None)
                state.unsure.pop(last, None)
            state.forced_handoff = None
            state.cursor = None
            state.reading = None
            prune(kb, state.slots)
            state.pending_slot = None
            sync_phase(ctx)
            return self._envelope(state, None, mode="system")
        if action in ("walk_start", "walk_next", "walk_back", "walk_repeat", "walk_stop", "back"):
            verb = {"walk_start": "start", "walk_next": "next", "walk_back": "back", "back": "back",
                    "walk_repeat": "repeat", "walk_stop": "stop"}[action]
            if verb == "start" and state.phase not in ("RESULT", "WALKTHROUGH"):
                return self._envelope(state, kb.s("walk_not_ready", lang, "msg"), mode="system")
            state.reading = None
            res = run_tool(ctx, "walkthrough", {"action": verb})
            if res.get("error"):
                key = "walk_unavailable" if res["error"] == "not_available" else "trouble"
                return self._envelope(state, kb.s(key, lang, "msg"), mode="system")
            if res.get("done"):
                return self._envelope(state, kb.s("walk_end", lang, "msg"), mode="system")
            if res.get("stopped"):
                return self._envelope(state, self._result_say(state) if state.phase == "RESULT" else None, mode="system")
            say = self._field_say(res["field"], verb == "start", lang, res.get("title") or res.get("annex") or "")
            if lead:
                say = lead + " " + say
            return self._envelope(state, say, mode="system", claims=[res["field"]["id"]])
        if action == "refresh":  # the user switched language: show the same screen again
            if state.phase == "WALKTHROUGH":
                return self._action(state, "walk_repeat")
            return self._envelope(state, None, mode="system")
        if action == "ask_branch":
            return self._envelope(state, kb.s("ask_branch_line", lang, "msg"), mode="system")
        return self._envelope(state, kb.s("trouble", lang, "msg"), mode="system")

    def _reading(self, state: SessionState, action: str, lead: str | None = None) -> dict:
        """PRD 5.1: after the plain answer, the checklist is read one item per turn."""
        kb, lang = self.kb, state.lang
        a = current_assessment(ToolCtx(kb, state, lang))
        if state.phase != "RESULT" or not a.outcome:
            return self._envelope(state, kb.s("trouble", lang, "msg"), mode="system")
        n = len(a.documents)
        if action == "offer_no":
            state.offer = False
            state.reading = None
            return self._envelope(state, None, mode="system")
        if action == "read_start":
            state.offer, state.reading = False, 0
        elif action == "read_next":
            state.reading = (state.reading or 0) + 1
        elif action == "read_back":
            state.reading = max(0, (state.reading or 0) - 1)
        elif action == "read_stop":
            state.reading = None
            return self._envelope(state, None, mode="system")
        if state.reading is not None and state.reading >= n:
            state.reading = None
            return self._envelope(state, kb.s("list_end", lang, "msg"), mode="system")
        env = self._envelope(state, None, mode="system")
        if lead:
            env["say"] = lead + " " + env["say"]
            env["speak"] = env["say"]
            env["turns"] = split_turns(env["say"])
        return env

    def _field_say(self, f: dict, intro: bool, lang: str, annex: str = "") -> str:
        kb = self.kb
        parts = [kb.s("walk_intro", lang, "msg", annex=annex)] if intro else []
        if f["fill"] == "office":
            parts += [f["label"] + ".", kb.s("bank_part_say", lang, "msg")]
        else:
            parts += [f["label"] + ".", f["explain"]]
            if f["confirm"]:
                parts.append(kb.s("confirm_branch", lang))
        return " ".join(parts)

    # ------------------------------------------------------------------ respond (agent or fallback)

    def _respond(self, state: SessionState, text: str | None, note: str | None, text_for_gap: str | None,
                 phase_before: str | None = None, echo: str | None = None) -> dict:
        kb, lang = self.kb, state.lang
        user_line = echo or text or note
        if state.failures >= self._limit() and state.forced_handoff is None:
            state.forced_handoff = kb.flow["stuck_atom"]
            sync_phase(ToolCtx(kb, state, lang))

        result = None
        pre_recorded = False
        phase_before = phase_before or state.phase  # before anything is recorded, so a result reached now is treated as new
        if self.agent is not None and state.phase in ("COLLECT", "RESULT", "WALKTHROUGH"):
            if text and state.phase == "COLLECT":
                # The plain-rules reader goes first: the first sentence only picks the entry point (and the bank).
                found = {k: v for k, v in understand(kb, text, have_entry="entry" in state.slots, pending=state.pending_slot).items() if k not in state.slots}
                if found:
                    pre_recorded = True
                    self._apply_found(ToolCtx(kb, state, lang), found)
                    recorded = [f"{k} = {state.slots[k]}" for k in found if k in state.slots]
                    if recorded:
                        note = "Already recorded from the user's words: " + ", ".join(recorded) + ". Do not record these again"
            result = self.agent.run(state, lang, text, note, phase_before)
        state.pending_user = user_line  # added to history together with the reply, so roles alternate
        if result is not None and result.final is not None:
            if result.ctx.lookup_empty and not result.final.claims:
                return self._no_match(state, text_for_gap, mode="agent")
            speak = None
            if state.phase in ("RESULT", "HANDOFF") and state.phase != phase_before:
                speak = f"{result.final.say} {self._result_say(state)}"  # model's warmth, then the facts verbatim
            return self._envelope(state, result.final.say, mode="agent", claims=result.final.claims,
                                  ask_slot=result.final.ask_slot, speak=speak)
        if result is not None:
            self.log.write("agent_fail", sid=state.id, lang=lang, tool=result.error,
                           violation=",".join(v.code for v in result.violations) or None)
        return self._fallback(state, text_for_gap, pre_recorded)

    def _apply_found(self, ctx: ToolCtx, found: dict) -> None:
        """Record answers in the order the questions are asked, then drop any that no longer apply."""
        for step in self.kb.flow["steps"]:
            slot = step["slot"]
            if slot in found and slot not in ctx.state.slots:
                apply_slot(ctx, slot, found[slot])
        prune(self.kb, ctx.state.slots)
        sync_phase(ctx)

    def _fallback(self, state: SessionState, text: str | None, pre_recorded: bool = False) -> dict:
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        if text and state.phase == "COLLECT":
            found = understand(kb, text, have_entry="entry" in state.slots, pending=state.pending_slot)  # guided mode: plain rules read the sentence
            self._apply_found(ctx, found)
            if not found and not pre_recorded:
                return self._no_match(state, text, mode="fallback")
        elif text:
            hit = kb.search(text)
            if hit and hit[0]["score"] >= 0.6:  # a deterministic answer straight from the KB
                atom = kb.atoms[hit[0]["id"]]
                return self._envelope(state, self._with_question(state, self._atom_say(atom, lang)), mode="fallback", claims=[atom.id])
            return self._no_match(state, text, mode="fallback")
        return self._envelope(state, None, mode="fallback")

    def _limit(self) -> int:
        return int(self.kb.flow.get("failure_limit", 4))

    def _no_match(self, state: SessionState, text: str | None, mode: str) -> dict:
        """The words were not understood. Try again (several times) with the same question; never rush to a person."""
        kb, lang = self.kb, state.lang
        if text:
            hit = kb.search(text)
            if hit and hit[0]["score"] >= 0.6:
                atom = kb.atoms[hit[0]["id"]]
                state.failures = 0
                return self._envelope(state, self._with_question(state, self._atom_say(atom, lang)), mode=mode, claims=[atom.id])
            self.log.write("gap", sid=state.id, lang=lang, topic_terms=topic_terms(kb, text), mode=mode)
        if state.phase != "COLLECT":
            return self._reask(state, mode)  # a result, a form or the list: say the same thing again, no failure counted
        state.failures += 1
        if state.failures >= self._limit():
            state.forced_handoff = kb.flow["stuck_atom"]
            sync_phase(ToolCtx(kb, state, lang))
            atom = kb.atoms[kb.flow["stuck_atom"]]
            return self._envelope(state, atom.t("text", lang), mode=mode, claims=[atom.id])
        a = current_assessment(ToolCtx(kb, state, lang))
        if not a.missing:
            return self._envelope(state, kb.s("dont_know", lang, "msg"), mode=mode, status="amber")
        slot = a.missing[0]
        if slot == "entry":  # nothing chosen yet: say what I can help with, then ask again
            return self._envelope(state, kb.s("dont_know", lang, "msg") + " " + kb.slot_ask("entry", lang), mode=mode, status="amber",
                                  say_en=kb.s("dont_know", "en", "msg") + " " + kb.slot_ask("entry", "en"))
        lead = kb.s("retry", lang, "msg")
        if state.failures >= 2 and "yes" in kb.slots[slot]["values"]:
            lead += " " + kb.s("retry_hint", lang, "msg")
        say = lead + " " + self._fallback_question(state, slot)
        return self._envelope(state, say, mode=mode, say_en=kb.s("retry", "en", "msg") + " " + self._question(state, slot, "en"))

    def _reask(self, state: SessionState, mode: str) -> dict:
        """Unrelated words after the question phase: say sorry, then the current screen's prompt again."""
        kb, lang = self.kb, state.lang
        lead = kb.s("retry", lang, "msg")
        if state.phase == "WALKTHROUGH" and state.cursor:
            return self._action(state, "walk_repeat", lead=lead)
        if state.reading is not None:
            return self._reading(state, "read_repeat", lead=lead)
        if state.phase == "RESULT":
            return self._envelope(state, lead + " " + kb.s("result_hint", lang, "msg"), mode=mode,
                                  say_en=kb.s("retry", "en", "msg") + " " + kb.s("result_hint", "en", "msg"))
        return self._envelope(state, lead, mode=mode)

    def _repeat(self, state: SessionState) -> dict:
        """'repeat', 'dobara', 'kya kaha': say it again. In a question, add the hint when there is one."""
        if state.phase == "WALKTHROUGH" and state.cursor:
            return self._action(state, "walk_repeat")
        if state.reading is not None:
            return self._reading(state, "read_repeat")
        env = self._envelope(state, None, mode="system")
        if env.get("ask") and not env["ask"].get("hint"):
            hint_id = self.kb.slots[env["ask"]["slot"]].get("hint_atom")
            if hint_id:
                env["ask"]["hint"] = self.kb.atoms[hint_id].t("text", state.lang)
        hint = (env.get("ask") or {}).get("hint")
        if hint and hint not in (env.get("speak") or ""):
            env["speak"] = f"{env.get('speak') or env.get('say') or ''} {hint}".strip()
            env["turns"] = split_turns(env["speak"])
        return env

    def _small_talk(self, state: SessionState, kind: str) -> dict:
        kb, lang = self.kb, state.lang
        lead = kb.s(kind, lang, "msg")
        env = self._envelope(state, None, mode="system")
        env["say"] = lead + " " + env["say"] if env["say"] else lead
        env["speak"] = env["say"]
        env["turns"] = split_turns(env["say"])
        return env

    @staticmethod
    def _amount_answer(text: str) -> str | None:
        """'15 lakh se kam' is under; 'zyada', 'above', 'over' is not; a plain amount is compared with 15 lakh."""
        t = norm(text)
        if any(f" {w} " in f" {t} " for w in ("kam", "less", "under", "below", "neeche", "कम", "नीचे")):
            return "yes"
        if any(f" {w} " in f" {t} " for w in ("zyada", "jyada", "more", "above", "over", "upar", "ज़्यादा", "ज्यादा", "ऊपर")):
            return "no"
        amount = parse_amount(text)
        if amount is not None:
            return "yes" if amount < LIMIT_RUPEES else "no"
        return None

    def _with_question(self, state: SessionState, say: str) -> str:
        a = current_assessment(ToolCtx(self.kb, state, state.lang))
        if state.phase == "COLLECT" and a.missing:
            return say + " " + self._question(state, a.missing[0], state.lang)
        return say

    @staticmethod
    def _atom_say(atom, lang: str) -> str:
        if atom.kind == "document":
            parts = [atom.t("name", lang), atom.t("detail", lang), atom.t("reason", lang)]
            return ". ".join(p.rstrip(".") for p in parts if p) + "."
        return atom.t("text", lang)

    def _question(self, state: SessionState, slot: str, lang: str) -> str:
        kb = self.kb
        q = kb.slot_ask(slot, lang)
        if slot == "entry_ok" and state.slots.get("entry"):
            q = kb.s("entry_confirm", lang, "msg", entry=kb.value_label(state.slots["entry"], lang)) + " " + q
        return q

    def _plain(self, a: Assessment, lang: str) -> str:
        for i in a.statements:
            if is_plain(i):
                return self.kb.atoms[i].t("text", lang)
        return ""

    def _offer_line(self, a: Assessment, lang: str) -> str:
        n = sum(1 for d in a.documents if not self.kb.atoms[d].optional)
        words = NUMBER_WORDS.get(lang, NUMBER_WORDS["en"])
        one, many = THINGS.get(lang, THINGS["en"])
        count = f"{words[n] if n < len(words) else n} {one if n == 1 else many}"
        return self.kb.s("offer_items", lang, "msg", n=count)

    def _result_say(self, state: SessionState) -> str:
        kb, lang = self.kb, state.lang
        a = current_assessment(ToolCtx(kb, state, lang))
        if a.handoff_atom:
            return kb.atoms[a.handoff_atom].t("text", lang)
        if not a.outcome:
            return kb.slot_ask(a.missing[0], lang) if a.missing else kb.s("greeting", lang, "msg")
        return self._plain(a, lang)

    # ------------------------------------------------------------------ envelope

    def _envelope(self, state: SessionState, say: str | None, mode: str, status: str | None = None,
                  claims: list[str] | None = None, ask_slot: str | None = None,
                  speak: str | None = None, pick_forms: bool = False, form_confirm: str | None = None,
                  say_en: str | None = None) -> dict:
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        a = current_assessment(ctx)
        phase = state.phase
        env: dict[str, Any] = {"session": state.id, "lang": lang, "mode": mode, "phase": phase,
                               "status": status or a.status, "claims": claims or [], "ask": None}

        if phase == "COLLECT" and a.missing:
            slot = ask_slot if ask_slot in a.missing else a.missing[0]
            spec = kb.slots[slot]
            state.pending_slot = slot
            env["ask"] = {
                "slot": slot,
                "question": self._question(state, slot, lang),
                "options": [{"value": v, "label": kb.value_label(v, lang)} for v in spec["values"]],
            }
            if lang != "en":
                env["ask"]["question_en"] = self._question(state, slot, "en")
            hint_id = spec.get("hint_atom")
            if hint_id and state.unsure.get(slot):
                hint_atom = kb.atoms[hint_id]
                env["ask"]["hint"] = hint_atom.t("text", lang)
                if mode in ("agent", "fallback"):
                    # "I don't know": say where to look and nothing else, instead of the model's lead-in plus the question
                    say, say_en = hint_atom.t("text", lang), hint_atom.t("text", "en")
                    claims = [hint_atom.id]
            if say is None:
                say = (kb.s("pick_situation", lang, "msg") + " " + kb.slot_ask(slot, lang)) if slot == "entry" else self._fallback_question(state, slot)
                say_en = ((kb.s("pick_situation", "en", "msg") + " " + kb.slot_ask(slot, "en")) if slot == "entry"
                          else self._question(state, slot, "en"))
        else:
            state.pending_slot = None

        if phase in ("RESULT", "WALKTHROUGH") and a.outcome:
            env["result"] = self._result_block(a, lang, state.slots.get("bank"))
            fresh = state.result_announced != a.outcome
            if phase == "RESULT" and fresh:
                state.result_announced = a.outcome
                state.offer, state.reading = True, None
            # A side question after the result: answer it and nothing else (no list, no card, no offer again).
            side = phase == "RESULT" and not fresh and say is not None and mode in ("agent", "fallback") and state.reading is None
            if side:
                env["side"] = True
            if say is None and phase == "RESULT":
                say = self._plain(a, lang)
                say_en = self._plain(a, "en")
            if phase == "RESULT":
                if state.reading is not None:
                    docs = a.documents
                    d = kb.atoms[docs[min(state.reading, len(docs) - 1)]]
                    item = f"{d.t('name', lang)}. {d.t('reason', lang)}."
                    env["reading"] = {"index": state.reading + 1, "total": len(docs), "name": d.t("name", lang),
                                      "reason": d.t("reason", lang), "id": d.id}
                    say = item
                    say_en = f"{d.t('name', 'en')}. {d.t('reason', 'en')}."
                elif state.offer and not env.get("side"):
                    env["offer"] = self._offer_line(a, lang)
                    if lang != "en":
                        env["offer_en"] = self._offer_line(a, "en")
                    speak = (speak or say or "") + " " + env["offer"]
        if phase == "HANDOFF" and a.handoff_atom:
            atom = kb.atoms[a.handoff_atom]
            env["handoff"] = {"atom": atom.id, "text": atom.t("text", lang), "tags": self._tags(atom.tags, lang),
                              "summary": self._handoff_summary(state, atom, lang)}
            if say is None:
                say = atom.t("text", lang)
            say_en = atom.t("text", "en")
        if phase == "WALKTHROUGH" and state.cursor:
            fields = kb.form_fields(state.cursor["form"])
            idx = state.cursor["idx"]
            if idx < len(fields):
                atom = fields[idx]
                form_atom = kb.form(state.cursor["form"])
                env["walk"] = {
                    "form": state.cursor["form"],
                    "index": idx + 1,
                    "total": len(fields),
                    "label": atom.t("label", lang),
                    "explain": atom.t("explain", lang),
                    "bank_only": atom.extra.get("fill") == "office",
                    "confirm": bool(atom.extra.get("confirm")),
                    "annex": form_atom.extra.get("annex"),
                    "title": form_atom.t("title", lang),
                    "note": kb.s("walk_note", lang),
                }
                if lang != "en":
                    env["walk"]["label_en"] = atom.t("label", "en")
                    env["walk"]["explain_en"] = atom.t("explain", "en")
        env["known"] = {"entry": state.slots.get("entry"), "bank": state.slots.get("bank")}  # categories only
        env["can_walk"] = bool(phase == "RESULT" and a.outcome and any(kb.form(f) for f in a.forms))
        if pick_forms:
            env["pick_forms"] = True
        if form_confirm:
            f = kb.form(form_confirm)
            env["form_confirm"] = {"id": form_confirm, "annex": f.extra.get("annex"), "title": f.t("title", lang)}
        env["say"] = say or ""
        if say_en and lang != "en" and say_en != say:
            env["say_en"] = say_en
        env["speak"] = speak or say or ""  # what the voice reads: may add the offer line to the on-screen sentence
        hint = (env.get("ask") or {}).get("hint")
        if hint and hint not in env["speak"]:
            env["speak"] = f"{env['speak']} {hint}".strip()  # the voice reads the hint box too, so it matches the screen
        env["turns"] = split_turns(env["speak"]) if env["speak"] else []
        env["footer"] = kb.s("verified_footer", lang)
        if state.pending_user:
            state.add_history("user", state.pending_user)
            state.pending_user = None
        if say:
            state.add_history("assistant", say)
        self._log_turn(state, mode, a)
        return env

    def _handoff_summary(self, state: SessionState, atom, lang: str) -> dict:
        """The hand-off is a mock: a summary card with categories only. No names, no numbers."""
        kb = self.kb
        answers = []
        for slot in state.slot_order:
            if slot in ("entry_ok",) or slot not in state.slots:
                continue
            answers.append({"question": kb.slot_ask(slot, lang), "answer": kb.value_label(state.slots[slot], lang)})
        entry = state.slots.get("entry")
        bank = state.slots.get("bank")
        return {
            "situation": kb.value_label(entry, lang) if entry else None,
            "bank": kb.s("bank_sbi" if bank == "SBI" else "bank_other", lang) if bank else None,
            "answers": answers,
            "reason": atom.t("text", lang),
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }

    def _fallback_question(self, state: SessionState, slot: str) -> str:
        kb, lang = self.kb, state.lang
        q = self._question(state, slot, lang)
        hint_id = kb.slots[slot].get("hint_atom")
        if hint_id and state.unsure.get(slot):
            q = kb.atoms[hint_id].t("text", lang) + " " + q
        return q

    def _tags(self, tags: list[str], lang: str) -> list[dict]:
        return [{"tag": t, "label": self.kb.strings["tags"][t].get(lang) or self.kb.strings["tags"][t]["en"]} for t in tags]

    def _result_block(self, a: Assessment, lang: str, bank: str | None = None) -> dict:
        kb = self.kb
        docs = []
        for i in a.documents:
            d = kb.atoms[i]
            docs.append({
                "id": d.id, "name": d.t("name", lang), "detail": d.t("detail", lang), "reason": d.t("reason", lang),
                "tags": self._tags(d.tags, lang), "optional": d.optional, "form": d.form,
                "name_en": d.t("name", "en") if lang != "en" else None,
                "reason_en": d.t("reason", "en") if lang != "en" else None,
            })
        plain = self._plain(a, lang)
        timeline, stmts, also = [], [], None
        for i in a.statements:
            atom = kb.atoms[i]
            row = {"id": atom.id, "text": atom.t("text", lang), "tags": self._tags(atom.tags, lang),
                   "text_en": atom.t("text", "en") if lang != "en" else None}
            if is_plain(i):
                continue
            if is_timeline(i):
                timeline.append(row)
            elif i == "s.common_also":
                also = row  # one line after the checklist: not ticked, not counted
            else:
                stmts.append(row)
        forms = []
        for f in a.forms:
            fa = kb.form(f)
            if fa:
                forms.append({"id": f, "annex": fa.extra.get("annex"), "title": fa.t("title", lang),
                              "also": fa.aliases, "available": True})
        required = sum(1 for d in docs if not d["optional"])
        return {"outcome": a.outcome, "plain": plain, "plain_en": self._plain(a, "en") if lang != "en" else None,
                "documents": docs, "statements": stmts, "timeline": timeline, "also_ask": also, "forms": forms,
                "sources": kb.public_sources(bank), "required_count": required, "optional_count": 0,
                "ready_note": kb.s("get_ready_note", lang)}

    def _log_turn(self, state: SessionState, mode: str, a: Assessment) -> None:
        state.mode_last = mode
        step = a.missing[0] if a.missing else state.phase
        self.log.write("turn", sid=state.id, lang=state.lang, mode=mode, route=a.route, bank=state.slots.get("bank"),
                       situation=state.slots.get("entry"), phase=state.phase, status=a.status, step=step)
        if a.outcome and state.outcome_logged != a.outcome:
            state.outcome_logged = a.outcome
            self.log.write("outcome", sid=state.id, lang=state.lang, route=a.route, bank=state.slots.get("bank"),
                           outcome=a.outcome, status=a.status)

    # ------------------------------------------------------------------ print summary (PRD section 14)

    def summary(self, state: SessionState) -> dict:
        """PRD 14, reworked: what the person told me, what it means, what to bring, and the exact next steps and
        questions at the bank. Every line appears once."""
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        a = current_assessment(ctx)
        bank = state.slots.get("bank")
        block = self._result_block(a, lang, bank) if a.outcome else {}
        seen: set[str] = set()

        def once(items: list[str]) -> list[str]:
            out = []
            for x in items:
                key = norm(x)
                if key and key not in seen:
                    seen.add(key)
                    out.append(x)
            return out

        told = []  # what the person told me, in the order they answered
        for slot in state.slot_order:
            if slot in ("entry_ok", "entry") or slot not in state.slots:
                continue
            told.append({"question": kb.slot_ask(slot, lang), "answer": kb.value_label(state.slots[slot], lang)})
        for slot, n in state.unsure.items():
            if n and slot not in state.slots:
                told.append({"question": kb.slot_ask(slot, lang), "answer": kb.value_label("unsure", lang)})
        unanswered = once([kb.slot_ask(s, lang) for s in a.missing if s not in state.unsure])

        key = a.outcome or a.handoff_atom
        steps = []
        if key:
            sctx = {**state.slots, "route": a.route} if a.route else dict(state.slots)
            steps = once([x.t("text", lang) for x in kb.steps_for(key, sctx)])
        elif state.slots.get("entry"):
            steps = once([kb.s("summary_unfinished", lang)])

        docs = []
        for d in block.get("documents", []):
            d = dict(d)
            if d.get("form"):
                d["detail"] = ""  # the forms block lists the form labels; do not print them twice
            docs.append(d)
        forms = block.get("forms", [])
        entry = state.slots.get("entry")
        meaning = block.get("plain") or (kb.atoms[a.handoff_atom].t("text", lang) if a.handoff_atom else "")
        english = lang != "en"
        return {
            "title": kb.s("summary_title", lang),
            "situation": kb.value_label(entry, lang) if entry else None,
            "bank": kb.s("bank_sbi" if bank == "SBI" else "bank_other", lang) if bank else None,
            "told": told,
            "meaning": meaning,
            "documents": docs,
            "forms": [{"id": f["id"], "annex": f["annex"], "title": f["title"], "also": f["also"]} for f in forms],
            "forms_note": kb.s("hand_banner", lang) if forms else "",
            "steps": steps,
            "unanswered": unanswered,
            "sources": block.get("sources", []),
            "footer": kb.s("verified_footer", lang),
            "staff_line": kb.s("summary_staff", lang),
            "staff_line_en": kb.s("summary_staff", "en") if english else None,  # English only once
            "labels": {k: kb.s(k, lang) for k in ("summary_docs", "summary_forms", "summary_situation", "summary_bank",
                                                  "summary_sources", "print_now", "summary_told", "summary_meaning",
                                                  "summary_steps", "summary_unanswered")},
        }


def run_tool_phase_free(ctx: ToolCtx, name: str) -> dict:
    """Run a tool ignoring phase gating (used only by the deterministic 'talk to a person' action)."""
    from .tools import TOOLS

    return TOOLS[name](ctx, {})
