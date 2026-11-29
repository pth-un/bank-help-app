import json
import re

import pytest
from fastapi.testclient import TestClient

from bank_saathi.api import create_app
from bank_saathi.config import ROOT, Settings
from bank_saathi.kb import KB
from bank_saathi.llm import LLMError


class FakeLLM:
    """Scripted model: returns the next canned reply, or raises it if it is an exception."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages):
        self.calls.append([dict(m) for m in messages])  # snapshot: the loop keeps appending to its list
        if not self.replies:
            raise LLMError("script exhausted")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)


@pytest.fixture(scope="session")
def kb(tmp_path_factory):
    return KB(ROOT / "knowledge", tmp_path_factory.mktemp("kb") / "kb.sqlite")


@pytest.fixture
def settings(tmp_path):
    s = Settings()
    s.data_dir = tmp_path
    return s


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def agent_client(settings, replies):
    llm = FakeLLM(replies)
    return TestClient(create_app(settings, llm=llm)), llm


def start(client, lang="en"):
    return client.post("/api/session", json={"lang": lang}).json()["session"]


def turn(client, sid, lang="en", **kw):
    r = client.post("/api/turn", json={"session": sid, "lang": lang, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def tap(client, sid, slot, value, lang="en"):
    return turn(client, sid, lang, tap={"slot": slot, "value": value})


def taps(client, sid, pairs, lang="en"):
    env = None
    for slot, value in pairs:
        env = tap(client, sid, slot, value, lang)
    return env


NOMINEE = [("entry", "nominee"), ("bank", "SBI"), ("nominee_registered", "yes"), ("dispute", "no")]
HEIR_SMALL = [("entry", "heir"), ("bank", "SBI"), ("nominee_registered", "no"), ("joint_account", "no"), ("dispute", "no"),
              ("will_exists", "no"), ("amount_under_limit", "yes")]
JOINT = [("entry", "joint"), ("bank", "SBI"), ("survivorship", "yes"), ("dispute", "no")]


def reach_result(client, sid, lang="en", bank="SBI", pairs=None):
    pairs = [(s, bank if s == "bank" else v) for s, v in (pairs or NOMINEE)]
    return taps(client, sid, pairs, lang)


PARA = re.compile(r"\bparas?\.?\s*\d|\bparagraph\s*\d|\b\d+\([a-z]\)", re.I)
