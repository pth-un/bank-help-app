"""The five tools the agent may call. Facts and decisions come only from here."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .conditions import norm_value
from .engine import Assessment, assess, prune
from .kb import KB, Atom, norm
from .state import SessionState

PHASE_TOOLS: dict[str, set[str]] = {
    "COLLECT": {"set_slots", "assess", "lookup_kb", "handoff"},
    "RESULT": {"set_slots", "assess", "lookup_kb", "walkthrough", "handoff"},
    "WALKTHROUGH": {"walkthrough", "lookup_kb", "handoff"},
    "HANDOFF": {"lookup_kb"},
}

SYNONYMS = {"true": "yes", "false": "no", "y": "yes", "n": "no", "haan": "yes", "ha": "yes", "nahi": "no", "nahin": "no",
            "sbi": "SBI", "other": "other", "another": "other"}


@dataclass
class ToolCtx:
    kb: KB
    state: SessionState
    lang: str
    seen: dict[str, str] = field(default_factory=dict)  # atom id -> all text, for the verifier
    lookup_hits: list[str] = field(default_factory=list)
    lookup_empty: bool = False
    tools_used: list[str] = field(default_factory=list)
    user_text: str | None = None  # what the user said this turn, used to check evidence

    def register(self, atom: Atom) -> None:
        self.seen[atom.id] = atom.all_text()


def current_assessment(ctx: ToolCtx) -> Assessment:
    s = ctx.state
    return assess(ctx.kb, s.slots, s.unsure, s.forced_handoff)


def sync_phase(ctx: ToolCtx) -> Assessment:
    a = current_assessment(ctx)
    s = ctx.state
    if s.phase == "WALKTHROUGH" and (a.phase == "RESULT" or s.standalone):
        return a  # stay in the walkthrough while the result is unchanged, or when it was started from a form code
    if s.phase != a.phase:
        s.event("phase", frm=s.phase, to=a.phase)
    s.phase = a.phase
    if a.phase != "RESULT":
        s.cursor = None
    return a


def atom_payload(kb: KB, atom: Atom, lang: str) -> dict:
    d: dict[str, Any] = {"id": atom.id, "kind": atom.kind, "tags": atom.tags}
    for f in ("name", "detail", "reason", "text", "label", "explain"):
        if atom.fields.get(f):
            d[f] = atom.t(f, lang)
    if atom.optional:
        d["optional"] = True
    return d


def describe(ctx: ToolCtx, a: Assessment, brief: bool = False) -> dict:
    kb, lang = ctx.kb, ctx.lang
    d: dict[str, Any] = {"phase": ctx.state.phase, "route": a.route, "outcome": a.outcome, "status": a.status}
    d["missing"] = [
        {"slot": s, "values": kb.slots[s]["values"], "meaning": kb.slots[s]["meaning"]} for s in a.missing
    ]
    if a.missing:
        hint_id = kb.slots[a.missing[0]].get("hint_atom")
        if hint_id and ctx.state.unsure.get(a.missing[0]):
            hint = kb.atoms[hint_id]
            ctx.register(hint)
            d["hint"] = {"id": hint.id, "text": hint.t("text", lang)}
    if a.handoff_atom:
        atom = kb.atoms[a.handoff_atom]
        ctx.register(atom)
        d["handoff"] = {"id": atom.id, "text": atom.t("text", lang)}
    if a.outcome:
        stmts = [kb.atoms[i] for i in a.statements]
        docs = [kb.atoms[i] for i in a.documents]
        for atom in stmts + docs:
            ctx.register(atom)
        d["statements"] = [{"id": x.id, "text": x.t("text", lang), "tags": x.tags} for x in stmts]
        if not brief:  # the model does not need the list: the screen shows every document with its reason
            d["documents"] = [atom_payload(kb, x, lang) for x in docs]
        else:
            d["note"] = "The screen shows the document list. Do not list or name the documents; say the list is below."
        d["required_count"] = sum(1 for x in docs if not x.optional)
        d["optional_count"] = sum(1 for x in docs if x.optional)
    return d


# ---------------------------------------------------------------- tools


def _canon_value(spec: dict, value: Any) -> str | None:
    v = norm_value(value)
    if not isinstance(v, str):
        return None
    v = SYNONYMS.get(v.strip().lower(), v.strip())
    by_lower = {x.lower(): x for x in spec["values"]}
    if v.lower() in ("no", "nahi", "nahin") and "none" in by_lower:
        v = "none"  # 'no' answers a "is there a court order or dispute?" question
    if v.lower() == "unsure":
        return "unsure"
    return by_lower.get(v.lower())


def apply_slot(ctx: ToolCtx, slot: str, value: Any) -> tuple[bool, str]:
    """Shared by the tool and by button taps. Returns (ok, message)."""
    spec = ctx.kb.slots.get(slot)
    if not spec:
        return False, f"unknown slot {slot!r}; valid slots: {sorted(ctx.kb.slots)}"
    canon = _canon_value(spec, value)
    if canon is None:
        return False, f"value {value!r} is not allowed for {slot}; allowed: {spec['values']}"
    s = ctx.state
    if slot == "entry_ok" and canon == "no":  # "No" at the confirm line: forget the entry and count a failure
        s.slots.pop("entry", None)
        s.slots.pop("entry_ok", None)
        s.failures += 1
        s.event("entry_rejected")
        return True, "no"
    if canon == "unsure":
        s.unsure[slot] = s.unsure.get(slot, 0) + 1
        s.event("unsure", slot=slot, count=s.unsure[slot])
        return True, "unsure"
    s.set_slot(slot, canon)
    s.unsure.pop(slot, None)
    s.failures = 0
    return True, canon


def evidence_problem(ctx: ToolCtx, slot: str, evidence: Any) -> str | None:
    """A model-recorded answer must quote words the user actually said. Returns the problem or None."""
    if not ctx.user_text:
        return "the user's answer was already recorded; there are no new words to record from"
    ev = norm(str(evidence or ""))
    if not ev:
        return "evidence is required: copy the user's own words that show this answer"
    spoken = set(norm(ctx.user_text + " " + " ".join(m["content"] for m in ctx.state.history if m["role"] == "user")).split())
    if not all(tok in spoken for tok in ev.split()):
        return "evidence must be words the user actually said"
    pattern = ctx.kb.slots.get(slot, {}).get("evidence_pattern")
    if pattern and not re.search(pattern, ev, re.I):
        return "the user did not say this: do not guess"
    return None


def set_slots(ctx: ToolCtx, args: dict) -> dict:
    items = args.get("slots")
    if items is None and "slot" in args:
        items = [args]
    if not isinstance(items, list) or not items:
        return {"error": "pass {'slots': [{'slot': ..., 'value': ...}]}"}
    accepted, rejected = [], []
    for it in items:
        if not isinstance(it, dict):
            rejected.append({"item": str(it)[:40], "reason": "not an object"})
            continue
        problem = evidence_problem(ctx, str(it.get("slot", "")), it.get("evidence"))
        if problem:
            rejected.append({"slot": it.get("slot"), "reason": problem})
            continue
        ok, msg = apply_slot(ctx, str(it.get("slot", "")), it.get("value"))
        (accepted if ok else rejected).append({"slot": it.get("slot"), "value": msg} if ok else {"slot": it.get("slot"), "reason": msg})
    prune(ctx.kb, ctx.state.slots)
    a = sync_phase(ctx)
    return {"accepted": accepted, "rejected": rejected, "assessment": describe(ctx, a, brief=True)}


def assess_tool(ctx: ToolCtx, args: dict) -> dict:
    return describe(ctx, sync_phase(ctx))


def lookup_kb(ctx: ToolCtx, args: dict) -> dict:
    query = str(args.get("query", ""))[:200]
    kinds = args.get("kinds")
    kinds = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else None
    hits = ctx.kb.search(query, kinds)
    out = []
    for h in hits:
        atom = ctx.kb.atoms[h["id"]]
        ctx.register(atom)
        ctx.lookup_hits.append(atom.id)
        out.append({**atom_payload(ctx.kb, atom, ctx.lang), "score": h["score"]})
    if not out:
        ctx.lookup_empty = True
        return {"hits": [], "note": "nothing found: tell the user you don't know and to ask at the branch"}
    return {"hits": out}


def _field_view(ctx: ToolCtx, atom: Atom, idx: int, total: int) -> dict:
    ctx.register(atom)
    return {
        "id": atom.id,
        "label": atom.t("label", ctx.lang),
        "explain": atom.t("explain", ctx.lang),
        "fill": atom.extra.get("fill", "hand"),
        "confirm": bool(atom.extra.get("confirm")),
        "index": idx + 1,
        "total": total,
    }


def walkthrough(ctx: ToolCtx, args: dict) -> dict:
    s, kb = ctx.state, ctx.kb
    action = str(args.get("action", "start")).lower()
    available = [f for f in current_assessment(ctx).forms if kb.form(f)]
    form_id = str(args.get("form") or (s.cursor or {}).get("form") or (available[0] if available else ""))
    standalone = bool(args.get("standalone"))
    if action == "start":
        if s.phase not in ("RESULT", "WALKTHROUGH") and not standalone:
            return {"error": "the walkthrough is available only after the result"}
        if not kb.form(form_id):
            return {"error": "not_available", "note": "there is no walkthrough for this form yet"}
        if not standalone and form_id not in available:
            return {"error": "not_available", "note": "this form is not part of your result"}
        s.cursor = {"form": form_id, "idx": 0}
        s.phase = "WALKTHROUGH"
        s.standalone = standalone
    else:
        if not s.cursor:
            return {"error": "no walkthrough is running; use action 'start'"}
        form_id = s.cursor["form"]
        if action == "next":
            s.cursor["idx"] += 1
        elif action == "back":
            s.cursor["idx"] = max(0, s.cursor["idx"] - 1)
        elif action == "stop":
            s.cursor, s.standalone = None, False
            s.phase = current_assessment(ctx).phase  # back to the question or the result the person was on
            return {"stopped": True}
        elif action != "repeat":
            return {"error": f"unknown action {action!r}; use start, next, back, repeat or stop"}
    fields = kb.form_fields(form_id)
    idx = s.cursor["idx"]
    if idx >= len(fields):
        s.cursor, s.standalone = None, False
        s.phase = current_assessment(ctx).phase
        return {"done": True}
    s.event("walk", form=form_id, idx=idx)
    return {"field": _field_view(ctx, fields[idx], idx, len(fields)), "done": False, "form": form_id,
            "annex": kb.form(form_id).extra.get("annex"), "title": kb.form(form_id).t("title", ctx.lang)}


def handoff(ctx: ToolCtx, args: dict) -> dict:
    ctx.state.forced_handoff = ctx.kb.flow["user_handoff_atom"]
    ctx.state.cursor = None
    a = sync_phase(ctx)
    return describe(ctx, a)


TOOLS = {
    "set_slots": set_slots,
    "assess": assess_tool,
    "lookup_kb": lookup_kb,
    "walkthrough": walkthrough,
    "handoff": handoff,
}


def run_tool(ctx: ToolCtx, name: str, args: dict | None) -> dict:
    args = args if isinstance(args, dict) else {}
    if name not in TOOLS:
        return {"error": f"unknown tool {name!r}; tools: {sorted(TOOLS)}"}
    allowed = PHASE_TOOLS.get(ctx.state.phase, set())
    if name not in allowed:
        return {"error": f"tool {name!r} is not available in phase {ctx.state.phase}; available: {sorted(allowed)}"}
    ctx.tools_used.append(name)
    try:
        return TOOLS[name](ctx, args)
    except Exception as exc:  # a tool bug must never crash the turn
        return {"error": f"tool failed: {type(exc).__name__}"}
