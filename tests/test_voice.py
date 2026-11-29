import httpx
import pytest

from bank_saathi import voice
from bank_saathi.config import Settings


def keyed():
    s = Settings()
    s.sarvam_api_key = "test-key"
    return s


def test_stt_sends_the_documented_request():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers["api-subscription-key"], req.content
        return httpx.Response(200, json={"transcript": "mere pati ka claim", "language_code": "hi-IN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    text = voice.stt(keyed(), b"abc", "s.webm", "audio/webm;codecs=opus", "hinglish", client)
    assert text == "mere pati ka claim"
    assert seen["url"].endswith("/speech-to-text") and seen["key"] == "test-key"
    assert b'name="model"' in seen["body"] and b"saaras:v4" in seen["body"] and b"codemix" in seen["body"]
    assert b"hi-IN" in seen["body"]


@pytest.mark.parametrize("status,expected", [(402, 402), (403, 502), (429, 429), (500, 502)])
def test_stt_maps_errors(status, expected):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, json={"error": {}})))
    with pytest.raises(voice.VoiceError) as e:
        voice.stt(keyed(), b"abc", "s.webm", "audio/webm", "en", client)
    assert e.value.status == expected


def test_tts_is_cached_to_save_credit():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.content)
        return httpx.Response(200, json={"audios": ["QUJD"]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    voice._tts_cache.clear()
    assert voice.tts(keyed(), "Namaste", "hi", client) == ("QUJD", "audio/mpeg")
    voice.tts(keyed(), "Namaste", "hi", client)
    assert len(calls) == 1
    body = calls[0].decode()
    assert '"language_code":"hi-IN"' in body.replace(" ", "") and '"speaker":"priya"' in body.replace(" ", "")
    assert "target_language_code" not in body


def test_endpoints_say_key_not_set_without_a_key(client):
    r = client.post("/api/tts", json={"text": "hi", "lang": "en"})
    assert r.status_code == 503 and r.json() == {"error": "key not set"}
    r = client.post("/api/stt", files={"file": ("a.webm", b"abc", "audio/webm")}, data={"lang": "en"})
    assert r.status_code == 503


# ---------------------------------------------------------------- built-in neural voice (network mocked)


def test_neural_voice_is_the_default_provider_and_is_cached(monkeypatch):
    calls = []

    async def fake(text, voice, rate, pitch):
        calls.append((voice, rate, pitch))
        return b"ID3audio"

    monkeypatch.setattr(voice, "_edge_bytes", fake)
    voice._neural_cache.clear()
    s = Settings()
    s.neural_tts = True
    assert voice.tts_provider(s) == "neural"
    audio, mime = voice.speak(s, "Namaste", "hi")
    assert mime == "audio/mpeg" and audio
    voice.speak(s, "Namaste", "hi")
    assert len(calls) == 1  # the second request came from the cache
    assert calls[0] == ("hi-IN-SwaraNeural", "-8%", "-2Hz")  # calm and unhurried
    voice.speak(s, "Hello", "hinglish")
    assert calls[1][0] == "en-IN-NeerjaNeural"


def test_neural_failure_is_a_clean_error_so_the_browser_voice_can_take_over(monkeypatch):
    async def boom(*a, **k):
        raise OSError("no internet")

    monkeypatch.setattr(voice, "_edge_bytes", boom)
    voice._neural_cache.clear()
    s = Settings()
    s.neural_tts = True
    with pytest.raises(voice.VoiceError) as e:
        voice.speak(s, "Namaste", "en")
    assert e.value.status == 502


def test_sarvam_wins_when_a_key_is_set_and_browser_is_the_last_resort():
    s = Settings()
    assert voice.tts_provider(s) == "browser"
    s.neural_tts = True
    assert voice.tts_provider(s) == "neural"
    s.sarvam_api_key = "k"
    assert voice.tts_provider(s) == "sarvam"
