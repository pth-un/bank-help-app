"""The rules engine. Pure functions over slots. The model never decides any of this."""
from __future__ import annotations

from dataclasses import dataclass, field

from .conditions import evaluate
from .kb import KB


def derive_path(slots: dict) -> str | None:
    """Who is entitled to be paid: the nominee (or surviving joint holder), the heirs, or nobody yet (handoff)."""
    role = slots.get("role")
    if role == "nominee":
        return {"yes": "nominee", "no": "heir"}.get(slots.get("nominee_registered"))
    if role == "survivor":
        return {"yes": "nominee", "no": "heir"}.get(slots.get("survivorship"))
    if role == "heir":
        exists = slots.get("nominee_exists")
        if exists == "no":
            return "heir"
        if exists == "yes":
            return {"yes": "handoff", "no": "heir"}.get(slots.get("nominee_alive"))
    return None


def derive_route(slots: dict) -> str | None:
    """The documented route: nominee, heir_small, heir_large, will, dispute, locker_*, or delay_*."""
    topic = slots.get("topic")
    if topic == "delayed":
        ack = slots.get("docs_acknowledged")
        if ack == "no":
            return "delay_docs"
        if ack == "yes":
            return {"yes": "delay_late", "no": "delay_wait"}.get(slots.get("delay_over_15"))
        return None
    if topic not in ("deposit", "locker"):
        return None
    path, conflict = derive_path(slots), slots.get("conflict")
    if path in (None, "handoff") or conflict in (None, "court_order"):
        return None
    if path == "nominee":
        return "nominee" if topic == "deposit" else "locker_nominee"
    will = slots.get("will_exists")
    if topic == "locker":
        if conflict == "heirs_dispute" or will == "yes":
            return "locker_other"
        return "locker_heir" if will == "no" else None
    if conflict == "heirs_dispute":
        return "dispute"
    if will == "yes":
        return "will"
    if will == "no":
        return {"yes": "heir_small", "no": "heir_large"}.get(slots.get("amount_under_limit"))
    return None


def context(slots: dict) -> dict:
    ctx = {k: v for k, v in slots.items() if v not in (None, "unsure")}
    path = derive_path(ctx)
    if path:
        ctx["path"] = path
    route = derive_route(ctx)
    if route:
        ctx["route"] = route
    return ctx


def prune(kb: KB, slots: dict) -> None:
    """Drop answers to questions that no longer apply (for example after the user changes a reply)."""
    changed = True
    while changed:
        changed = False
        ctx = context(slots)
        for step in kb.flow["steps"]:
            if step.get("when") is not None and not evaluate(step["when"], ctx) and step["slot"] in slots:
                del slots[step["slot"]]
                changed = True
                break


@dataclass
class Assessment:
    route: str | None = None
    missing: list[str] = field(default_factory=list)
    outcome: str | None = None  # the route, once everything needed is answered
    status: str | None = None  # green | blue | amber | red | None while collecting
    handoff_id: str | None = None
    handoff_atom: str | None = None
    documents: list[str] = field(default_factory=list)
    statements: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    forms: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.outcome is not None

    @property
    def terminal(self) -> bool:
        return self.outcome is not None or self.handoff_atom is not None

    @property
    def phase(self) -> str:
        if self.handoff_atom:
            return "HANDOFF"
        if self.outcome:
            return "RESULT"
        return "COLLECT"


def assess(kb: KB, slots: dict, unsure: dict | None = None, forced: str | None = None) -> Assessment:
    unsure = unsure or {}
    ctx = context(slots)
    out = Assessment(route=ctx.get("route"))
    flow = kb.flow

    if forced:
        out.status, out.handoff_id, out.handoff_atom = "red", "H_USER", forced
        return out
    for d in flow["decisions"]:
        if evaluate(d["if"], ctx):
            out.status, out.handoff_id, out.handoff_atom = "red", d["id"], d["atom"]
            return out
    if any(n >= flow["unsure_limit"] for n in unsure.values()):
        out.status, out.handoff_id, out.handoff_atom = "amber", "A_UNSURE", flow["unsure_atom"]
        return out

    for step in flow["steps"]:
        if step["slot"] in ctx:
            continue
        if step.get("when") is None or evaluate(step["when"], ctx):
            out.missing.append(step["slot"])
    if out.missing:
        return out
    if not out.route:  # every question answered but no route: should not happen; never guess
        out.status, out.handoff_id, out.handoff_atom = "amber", "A_NO_ROUTE", flow["unsure_atom"]
        return out

    out.outcome = out.route
    out.status = "green" if ctx.get("bank") == "SBI" else "blue"
    out.documents = [a.id for a in kb.documents_for(ctx)]
    out.statements = [a.id for a in kb.statements_for(out.outcome, ctx)]
    out.scripts = [a.id for a in kb.scripts_for(out.outcome)]
    forms: list[str] = []
    for doc_id in out.documents:
        f = kb.atoms[doc_id].form
        if f and f not in forms:
            forms.append(f)
    out.forms = forms
    return out
