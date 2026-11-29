"""Persistent log. Categories only: never transcripts, names, numbers, photos or audio."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ALLOWED = {
    "ts", "event", "sid", "lang", "mode", "route", "bank", "situation", "phase", "status", "outcome", "step",
    "topic_terms", "worked", "reason", "another_visit", "walkthrough_useful", "tool", "violation",
    "form_code", "photo_outcome", "term", "verified",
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
        """Unmatched topic terms and unrecognised photos or form codes: count, first-seen date, verified flag."""
        seen: dict[str, dict] = {}
        verified: dict[str, bool] = {}
        for rec in self.read():
            ev = rec.get("event")
            if ev == "verified":
                verified[rec.get("term", "")] = bool(rec.get("verified"))
            elif ev == "gap":
                for term in rec.get("topic_terms", ["other"]):
                    item = seen.setdefault(term, {"term": term, "kind": "topic", "count": 0, "first_seen": rec["ts"]})
                    item["count"] += 1
            elif ev == "form" and (rec.get("form_code") == "unrecognised" or rec.get("photo_outcome") in ("unrecognised", "unclear", "filled")):
                item = seen.setdefault("photo:unrecognised", {"term": "photo:unrecognised", "kind": "photo", "count": 0, "first_seen": rec["ts"]})
                item["count"] += 1
        for term, item in seen.items():
            item["verified"] = verified.get(term, False)
        return sorted(seen.values(), key=lambda x: -x["count"])
