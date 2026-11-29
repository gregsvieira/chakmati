"""When the local model (Ollama) cannot be reached in the middle of an answer, the stream says so in plain words instead of breaking."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from chakmati.app.api import create_app
from chakmati.app.engine import Engine
from chakmati.shared.gate.base import GateResult, Route
from chakmati.shared.jobs import JobStore


class FakeGate:
    def classify(self, text):
        return GateResult(Route.CHAT, 1.0, "fake")


class FakeLLM:
    async def chat(self, messages):
        return "pong"


class BrokenStream(Engine):
    """An engine whose answer fails with the given error after the route was announced."""

    def __init__(self, store, error):
        super().__init__(FakeGate(), FakeLLM(), store)
        self._error = error

    async def handle_stream(self, text, attachments=None):
        yield {"type": "route", "route": Route.CHAT.value}
        raise self._error


def _events(error):
    store = JobStore(":memory:")
    with TestClient(create_app(BrokenStream(store, error), store)) as client:
        with client.stream("POST", "/message/stream", json={"text": "oi"}) as response:
            assert response.status_code == 200
            lines = [line for line in response.iter_lines() if line.startswith("data:")]
    return [json.loads(line[len("data:"):]) for line in lines]


def test_ollama_down_is_a_clear_error_event_not_a_crash():
    events = _events(httpx.ConnectError("All connection attempts failed"))
    assert [e["type"] for e in events] == ["route", "error"]
    assert "Ollama" in events[-1]["error"] and "Abra" in events[-1]["error"]


@pytest.mark.parametrize("error", [httpx.ReadError("connection reset"), httpx.RemoteProtocolError("server closed")])
def test_a_connection_that_drops_midway_says_the_model_connection_dropped(error):
    events = _events(error)
    assert events[-1]["type"] == "error"
    assert "caiu" in events[-1]["error"]


def test_a_timeout_says_the_model_took_too_long():
    events = _events(httpx.ReadTimeout("slow"))
    assert events[-1]["type"] == "error"
    assert "demorou" in events[-1]["error"]


def test_other_errors_are_not_hidden():
    store = JobStore(":memory:")
    with TestClient(create_app(BrokenStream(store, ValueError("a real bug")), store), raise_server_exceptions=True) as client:
        with pytest.raises(ValueError):
            with client.stream("POST", "/message/stream", json={"text": "oi"}) as response:
                list(response.iter_lines())
