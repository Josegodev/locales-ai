"""Keep pytest independent of the developer's chat history and HTTP services."""

import pytest
import requests

from app.config import settings


@pytest.fixture(autouse=True)
def isolate_chat_runs(tmp_path, monkeypatch):
    for name in ("CHAT_RUNS_DIR", "CHAT_RUNS_PATH", "CHAT_RUNS", "CHAT_TRACE_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(settings, "chat_runs_path", str(tmp_path / "CHAT_RUNS"))


@pytest.fixture(autouse=True)
def reject_live_requests(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("Unexpected HTTP request. Supply a fixture for the provider.")

    monkeypatch.setattr(requests.Session, "send", unexpected_request)
