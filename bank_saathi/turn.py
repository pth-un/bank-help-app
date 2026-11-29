"""One user event in, one envelope out. Runs the guards, deterministic shortcuts, the agent, and the fallback."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from .agent import Agent
from .commands import parse_nav, parse_yes_no, wants_handoff, wants_restart, wants_walk
from .understand import match_option, understand
from .engine import Assessment, prune
from .guard import decline_topic, has_long_digits, topic_terms
from .kb import KB, LANGS
from .logs import EventLog
from .state import SessionState, SessionStore
from .tools import ToolCtx, apply_slot, current_assessment, run_tool, sync_phase


class TurnIn(BaseModel):
    session: str | None = None
    lang: str = "hinglish"
    text: str | None = None
    tap: dict | None = None
    action: str | None = None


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
        if state.phase == "RESULT" and wants_walk(kb, text):
            return self._action(state, "walk_start")
        if state.phase == "WALKTHROUGH":
            nav = parse_nav(kb, text)
            if nav:
                return self._action(state, {"next": "walk_next", "back": "walk_back", "repeat": "walk_repeat",
                                            "stop": "walk_stop", "help": "ask_branch"}[nav])
        before = state.phase
        if state.phase == "COLLECT" and state.pending_slot:
            slot = state.pending_slot
            if "yes" in kb.slots[slot]["values"]:
                answer = parse_yes_no(kb, text) or parse_yes_no(kb, text, loose=True)  # "nahi, koi will nahi hai" answers a yes/no question
            else:
                answer = match_option(kb, slot, text)  # "family", "court", "nominee" answer a multiple-choice question
            if answer:
                found = understand(kb, text)  # the sentence may also say more than the answer
                found.setdefault(slot, answer)
                ctx = ToolCtx(kb, state, state.lang)
                self._apply_found(ctx, found)
                state.pending_slot = None
                note = "The user answered " + ", ".join(f"{k} = {v}" for k, v in found.items())
                return self._respond(state, None, note, None, before, echo=text)
        return self._respond(state, text, None, text, before)

    def _tap(self, state: SessionState, tap: dict) -> dict:
        before = state.phase
        ctx = ToolCtx(self.kb, state, state.lang)
        ok, msg = apply_slot(ctx, str(tap.get("slot", "")), tap.get("value"))
        if not ok:
            return self._envelope(state, self.kb.s("trouble", state.lang, "msg"), mode="system")
        prune(self.kb, state.slots)
        sync_phase(ctx)
        note = f"The user tapped the button: {tap.get('slot')} = {msg}"
        state.pending_slot = None
        return self._respond(state, None, note, None, before, echo=f"(button) {tap.get('slot')} = {msg}")

    # ------------------------------------------------------------------ actions (always deterministic)

    def _action(self, state: SessionState, action: str) -> dict:
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        if action == "restart":
            state.reset()
            return self._envelope(state, kb.s("greeting", lang, "msg"), mode="system")
        if action == "handoff":
            run_tool_phase_free(ctx, "handoff")
            a = current_assessment(ctx)
            return self._envelope(state, kb.atoms[a.handoff_atom].t("text", lang), mode="system", claims=[a.handoff_atom])
        if action == "back" and state.phase != "WALKTHROUGH":
            if state.slot_order:
                last = state.slot_order.pop()
                state.slots.pop(last, None)
                state.unsure.pop(last, None)
            state.forced_handoff = None
            state.cursor = None
            prune(kb, state.slots)
            state.pending_slot = None
            sync_phase(ctx)
            return self._envelope(state, None, mode="system")
        if action in ("walk_start", "walk_next", "walk_back", "walk_repeat", "walk_stop", "back"):
            verb = {"walk_start": "start", "walk_next": "next", "walk_back": "back", "back": "back",
                    "walk_repeat": "repeat", "walk_stop": "stop"}[action]
            if verb == "start" and state.phase not in ("RESULT", "WALKTHROUGH"):
                return self._envelope(state, kb.s("walk_not_ready", lang, "msg"), mode="system")
            res = run_tool(ctx, "walkthrough", {"action": verb})
            if res.get("error"):
                key = "walk_unavailable" if res["error"] == "not_available" else "trouble"
                return self._envelope(state, kb.s(key, lang, "msg"), mode="system")
            if res.get("done"):
                return self._envelope(state, kb.s("walk_end", lang, "msg"), mode="system")
            if res.get("stopped"):
                return self._envelope(state, self._result_say(state), mode="system")
            say = self._field_say(res["field"], verb == "start", lang, res.get("annex") or "")
            return self._envelope(state, say, mode="system", claims=[res["field"]["id"]])
        if action == "refresh":  # the user switched language: show the same screen again
            if state.phase == "WALKTHROUGH":
                return self._action(state, "walk_repeat")
            return self._envelope(state, None, mode="system")
        if action == "ask_branch":
            return self._envelope(state, kb.s("ask_branch_line", lang, "msg"), mode="system")
        return self._envelope(state, kb.s("trouble", lang, "msg"), mode="system")

    def _field_say(self, f: dict, intro: bool, lang: str, annex: str = "") -> str:
        kb = self.kb
        parts = [kb.s("walk_intro", lang, "msg", annex=annex)] if intro else []
        if f["fill"] == "office":
            parts += [f["label"] + ".", kb.s("bank_part", lang)]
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
        if state.failures >= 2 and state.forced_handoff is None:
            state.forced_handoff = kb.flow["stuck_atom"]
            sync_phase(ToolCtx(kb, state, lang))

        result = None
        phase_before = phase_before or state.phase  # before anything is recorded, so a result reached now is treated as new
        if self.agent is not None and state.phase in ("COLLECT", "RESULT", "WALKTHROUGH"):
            if text and state.phase == "COLLECT":
                # The plain-rules reader goes first: whatever the sentence clearly says is recorded before the model
                # runs, so the model's job is the wording, the side questions and anything ambiguous.
                found = {k: v for k, v in understand(kb, text).items() if k not in state.slots}
                if found:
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
        return self._fallback(state, text_for_gap)

    def _apply_found(self, ctx: ToolCtx, found: dict) -> None:
        """Record answers in the order the questions are asked, then drop any that no longer apply."""
        for step in self.kb.flow["steps"]:
            slot = step["slot"]
            if slot in found and slot not in ctx.state.slots:
                apply_slot(ctx, slot, found[slot])
        prune(self.kb, ctx.state.slots)
        sync_phase(ctx)

    def _fallback(self, state: SessionState, text: str | None) -> dict:
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        if text and state.phase == "COLLECT":
            found = understand(kb, text)  # guided mode: plain rules read the sentence, no model
            self._apply_found(ctx, found)
            if not found:
                return self._no_match(state, text, mode="fallback")
        elif text:
            hit = kb.search(text)
            if hit and hit[0]["score"] >= 0.6:  # a deterministic answer straight from the KB
                atom = kb.atoms[hit[0]["id"]]
                return self._envelope(state, self._with_question(state, self._atom_say(atom, lang)), mode="fallback", claims=[atom.id])
            return self._no_match(state, text, mode="fallback")
        return self._envelope(state, None, mode="fallback")

    def _no_match(self, state: SessionState, text: str | None, mode: str) -> dict:
        kb, lang = self.kb, state.lang
        if text:
            hit = kb.search(text)
            if hit and hit[0]["score"] >= 0.6:
                atom = kb.atoms[hit[0]["id"]]
                state.failures = 0
                return self._envelope(state, self._with_question(state, self._atom_say(atom, lang)), mode=mode, claims=[atom.id])
            self.log.write("gap", sid=state.id, lang=lang, topic_terms=topic_terms(kb, text), mode=mode)
        state.failures += 1
        if state.failures >= 2:
            state.forced_handoff = kb.flow["stuck_atom"]
            sync_phase(ToolCtx(kb, state, lang))
            atom = kb.atoms[kb.flow["stuck_atom"]]
            return self._envelope(state, atom.t("text", lang), mode=mode, claims=[atom.id])
        return self._envelope(state, kb.s("dont_know", lang, "msg"), mode=mode, status="amber")

    def _with_question(self, state: SessionState, say: str) -> str:
        a = current_assessment(ToolCtx(self.kb, state, state.lang))
        if state.phase == "COLLECT" and a.missing:
            return say + " " + self.kb.slot_ask(a.missing[0], state.lang)
        return say

    @staticmethod
    def _atom_say(atom, lang: str) -> str:
        if atom.kind == "document":
            parts = [atom.t("name", lang), atom.t("detail", lang), atom.t("reason", lang)]
            return ". ".join(p.rstrip(".") for p in parts if p) + "."
        return atom.t("text", lang)

    def _result_say(self, state: SessionState) -> str:
        kb, lang = self.kb, state.lang
        a = current_assessment(ToolCtx(kb, state, lang))
        if a.handoff_atom:
            return kb.atoms[a.handoff_atom].t("text", lang)
        if not a.outcome:
            return kb.slot_ask(a.missing[0], lang) if a.missing else kb.s("greeting", lang, "msg")
        stmts = [kb.atoms[i] for i in a.statements][:2]
        required = sum(1 for d in a.documents if not kb.atoms[d].optional)
        tail = [kb.s("bring_n", lang, "msg", n=required)] if required else []
        return " ".join([s.t("text", lang) for s in stmts] + tail)

    # ------------------------------------------------------------------ envelope

    def _envelope(self, state: SessionState, say: str | None, mode: str, status: str | None = None,
                  claims: list[str] | None = None, ask_slot: str | None = None,
                  speak: str | None = None) -> dict:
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
                "question": kb.slot_ask(slot, lang),
                "options": [{"value": v, "label": kb.value_label(v, lang)} for v in spec["values"]],
            }
            hint_id = spec.get("hint_atom")
            if hint_id and state.unsure.get(slot):
                env["ask"]["hint"] = kb.atoms[hint_id].t("text", lang)
            if say is None:
                say = kb.s("pick_situation", lang, "msg") + " " + kb.slot_ask(slot, lang) if slot == "topic" else self._fallback_question(state, slot)
        else:
            state.pending_slot = None

        if phase in ("RESULT", "WALKTHROUGH") and a.outcome:
            env["result"] = self._result_block(a, lang, state.slots.get("bank"))
            if say is None:
                say = self._result_say(state)
        if phase == "HANDOFF" and a.handoff_atom:
            atom = kb.atoms[a.handoff_atom]
            env["handoff"] = {"atom": atom.id, "text": atom.t("text", lang), "tags": self._tags(atom.tags, lang)}
            if say is None:
                say = atom.t("text", lang)
        if phase == "WALKTHROUGH" and state.cursor:
            fields = kb.form_fields(state.cursor["form"])
            idx = state.cursor["idx"]
            if idx < len(fields):
                atom = fields[idx]
                env["walk"] = {
                    "form": state.cursor["form"],
                    "index": idx + 1,
                    "total": len(fields),
                    "label": atom.t("label", lang),
                    "explain": atom.t("explain", lang),
                    "bank_only": atom.extra.get("fill") == "office",
                    "confirm": bool(atom.extra.get("confirm")),
                    "annex": kb.form(state.cursor["form"]).extra.get("annex"),
                }
        env["known"] = {"topic": state.slots.get("topic"), "bank": state.slots.get("bank")}  # categories only
        env["can_walk"] = bool(phase == "RESULT" and a.outcome and any(kb.form(f) for f in a.forms))
        env["say"] = say or ""
        env["speak"] = speak or say or ""  # what the voice reads: may add the verbatim facts to the on-screen sentence
        env["footer"] = kb.s("verified_footer", lang)
        if state.pending_user:
            state.add_history("user", state.pending_user)
            state.pending_user = None
        if say:
            state.add_history("assistant", say)
        self._log_turn(state, mode, a)
        return env

    def _fallback_question(self, state: SessionState, slot: str) -> str:
        kb, lang = self.kb, state.lang
        q = kb.slot_ask(slot, lang)
        hint_id = kb.slots[slot].get("hint_atom")
        if hint_id and state.unsure.get(slot):
            q = kb.atoms[hint_id].t("text", lang) + " " + q
        return q

    def _tags(self, tags: list[str], lang: str) -> list[dict]:
        return [{"tag": t, "label": self.kb.strings["tags"][t].get(lang) or self.kb.strings["tags"][t]["en"]} for t in tags]

    def _result_block(self, a: Assessment, lang: str, bank: str | None = None) -> dict:
        kb = self.kb
        script = None
        if a.scripts:
            sc = kb.atoms[a.scripts[0]]
            script = {"id": sc.id, "lines": sc.t("say", lang).split("\n"), "lines_en": sc.t("say", "en").split("\n"),
                      "tags": self._tags(sc.tags, lang)}
        docs = []
        for i in a.documents:
            d = kb.atoms[i]
            docs.append({
                "id": d.id, "name": d.t("name", lang), "detail": d.t("detail", lang), "reason": d.t("reason", lang),
                "tags": self._tags(d.tags, lang), "optional": d.optional, "form": d.form,
            })
        stmts = [{"id": s.id, "text": s.t("text", lang), "tags": self._tags(s.tags, lang)}
                 for s in (kb.atoms[i] for i in a.statements)]
        forms = [{"id": f, "annex": kb.form(f).extra.get("annex"), "title": kb.form(f).t("title", lang), "available": True}
                 for f in a.forms if kb.form(f)]
        required = sum(1 for d in docs if not d["optional"])
        return {"outcome": a.outcome, "documents": docs, "statements": stmts, "forms": forms, "script": script,
                "sources": kb.public_sources(bank), "required_count": required, "optional_count": len(docs) - required}

    def _log_turn(self, state: SessionState, mode: str, a: Assessment) -> None:
        state.mode_last = mode
        step = a.missing[0] if a.missing else state.phase
        self.log.write("turn", sid=state.id, lang=state.lang, mode=mode, route=a.route, bank=state.slots.get("bank"),
                       situation=state.slots.get("topic"), phase=state.phase, status=a.status, step=step)
        if a.outcome and state.outcome_logged != a.outcome:
            state.outcome_logged = a.outcome
            self.log.write("outcome", sid=state.id, lang=state.lang, route=a.route, bank=state.slots.get("bank"),
                           outcome=a.outcome, status=a.status)

    # ------------------------------------------------------------------ print summary

    def summary(self, state: SessionState) -> dict:
        kb, lang = self.kb, state.lang
        ctx = ToolCtx(kb, state, lang)
        a = current_assessment(ctx)
        bank = state.slots.get("bank")
        block = self._result_block(a, lang, bank) if a.outcome else {}
        docs, forms = block.get("documents", []), block.get("forms", [])
        confirm = [d["name"] for d in docs if any(t["tag"] in ("CHECK", "COMMON") for t in d["tags"])]
        confirm += [kb.atoms[i].t("text", lang) for i in a.statements if "CHECK" in kb.atoms[i].tags]
        unanswered = [kb.slot_ask(s, lang) for s in a.missing]
        handoff = kb.atoms[a.handoff_atom].t("text", lang) if a.handoff_atom else None
        return {
            "title": kb.s("summary_title", lang),
            "situation": kb.value_label(state.slots["topic"], lang) if "topic" in state.slots else None,
            "script": block.get("script"),
            "sources": block.get("sources", []),
            "bank": kb.s("bank_sbi" if bank == "SBI" else "bank_other", lang) if bank else None,
            "documents": docs,
            "forms": forms,
            "hand_filled_note": kb.s("hand_banner", lang),
            "confirm": confirm,
            "unanswered": unanswered,
            "handoff": handoff,
            "footer": kb.s("verified_footer", lang),
            "staff_line": kb.s("summary_staff", lang),
            "staff_line_en": kb.s("summary_staff", "en"),
            "labels": {k: kb.s(k, lang) for k in ("summary_docs", "summary_forms", "summary_confirm", "summary_situation",
                                                  "summary_bank", "summary_sources", "print_now", "bring_if_have", "summary_counter", "counter_english")},
        }


def run_tool_phase_free(ctx: ToolCtx, name: str) -> dict:
    """Run a tool ignoring phase gating (used only by the deterministic 'talk to a person' action)."""
    from .tools import TOOLS

    return TOOLS[name](ctx, {})
