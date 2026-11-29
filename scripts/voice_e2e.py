"""End-to-end voice check with no microphone and no model server (guided mode).

    speak a sentence (built-in neural voice)  ->  built-in speech recognition  ->  conversation  ->  spoken reply

Needs internet (for the neural voice) and the built-in speech model (downloaded on first use).
Run:  .venv/bin/python scripts/voice_e2e.py
"""
import asyncio
import base64
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="saathi-voice-"))
os.environ["LLM_BASE_URL"] = ""  # guided mode: no model

import edge_tts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from bank_saathi.api import create_app  # noqa: E402
from bank_saathi.config import ROOT, load_settings  # noqa: E402

CASES = [
    # (lang, voice used to speak, what the "user" says, words the transcript should contain, expected state afterwards)
    ("en", "en-IN-PrabhatNeural", "My husband died. I am the nominee and the account is in SBI.", ["nominee", "SBI"], {"role": "nominee", "bank": "SBI"}),
    ("hi", "hi-IN-MadhurNeural", "मेरे पिता का खाता है, कोई नॉमिनी नहीं है", ["नॉमिनी"], {"role": "heir", "nominee_exists": "no"}),
    ("en", "en-IN-NeerjaNeural", "I want to open my late mother's locker.", ["locker"], {"topic": "locker"}),
]


async def speak_to_file(text: str, voice: str, path: Path) -> None:
    await edge_tts.Communicate(text, voice).save(str(path))


def main() -> int:
    settings = load_settings()
    settings.data_dir = Path(os.environ["DATA_DIR"])
    settings.local_stt = True
    client = TestClient(create_app(settings))
    print("health:", client.get("/api/health").json())
    cfg = client.get("/api/config").json()["voice"]
    print("voice config:", cfg)
    assert cfg["local_stt"] and cfg["tts"] == "neural", "built-in voice is not enabled"
    wav_dir = Path(tempfile.mkdtemp(prefix="saathi-clips-"))
    store = client.app.state.store
    failures = 0
    for i, (lang, voice, said, words, expect) in enumerate(CASES, 1):
        clip = wav_dir / f"in{i}.mp3"
        t0 = time.time()
        asyncio.run(speak_to_file(said, voice, clip))
        t_speak = time.time() - t0
        t0 = time.time()
        r = client.post("/api/stt", files={"file": (clip.name, clip.read_bytes(), "audio/mpeg")}, data={"lang": lang})
        t_stt = time.time() - t0
        heard = r.json().get("text", "") if r.status_code == 200 else f"<{r.status_code} {r.text[:80]}>"
        sid = client.post("/api/session", json={"lang": lang}).json()["session"]
        env = client.post("/api/turn", json={"session": sid, "lang": lang, "text": heard}).json()
        slots = store.get(sid).slots
        ok_words = all(w.lower() in heard.lower() for w in words)
        ok_state = all(slots.get(k) == v for k, v in expect.items())
        reply = client.post("/api/tts", json={"text": env["say"], "lang": lang})
        ok_reply = reply.status_code == 200 and len(base64.b64decode(reply.json()["audio"])) > 2000
        failures += not (ok_words and ok_state and ok_reply)
        print(f"\\n[{i}] {'PASS' if ok_words and ok_state and ok_reply else 'FAIL'}  ({lang})")
        print(f"    said     : {said}   [synthesised in {t_speak:.1f}s]")
        print(f"    heard    : {heard}   [recognised in {t_stt:.1f}s, words ok={ok_words}]")
        print(f"    state    : {slots}   [expected {expect}, ok={ok_state}]")
        print(f"    replied  : {env['say'][:110]}   [spoken reply ok={ok_reply}]")
    print(f"\\n{len(CASES) - failures}/{len(CASES)} voice round-trips passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
