from bank_saathi.config import load_settings

VARS = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_TIMEOUT", "LLM_TEMPERATURE", "LLM_MAX_TOKENS", "LLM_JSON_MODE",
        "LLM_EXTRA_BODY", "SARVAM_API_KEY", "SARVAM_STT_MODEL", "SARVAM_TTS_MODEL", "SARVAM_SPEAKER_HI", "SARVAM_SPEAKER_EN"]


def test_empty_variables_from_docker_compose_mean_unset(monkeypatch):
    for v in VARS:
        monkeypatch.setenv(v, "")  # Compose passes "" for a variable that is not set in .env
    s = load_settings()
    assert not s.llm_enabled and not s.sarvam_enabled
    assert (s.llm_model, s.llm_timeout, s.llm_json_mode, s.sarvam_stt_model) == ("qwen3.5-9b", 45.0, "json_object", "saaras:v4")
    assert s.llm_extra_body == {} and s.llm_api_key == "not-needed"


def test_values_are_read_and_bad_numbers_fall_back(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:8001/v1/")
    monkeypatch.setenv("LLM_TIMEOUT", "not-a-number")
    monkeypatch.setenv("LLM_EXTRA_BODY", '{"chat_template_kwargs":{"enable_thinking":false}}')
    monkeypatch.setenv("SARVAM_API_KEY", "abc")
    s = load_settings()
    assert s.llm_enabled and s.llm_base_url == "http://127.0.0.1:8001/v1" and s.llm_timeout == 45.0
    assert s.llm_extra_body["chat_template_kwargs"]["enable_thinking"] is False and s.sarvam_enabled
