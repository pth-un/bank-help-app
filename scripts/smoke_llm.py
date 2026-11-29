"""Try the real model on a small set of Hinglish / Hindi / English utterances.

Run with your .env (or exported variables) pointing at a running model server:
    LLM_BASE_URL=http://127.0.0.1:8001/v1 .venv/bin/python scripts/smoke_llm.py

It runs the real app in-process, prints what the model understood, how long it took, and whether
the agent answered or the deterministic fallback took over. It writes logs to a temp folder.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="saathi-smoke-"))

from fastapi.testclient import TestClient  # noqa: E402

from bank_saathi.api import create_app  # noqa: E402
from bank_saathi.config import load_settings  # noqa: E402

CASES = [
    ("hinglish", "mere pati ka FD claim karna hai, main nominee hoon", {"topic": "deposit", "role": "nominee"}),
    ("hinglish", "joint account mein survivor hoon, SBI mein", {"role": "survivor", "bank": "SBI"}),
    ("hinglish", "mere paas koi nominee nahi hai, main legal heir hoon", {"role": "heir", "nominee_exists": "no"}),
    ("hinglish", "SBI mein account hai, nominee main hi hoon, pati ki mrityu ho gayi", {"topic": "deposit", "bank": "SBI", "role": "nominee"}),
    ("hi", "मेरे पिता का खाता है, कोई नॉमिनी नहीं है", {"role": "heir", "nominee_exists": "no"}),
    ("en", "My husband died. I am the nominee. The account is in HDFC.", {"topic": "deposit", "bank": "other", "role": "nominee"}),
    ("hinglish", "SBI locker kholna hai, mere paas koi nominee nahi hai", {"topic": "locker", "bank": "SBI"}),
    ("en", "I submitted my claim 20 days ago and the bank still has not paid", {"topic": "delayed"}),
]


def main() -> int:
    settings = load_settings()
    if not settings.llm_enabled:
        print("LLM_BASE_URL is not set. Set it to your model server, for example http://127.0.0.1:8001/v1")
        return 2
    client = TestClient(create_app(settings))
    store = client.app.state.store
    ok = agent = 0
    for lang, text, expect in CASES:
        sid = client.post("/api/session", json={"lang": lang}).json()["session"]
        t0 = time.time()
        env = client.post("/api/turn", json={"session": sid, "lang": lang, "text": text}).json()
        dt = time.time() - t0
        slots = store.get(sid).slots
        good = all(slots.get(k) == v for k, v in expect.items())
        ok += good
        agent += env["mode"] == "agent"
        print(f"[{'PASS' if good else 'FAIL'}] {env['mode']:<8} {dt:5.1f}s  {text}")
        print(f"        slots={slots}")
        print(f"        say={env['say']!r}")
        if not good:
            why = [e for e in store.get(sid).events if e.get("kind") == "tool"]
            print(f"        why: {why}")
    print(f"\nslots correct: {ok}/{len(CASES)}   answered by the agent (not fallback): {agent}/{len(CASES)}")
    log = Path(os.environ["DATA_DIR"]) / "logs.jsonl"
    if log.exists():
        fails = [l for l in log.read_text().splitlines() if "agent_fail" in l]
        print(f"agent failures logged: {len(fails)} (see {log})")
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
