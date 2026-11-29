"""Session state. In RAM only; expires with the session. The persistent log never gets raw text."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class SessionState:
    id: str
    lang: str = "hinglish"
    phase: str = "COLLECT"  # COLLECT | RESULT | WALKTHROUGH | HANDOFF
    slots: dict = field(default_factory=dict)
    slot_order: list = field(default_factory=list)
    unsure: dict = field(default_factory=dict)
    pending_slot: str | None = None
    history: list = field(default_factory=list)  # [{"role","content"}] kept in RAM only
    failures: int = 0
    cursor: dict | None = None  # {"form": "F1", "idx": 0}
    forced_handoff: str | None = None
    events: list = field(default_factory=list)
    mode_last: str = "fallback"
    created: float = field(default_factory=time.time)
    touched: float = field(default_factory=time.time)
    worked_logged: bool = False
    outcome_logged: str | None = None
    pending_user: str | None = None  # the user's line this turn, added to history with the reply
    standalone: bool = False  # a walkthrough started from a form code, with no result behind it
    reading: int | None = None  # index of the checklist item being read aloud
    offer: bool = False  # the "n things to bring, want to hear them?" question is waiting for an answer
    pending_form: str | None = None  # a form recognised from a code, waiting for Haan
    awaiting_form: bool = False  # after an unrecognised form code, the next text is another try at the code
    result_announced: str | None = None  # the route whose plain answer and offer were already given

    def event(self, kind: str, **data) -> None:
        self.events.append({"t": round(time.time(), 2), "kind": kind, **data})
        self.events = self.events[-200:]

    def set_slot(self, slot: str, value: str) -> None:
        self.slots[slot] = value
        if slot in self.slot_order:
            self.slot_order.remove(slot)
        self.slot_order.append(slot)
        self.event("slot_set", slot=slot, value=value)

    def add_history(self, role: str, content: str) -> None:
        """Keep roles alternating: some chat templates reject two messages in a row from one role."""
        if self.history and self.history[-1]["role"] == role:
            self.history[-1]["content"] += " " + content
        else:
            self.history.append({"role": role, "content": content})
        self.history = self.history[-12:]

    def reset(self) -> None:
        keep_lang = self.lang
        fresh = SessionState(id=self.id, lang=keep_lang)
        self.__dict__.update(fresh.__dict__)


class SessionStore:
    def __init__(self, ttl_seconds: int = 7200):
        self.ttl = ttl_seconds
        self._items: dict[str, SessionState] = {}
        self._lock = threading.Lock()

    def create(self, lang: str = "hinglish") -> SessionState:
        with self._lock:
            self._purge()
            state = SessionState(id=uuid.uuid4().hex[:16], lang=lang)
            self._items[state.id] = state
            return state

    def get(self, sid: str | None) -> SessionState | None:
        if not sid:
            return None
        with self._lock:
            state = self._items.get(sid)
            if state:
                state.touched = time.time()
            return state

    def _purge(self) -> None:
        cutoff = time.time() - self.ttl
        for sid in [k for k, v in self._items.items() if v.touched < cutoff]:
            del self._items[sid]
