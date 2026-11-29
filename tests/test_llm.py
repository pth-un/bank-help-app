"""LLMClient against a mock OpenAI-compatible server (no real model)."""
import json

import httpx
import pytest

from bank_saathi import llm as llm_mod
from bank_saathi.llm import LLMClient, LLMError


def patch_transport(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(llm_mod.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def make(**kw):
    return LLMClient("http://localhost:8080/v1/", "k", "qwen3.5-9b", **kw)


def test_sends_an_openai_chat_request_with_json_mode_and_extra_body(monkeypatch):
    seen = {}

    def handler(req):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"say":"hi"}'}}]})

    patch_transport(monkeypatch, handler)
    out = make(extra_body={"chat_template_kwargs": {"enable_thinking": False}}).chat([{"role": "user", "content": "x"}])
    assert out == '{"say":"hi"}'
    assert seen["url"] == "http://localhost:8080/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["response_format"] == {"type": "json_object"} and seen["body"]["model"] == "qwen3.5-9b"
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_retries_without_response_format_when_the_server_rejects_it(monkeypatch):
    calls = []

    def handler(req):
        body = json.loads(req.content)
        calls.append("response_format" in body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    patch_transport(monkeypatch, handler)
    assert make().chat([]) == "{}" and calls == [True, False]


@pytest.mark.parametrize("response", [httpx.Response(500, text="boom"), httpx.Response(200, json={"choices": []}),
                                      httpx.Response(200, json={"choices": [{"message": {"content": "  "}}]})])
def test_errors_become_llm_error(monkeypatch, response):
    patch_transport(monkeypatch, lambda req: response)
    with pytest.raises(LLMError):
        make().chat([])


def test_timeout_becomes_llm_error(monkeypatch):
    def handler(req):
        raise httpx.ReadTimeout("slow")

    patch_transport(monkeypatch, handler)
    with pytest.raises(LLMError):
        make().chat([])


def test_think_blocks_are_stripped():
    assert llm_mod.strip_think("<think>reasoning</think>{\"a\":1}") == '{"a":1}'
    assert llm_mod.strip_think("reasoning</think>{\"a\":1}") == '{"a":1}'
