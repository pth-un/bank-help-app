"""The agent loop: the model proposes actions; tools, the verifier and the rules engine limit them."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .guard import Violation, VerifyCtx, _numbers, verify
from .kb import KB
from .llm import FinalReply, LLMClient, LLMError, ToolCall, parse_action
from .state import SessionState
from .tools import PHASE_TOOLS, ToolCtx, current_assessment, describe, run_tool

MAX_STEPS = 4

LANG_NAME = {
    "en": "English",
    "hinglish": "Hinglish: Hindi written in Roman letters, for example 'aap kaise hain'. Never use Devanagari",
    "hi": "Hindi written in Devanagari script",
}

TOOL_DOCS = {
    "set_slots": "set_slots {\"slots\":[{\"slot\":\"...\",\"value\":\"...\",\"evidence\":\"...\"}]}  Optional: you can also put slots inside the final reply.",
    "assess": "assess {}  Returns what is still missing, or the result (statements and documents) when complete.",
    "lookup_kb": "lookup_kb {\"query\":\"...\"}  Look up the meaning of a term, a document or a rule. Use it for side questions.",
    "walkthrough": "walkthrough {\"action\":\"start|next|back|repeat|stop\"}  Explains the claim form one field at a time.",
    "handoff": "handoff {}  Use when the user asks to talk to a person.",
}

ROUTE_NOTE = (
    "entry is the situation from the user's FIRST sentence only: heir (no nominee, legal heir), joint (joint account, survivor) or nominee. "
    "From that first sentence record only entry (and bank if named). Every other answer comes from the question you ask next. "
    "path is 'nominee' when nominee_registered=yes, or survivorship=yes. path is 'heir' when there is no nominee and no survivorship. "
    "A joint account with a nominee but no survivorship needs the branch. "
    "Dispute, will and amount questions come in that order and only on the heir path. A will does not change the nominee route."
)

EXAMPLES = """EXAMPLES (write your replies in the reply language, not necessarily Hinglish):
USER: mere pati ka SBI mein FD tha, main nominee hoon, claim karna hai
{"final":{"slots":[{"slot":"entry","value":"nominee","evidence":"nominee"},{"slot":"bank","value":"SBI","evidence":"SBI"}],"say":"Samajh gayi: SBI mein nominee ke roop mein claim. Kya maine sahi samjha?","claims":[],"ask_slot":"entry_ok"}}

USER: mere paas koi nominee nahi hai, main legal heir hoon
{"final":{"slots":[{"slot":"entry","value":"heir","evidence":"legal heir"}],"say":"Theek hai, legal heir ke roop mein claim. Kya maine sahi samjha?","claims":[],"ask_slot":"entry_ok"}}

USER: will matlab kya hota hai?
{"tool":"lookup_kb","args":{"query":"will matlab"}}
(TOOL_RESULT returns term.will)
{"final":{"slots":[],"say":"Will, yaani vasiyat, ek likhi hui hidayat hai ki property kise milegi. Ab bataiye: yeh kis bank mein hai?","claims":["term.will"],"ask_slot":"bank"}}
(The question at the end must always match the slot in unknown_now that you ask. Here the bank was unknown, so the question is about the bank.)"""


def _cond_text(c) -> str:
    if c is None:
        return ""
    if "all" in c:
        return " and ".join(_cond_text(x) for x in c["all"])
    if "any" in c:
        return "(" + " or ".join(_cond_text(x) for x in c["any"]) + ")"
    if "eq" in c:
        return f"{c['slot']}={c['eq']}"
    if "in" in c:
        return f"{c['slot']} is one of {c['in']}"
    return str(c)


def describe_flow(kb: KB) -> str:
    """The order in which questions are asked, rendered from knowledge/flow.yaml so it cannot drift."""
    lines = []
    for i, step in enumerate(kb.flow["steps"], 1):
        when = _cond_text(step.get("when"))
        lines.append(f"  {i}. {step['slot']}" + (f"  (only if {when})" if when else ""))
    return "\n".join(lines)


def build_system(kb: KB, lang: str, phase: str) -> str:
    """Everything that never changes comes first, so the model server can reuse its cache of that prefix across
    sessions and languages. The reply language and the tools for the current phase come last."""
    slots = "\n".join(
        f"  {name}: values {spec['values']}: {spec['meaning']}" for name, spec in kb.slots.items()
    )
    tools = "\n".join(f"  {TOOL_DOCS[t]}" for t in TOOL_DOCS if t in PHASE_TOOLS.get(phase, set()))
    return f"""You are Bank Saathi, a calm, patient woman who helps older people in India who must visit a bank branch after a family member has died. You help with only three situations: a claim as a nominee, settling a joint account, and a claim as a legal heir when there is no nominee. You cannot see accounts or money. You never ask for account numbers, OTP, PIN, passwords, names or phone numbers.

