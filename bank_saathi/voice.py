"""Sarvam speech-to-text and text-to-speech, proxied through the backend so the key never reaches the browser.

Endpoints and fields follow Sarvam's REST docs (checked 28 Nov 2026):
  POST {base}/speech-to-text   multipart: file, model, mode, language_code   -> {"transcript": ...}
  POST {base}/text-to-speech   json: text, language_code, model, speaker ... -> {"audios": [base64]}
Header: api-subscription-key. REST speech-to-text accepts at most 30 seconds of audio.
"""
from __future__ import annotations

import asyncio
import importlib.util
import io
import threading
from collections import OrderedDict

import httpx

from .config import Settings

MAX_AUDIO_BYTES = 4 * 1024 * 1024
TTS_CACHE_MAX = 200
_tts_cache: OrderedDict[tuple, tuple[str, str]] = OrderedDict()


class VoiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def lang_code(lang: str) -> str:
    return "en-IN" if lang == "en" else "hi-IN"


def speaker_for(settings: Settings, lang: str) -> str:
    return settings.sarvam_speaker_en if lang == "en" else settings.sarvam_speaker_hi


def _check(settings: Settings) -> None:
    if not settings.sarvam_enabled:
        raise VoiceError(503, "key not set")


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    if resp.status_code == 402:
        raise VoiceError(402, "Sarvam credits are finished")
    if resp.status_code in (401, 403):
        raise VoiceError(502, "Sarvam rejected the key")
    if resp.status_code == 429:
        raise VoiceError(429, "Sarvam rate limit")
    raise VoiceError(502, f"Sarvam error {resp.status_code}")


def stt(settings: Settings, audio: bytes, filename: str, content_type: str, lang: str,
        client: httpx.Client | None = None) -> str:
    _check(settings)
    if not audio:
        raise VoiceError(400, "no audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError(413, "audio too large")
    base_type = (content_type or "audio/webm").split(";")[0].strip() or "audio/webm"
    data = {
        "model": settings.sarvam_stt_model,
        "mode": "codemix" if lang == "hinglish" else "transcribe",
        "language_code": lang_code(lang),
    }
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(30.0))
    try:
        resp = client.post(
            f"{settings.sarvam_base_url}/speech-to-text",
            headers={"api-subscription-key": settings.sarvam_api_key},
            files={"file": (filename or "speech.webm", audio, base_type)},
            data=data,
        )
        _raise_for(resp)
        return str(resp.json().get("transcript", "")).strip()
    except httpx.HTTPError as exc:
        raise VoiceError(502, f"Sarvam unreachable: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()


def tts(settings: Settings, text: str, lang: str, client: httpx.Client | None = None) -> tuple[str, str]:
    """Returns (base64 audio, mime type). Cached, because every character costs credit."""
    _check(settings)
    text = (text or "").strip()[:2500]
    if not text:
        raise VoiceError(400, "no text")
    key = (text, lang, settings.sarvam_tts_model, speaker_for(settings, lang), settings.sarvam_pace)
    if key in _tts_cache:
        _tts_cache.move_to_end(key)
        return _tts_cache[key]
    speaker = speaker_for(settings, lang)
    payload = {
        "text": text,
        "language_code": lang_code(lang),
        "model": settings.sarvam_tts_model,
        "speaker": speaker,
        "pace": settings.sarvam_pace,
        "speech_sample_rate": 22050,
        "output_audio_codec": "mp3",
    }
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(30.0))
    try:
        resp = client.post(
            f"{settings.sarvam_base_url}/text-to-speech",
            headers={"api-subscription-key": settings.sarvam_api_key, "Content-Type": "application/json"},
            json=payload,
        )
        _raise_for(resp)
        audios = resp.json().get("audios") or []
        if not audios:
            raise VoiceError(502, "Sarvam returned no audio")
        result = (audios[0], "audio/mpeg")
    except httpx.HTTPError as exc:
        raise VoiceError(502, f"Sarvam unreachable: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()
    _tts_cache[key] = result
    while len(_tts_cache) > TTS_CACHE_MAX:
        _tts_cache.popitem(last=False)
    return result


# ---------------------------------------------------------------- built-in neural voice (no key)

# Calm, unhurried delivery: a little slower than default, and a touch lower for Hindi.
# Hinglish is Roman-script Hindi; the bilingual Indian-English voice reads it best.
CALM = {"hi": ("-8%", "-2Hz"), "en": ("-6%", "+0Hz"), "hinglish": ("-6%", "+0Hz")}
_neural_cache: OrderedDict[tuple, tuple[str, str]] = OrderedDict()


def neural_available(settings: Settings) -> bool:
    return settings.neural_tts and importlib.util.find_spec("edge_tts") is not None


def neural_voice(settings: Settings, lang: str) -> str:
    return settings.neural_voice_hi if lang == "hi" else settings.neural_voice_en


async def _edge_bytes(text: str, voice: str, rate: str, pitch: str) -> bytes:
    import edge_tts

    out = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).stream():
        if chunk["type"] == "audio":
            out += chunk["data"]
    return bytes(out)


