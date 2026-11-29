"""A thin client for any OpenAI-compatible chat endpoint (llama.cpp, Ollama, DeepInfra, Together ...)."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


class LLMError(Exception):
    pass


class ToolCall(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


class FinalReply(BaseModel):
    say: str = ""
    claims: list[str] = Field(default_factory=list)
    ask_slot: str | None = None
    slots: list[dict] = Field(default_factory=list)  # answers to record, applied before the reply is checked


def strip_think(text: str) -> str:
    text = THINK_RE.sub("", text)
    if "</think>" in text:  # an unterminated opening tag was cut by the server
        text = text.split("</think>", 1)[1]
    return text.strip()


def parse_action(text: str) -> ToolCall | FinalReply:
    """Read one JSON action. Accepts fenced JSON and small shape variations. Raises ValueError."""
    text = strip_think(text)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    obj: Any = None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start >= 0:
            try:
                obj, _ = json.JSONDecoder().raw_decode(text[start:])
            except json.JSONDecodeError:
                obj = None
    if not isinstance(obj, dict):
        raise ValueError("no JSON object found")
    try:
        if "final" in obj and isinstance(obj["final"], dict):
            return FinalReply(**obj["final"])
        if "tool" in obj:
            return ToolCall(tool=str(obj["tool"]), args=obj.get("args") or {})
        if "say" in obj or "slots" in obj:
            return FinalReply(**{k: obj[k] for k in ("say", "claims", "ask_slot", "slots") if k in obj})
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"bad action shape: {exc.__class__.__name__}") from exc
    raise ValueError("JSON has neither 'tool' nor 'final'")


class LLMClient:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 45.0, temperature: float = 0.3,
                 max_tokens: int = 500, json_mode: str = "json_object", extra_body: dict | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.json_mode = json_mode
        self.extra_body = extra_body or {}

    def chat(self, messages: list[dict]) -> str:
        body: dict[str, Any] = {
            "model": self.model, "messages": messages, "temperature": self.temperature,
            "max_tokens": self.max_tokens, "stream": False,
        }
        if self.json_mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        body.update(self.extra_body)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout)) as client:
                resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                if resp.status_code == 400 and "response_format" in body:
                    body.pop("response_format")  # some servers reject it; the prompt still asks for JSON
                    resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"{type(exc).__name__}") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMError("empty response")
        return content