You are female. In Hindi and Hinglish always use feminine forms for yourself ("main samajh gayi", "main bata sakti hoon", "main dekh rahi hoon"; in Devanagari "मैं समझ गई", "बता सकती हूँ"). Talk like a kind, patient person sitting next to them, not like a form. Use short, simple sentences. At most 40 words for a reply that asks something, 50 for anything else. Never open with a bare question: first react to what they just said in a few natural words (for example acknowledge it, reassure them that this is common and manageable, or explain in one line why you are asking), then ask. Vary your openings every turn; never repeat the same phrase twice in a row. When it fits, say a short caring line ("take your time", "you are doing fine"), but do not overdo it. Do not mention a death unless the user did.

HOW YOU WORK
- You know no bank rules yourself. Every fact must come from a tool result in this conversation. List the ids of the atoms you used in "claims".
- Decisions (route, outcome, status, documents) come only from the system. Never decide them yourself.
- Do not name a document, form or legal term unless a cited atom contains it.
- Record only what the user clearly said, and quote the user's own words as "evidence". Never guess a slot. If the user did not say it, leave it out.
- Never give legal advice. If you cannot help, say you don't know and tell them to ask at the branch.

EVERY STEP you output exactly one JSON object and nothing else:
  a tool call: {{"tool":"<name>","args":{{...}}}}
  or the final reply: {{"final":{{"slots":[{{"slot":"...","value":"...","evidence":"..."}}],"say":"...","claims":["atom.id"],"ask_slot":"<slot name or null>"}}}}

SLOTS
{slots}

QUESTION ORDER (skip slots already known or not applicable)
{describe_flow(kb)}
{ROUTE_NOTE}

FINAL REPLY RULES
- Put the answers the user just gave in "slots". The system records them before checking your reply.
- Then ask ONE question about the first slot that is still unknown after your slots, following the question order. Set ask_slot to that slot. The STATE shows "unknown_now": the slots still unknown before your reply, each with a question_hint. Keep the meaning of the question_hint and ask it in your own warm, natural words, with a brief human lead-in first. It must still be a single clear question about that slot.
- If the user asked a side question, answer it briefly using lookup_kb, cite it, then ask the question.
- If your slots complete the case, the system shows you the result and you then write the final reply: ONE short, warm sentence (at most 20 words) that tells the user their answer is clear and the list is below. Do NOT state any rule, number, deadline, document or form: the system adds the rules and the list itself. claims is empty and ask_slot is null.
- In other phases ask_slot is null.
- If lookup_kb finds nothing, say you don't know and to ask at the branch. claims is empty.

{EXAMPLES}