def neural_tts(settings: Settings, text: str, lang: str) -> tuple[str, str]:
    """Returns (base64 mp3, mime). Cached: the same line is never synthesised twice."""
    import base64

    text = (text or "").strip()[:2500]
    if not text:
        raise VoiceError(400, "no text")
    voice = neural_voice(settings, lang)
    rate, pitch = CALM.get(lang, CALM["en"])
    key = (text, voice, rate, pitch)
    if key in _neural_cache:
        _neural_cache.move_to_end(key)
        return _neural_cache[key]
    try:
        data = asyncio.run(asyncio.wait_for(_edge_bytes(text, voice, rate, pitch), timeout=20))
    except Exception as exc:  # no internet, service change, timeout: the browser voice takes over
        raise VoiceError(502, f"neural voice unavailable: {type(exc).__name__}") from exc
    if not data:
        raise VoiceError(502, "neural voice returned no audio")
    result = (base64.b64encode(data).decode("ascii"), "audio/mpeg")
    _neural_cache[key] = result
    while len(_neural_cache) > TTS_CACHE_MAX:
        _neural_cache.popitem(last=False)
    return result


def speak(settings: Settings, text: str, lang: str) -> tuple[str, str]:
    """Best available voice: Sarvam if a key is set, else the built-in neural voice."""
    if settings.sarvam_enabled:
        return tts(settings, text, lang)
    if neural_available(settings):
        return neural_tts(settings, text, lang)
    raise VoiceError(503, "key not set")


def tts_provider(settings: Settings) -> str:
    if settings.sarvam_enabled:
        return "sarvam"
    return "neural" if neural_available(settings) else "browser"


# ---------------------------------------------------------------- built-in speech-to-text (local Whisper)

_whisper = None
_whisper_lock = threading.Lock()
_whisper_state = {"status": "off", "error": ""}  # off | loading | ready | failed
DOMAIN_PROMPT = {
    "hi": "नॉमिनी, एसबीआई, लॉकर, वसीयत, कानूनी वारिस, जॉइंट अकाउंट, एफडी, मृत्यु प्रमाण पत्र, दावा",
    "en": "nominee, SBI, locker, will, legal heir, joint account, fixed deposit, death certificate, claim",
}


def local_stt_available(settings: Settings) -> bool:
    return settings.local_stt and importlib.util.find_spec("faster_whisper") is not None


def _load_whisper(settings: Settings):
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            _whisper_state["status"] = "loading"
            try:
                from faster_whisper import WhisperModel

                root = settings.data_dir / "models"
                root.mkdir(parents=True, exist_ok=True)
                _whisper = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8", download_root=str(root))
            except Exception as exc:  # no internet on first run, disk full ...
                _whisper_state.update(status="failed", error=type(exc).__name__)
                raise
            _whisper_state.update(status="ready", error="")
        return _whisper


def warm_up_local_stt(settings: Settings) -> None:
    """Load (and on first run download) the model in the background so the first listener does not wait."""
    if not local_stt_available(settings):
        return
    _whisper_state["status"] = "loading"

    def work() -> None:
        try:
            _load_whisper(settings)
        except Exception:
            pass

    threading.Thread(target=work, name="whisper-warmup", daemon=True).start()


def local_stt_status() -> str:
    return _whisper_state["status"]


def local_stt(settings: Settings, audio: bytes, lang: str) -> str:
    if not audio:
        raise VoiceError(400, "no audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError(413, "audio too large")
    language = "en" if lang == "en" else "hi"
    try:
        model = _load_whisper(settings)
        segments, _ = model.transcribe(
            io.BytesIO(audio), language=language, beam_size=1, vad_filter=True,
            initial_prompt=DOMAIN_PROMPT[language], condition_on_previous_text=False,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
    except VoiceError:
        raise
    except Exception as exc:
        raise VoiceError(502, f"local speech recognition failed: {type(exc).__name__}") from exc


def transcribe(settings: Settings, audio: bytes, filename: str, content_type: str, lang: str) -> str:
    """Sarvam when a key is set, otherwise the built-in model."""
    if settings.sarvam_enabled:
        return stt(settings, audio, filename, content_type, lang)
    if local_stt_available(settings):
        return local_stt(settings, audio, lang)
    raise VoiceError(503, "key not set")
