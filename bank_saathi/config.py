"""Settings read from the environment. The app starts with no .env and no keys."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from .env into the environment, without overriding variables already set."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def _env(name: str, default: str = "") -> str:
    """Empty or blank counts as unset (Docker Compose passes empty strings for unset variables)."""
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _num(name: str, default, cast):
    try:
        return cast(_env(name, str(default)))
    except ValueError:
        return default


def _json_env(name: str) -> dict:
    raw = _env(name)
    if not raw:
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except json.JSONDecodeError:
        return {}


@dataclass
class Settings:
    kb_dir: Path = ROOT / "knowledge"
    data_dir: Path = ROOT / "data"
    static_dir: Path = ROOT / "static"

    # LLM: any OpenAI-compatible endpoint. Empty base URL means "no model": basic mode.
    llm_base_url: str = ""
    llm_api_key: str = "not-needed"
    llm_model: str = "qwen3.5-9b"
    llm_timeout: float = 45.0
    llm_temperature: float = 0.3
    llm_max_tokens: int = 500
    llm_json_mode: str = "json_object"  # json_object | none
    llm_extra_body: dict = field(default_factory=dict)

    # Sarvam voice. Empty key means browser speech only.
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_speaker_hi: str = "priya"
    sarvam_speaker_en: str = "ishita"
    sarvam_pace: float = 1.2  # 1.0 is normal speed
    sarvam_base_url: str = "https://api.sarvam.ai"

    # Built-in neural voice (no key). Off in a bare Settings() so tests never touch the network; load_settings turns it on.
    neural_tts: bool = False
    neural_voice_hi: str = "hi-IN-SwaraNeural"
    neural_voice_en: str = "en-IN-NeerjaNeural"

    # Built-in speech-to-text (a local Whisper model). Off in a bare Settings() so tests never load a model.
    local_stt: bool = False
    whisper_model: str = "small"

    session_ttl_seconds: int = 2 * 60 * 60

    # PRD 8.2: SBI shows green because its published forms match the RBI annexes. Switch off to show blue for SBI too.
    sbi_green: bool = True

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url)

    @property
    def sarvam_enabled(self) -> bool:
        return bool(self.sarvam_api_key)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "kb.sqlite"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "logs.json"  # one JSON object per line (PRD section 16)


def load_settings() -> Settings:
    load_dotenv()
    s = Settings()
    if _env("KB_DIR"):
        s.kb_dir = Path(_env("KB_DIR"))
    if _env("DATA_DIR"):
        s.data_dir = Path(_env("DATA_DIR"))
    s.llm_base_url = _env("LLM_BASE_URL").rstrip("/")
    s.llm_api_key = _env("LLM_API_KEY", s.llm_api_key)
    s.llm_model = _env("LLM_MODEL", s.llm_model)
    s.llm_timeout = _num("LLM_TIMEOUT", s.llm_timeout, float)
    s.llm_temperature = _num("LLM_TEMPERATURE", s.llm_temperature, float)
    s.llm_max_tokens = _num("LLM_MAX_TOKENS", s.llm_max_tokens, int)
    s.llm_json_mode = _env("LLM_JSON_MODE", s.llm_json_mode)
    s.llm_extra_body = _json_env("LLM_EXTRA_BODY")
    # PRD design decision: speech output uses the browser voice only. The neural voice and local speech model are opt-in.
    s.neural_tts = _env("NEURAL_TTS", "off").lower() in ("on", "1", "true", "yes")
    s.neural_voice_hi = _env("TTS_VOICE_HI", s.neural_voice_hi)
    s.neural_voice_en = _env("TTS_VOICE_EN", s.neural_voice_en)
    s.local_stt = _env("LOCAL_STT", "off").lower() in ("on", "1", "true", "yes")
    s.whisper_model = _env("WHISPER_MODEL", s.whisper_model)
    s.sbi_green = _env("SBI_GREEN", "on").lower() not in ("off", "0", "false", "no")
    s.sarvam_api_key = _env("SARVAM_API_KEY")
    s.sarvam_stt_model = _env("SARVAM_STT_MODEL", s.sarvam_stt_model)
    s.sarvam_tts_model = _env("SARVAM_TTS_MODEL", s.sarvam_tts_model)
    s.sarvam_speaker_hi = _env("SARVAM_SPEAKER_HI", s.sarvam_speaker_hi)
    s.sarvam_speaker_en = _env("SARVAM_SPEAKER_EN", s.sarvam_speaker_en)
    s.sarvam_pace = min(2.0, max(0.5, _num("SARVAM_PACE", s.sarvam_pace, float)))
    return s