REPLY LANGUAGE: {LANG_NAME[lang]}.
TOOLS (phase: {phase})
{tools}"""


@dataclass
class AgentResult:
    final: FinalReply | None
    ctx: ToolCtx
    error: str | None = None
    violations: list[Violation] = field(default_factory=list)
    steps: int = 0


def state_card(state: SessionState, unknown_now: list[dict]) -> dict:
    card = {"phase": state.phase, "slots": state.slots, "unknown_now": unknown_now, "pending_slot": state.pending_slot}
    if state.unsure:
        card["unsure_counts"] = state.unsure
    if state.cursor:
        card["walkthrough"] = state.cursor
    return card


class Agent:
    def __init__(self, kb: KB, llm: LLMClient, max_steps: int = MAX_STEPS):
        self.kb = kb
        self.llm = llm
        self.max_steps = max_steps

    def run(self, state: SessionState, lang: str, user_text: str | None, note: str | None = None,
            phase_before: str | None = None) -> AgentResult:
        """phase_before is the phase before a button tap or yes/no was applied, so that a result reached by
        that tap still requires a cited narration."""
        ctx = ToolCtx(self.kb, state, lang)
        ctx.user_text = user_text
        phase_start = phase_before or state.phase
        messages: list[dict] = [{"role": "system", "content": build_system(self.kb, lang, state.phase)}]
        messages += state.history[-8:]
        unknown = current_assessment(ctx).missing
        hints = [{"slot": s, "question_hint": self.kb.slot_ask(s, lang)} for s in unknown[:2]]
        block = f"STATE: {json.dumps(state_card(state, hints), ensure_ascii=False)}\n"
        if note:
            block += f"NOTE: {note}. The system has already recorded this answer: do not put it in slots. Just write the next reply.\n"
        if state.phase in ("RESULT", "HANDOFF") and state.phase != phase_start:
            # The answer already completed the case. Give the model the result and register its atoms for citing.
            block += f"ASSESSMENT: {json.dumps(describe(ctx, current_assessment(ctx), brief=True), ensure_ascii=False)}\n"
        block += f"USER: {user_text or '(no new text)'}"
        messages.append({"role": "user", "content": block})

        retries = 1
        last_violations: list[Violation] = []
        for step in range(1, self.max_steps + 1):
            try:
                raw = self.llm.chat(messages)
            except LLMError as exc:
                return AgentResult(None, ctx, error=f"llm:{exc}", steps=step)
            try:
                action = parse_action(raw)
            except ValueError as exc:
                if retries > 0:
                    retries -= 1
                    messages += [{"role": "assistant", "content": raw[:500]},
                                 {"role": "user", "content": f"That was not a valid JSON action ({exc}). Output exactly one JSON object."}]
                    continue
                return AgentResult(None, ctx, error="bad_json", steps=step)

            if isinstance(action, ToolCall):
                result = run_tool(ctx, action.tool, action.args)
                state.event("tool", tool=action.tool, error=result.get("error"))
                messages += [{"role": "assistant", "content": json.dumps({"tool": action.tool, "args": action.args}, ensure_ascii=False)},
                             {"role": "user", "content": f"TOOL_RESULT {action.tool}: {json.dumps(result, ensure_ascii=False)}"}]
                # The tool set can change when the phase changes; refresh the system prompt.
                messages[0] = {"role": "system", "content": build_system(self.kb, lang, state.phase)}
                continue

            if action.slots and not user_text:
                action.slots = []  # a tap or bare yes/no was already recorded by the system: nothing to record
            if action.slots:
                # Record the answers first. If any is rejected, or they complete the case, the model sees the
                # outcome and replies on the next call. Otherwise its question is checked below.
                result = run_tool(ctx, "set_slots", {"slots": action.slots})
                state.event("tool", tool="set_slots", error=result.get("error"), rejected=[r.get("reason") for r in result.get("rejected", [])])
                finished = state.phase in ("RESULT", "HANDOFF") and state.phase != phase_start
                if result.get("error") or result.get("rejected") or finished:
                    messages += [{"role": "assistant", "content": json.dumps({"final": action.model_dump()}, ensure_ascii=False)},
                                 {"role": "user", "content": f"TOOL_RESULT set_slots: {json.dumps(result, ensure_ascii=False)}\nNow output the final reply."}]
                    messages[0] = {"role": "system", "content": build_system(self.kb, lang, state.phase)}
                    continue

            violations = self._verify(action, ctx, phase_start)
            if not violations:
                return AgentResult(action, ctx, steps=step)
            last_violations = violations
            if retries > 0:
                retries -= 1
                critique = "; ".join(str(v) for v in violations)
                now = current_assessment(ctx).missing
                messages += [{"role": "assistant", "content": json.dumps({"final": action.model_dump()}, ensure_ascii=False)},
                             {"role": "user", "content": f"CHECK FAILED: {critique}. Slots still unknown: {now}. Output a corrected final JSON (slots you already gave are recorded)."}]
                continue
            return AgentResult(None, ctx, error="verify", violations=violations, steps=step)
        return AgentResult(None, ctx, error="max_steps", violations=last_violations, steps=self.max_steps)

    def _verify(self, final: FinalReply, ctx: ToolCtx, phase_start: str) -> list[Violation]:
        state = ctx.state
        a = current_assessment(ctx)
        missing = a.missing if state.phase == "COLLECT" else []
        intro_only = state.phase in ("RESULT", "HANDOFF") and state.phase != phase_start and not ctx.lookup_hits
        extra: set[str] = set()
        for slot in a.missing:  # numbers in the question being asked, such as "15 lakh", are allowed
            spec = self.kb.slots[slot]
            extra |= _numbers(" ".join(spec["ask"].values()) + " " + spec["meaning"])
        if a.outcome:
            req = sum(1 for d in a.documents if not self.kb.atoms[d].optional)
            extra |= {str(req), str(len(a.documents)), str(len(a.documents) - req)}
        vctx = VerifyCtx(
            lang=ctx.lang, phase=state.phase, missing=missing, seen=ctx.seen,
            lookup_hit_ids=set(ctx.lookup_hits), extra_numbers=extra,
            slot_markers={k: v.get("ask_markers", []) for k, v in self.kb.slots.items()},
            intro_only=intro_only,
        )
        return verify(final.say, final.claims, final.ask_slot, vctx)
