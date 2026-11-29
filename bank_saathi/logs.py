"""Persistent log. Categories only: never transcripts, names, numbers, photos or audio."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ALLOWED = {
    "ts", "event", "sid", "lang", "mode", "route", "bank", "situation", "phase", "status", "outcome", "step",
    "topic_terms", "worked", "reason", "another_visit", "walkthrough_useful", "tool", "violation",
}
_lock = threading.Lock()


class EventLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def write(self, event: str, **fields) -> None:
        rec = {"ts": int(time.time()), "event": event}
        rec.update({k: v for k, v in fields.items() if k in ALLOWED and v is not None})
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _lock, self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass  # logging must never break a turn

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def gaps(self) -> list[dict]:
        seen: dict[str, dict] = {}
        for rec in self.read():
            if rec.get("event") != "gap":
                continue
            for term in rec.get("topic_terms", ["other"]):
                item = seen.setdefault(term, {"term": term, "count": 0, "first_seen": rec["ts"]})
                item["count"] += 1
        return sorted(seen.values(), key=lambda x: -x["count"])
