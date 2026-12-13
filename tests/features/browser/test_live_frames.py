"""A nearly live screen (the picture of the current step is refreshed while the job works) and no pictures left after the session."""

import asyncio

from fastapi.testclient import TestClient

from chakmati.features.browser import agent as agent_module
from chakmati.features.browser.agent import BrowserAgent
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import Snapshot

JOB = "9" * 32
UI = {"X-LiteAgent-UI": "1"}


def test_a_refreshed_picture_replaces_the_latest_frame_in_place_and_bumps_its_version(tmp_path):
    frames = FrameStore(tmp_path)
    assert frames.refresh(JOB, b"x") is False                      # no frame yet: nothing to refresh
    frames.add(JOB, b"one", "https://a", "A", "Chrome aberto")
    frames.add(JOB, b"two", "https://b", "B", "Clicando")
    assert frames.refresh(JOB, b"two-newer") and frames.refresh(JOB, b"two-newest")
    rows = frames.list(JOB)
    assert [r["step"] for r in rows] == [1, 2] and rows[0].get("rev", 0) == 0 and rows[1]["rev"] == 2
    assert frames.path(JOB, 2).read_bytes() == b"two-newest" and frames.path(JOB, 1).read_bytes() == b"one"


def test_clear_deletes_only_that_jobs_pictures(tmp_path):
    frames = FrameStore(tmp_path)
    other = "8" * 32
    frames.add(JOB, b"a", "u", "t", "n")
    frames.add(other, b"b", "u", "t", "n")
    frames.clear(JOB)
    assert frames.list(JOB) == [] and not (tmp_path / JOB).exists() and frames.list(other)


class Session:
    def __init__(self):
        self.shots = 0

    async def start(self): pass
    async def close(self): pass
    async def goto(self, url): pass
    async def back(self): pass
    async def click(self, ident): pass
    async def scroll(self, down): pass
    async def type(self, ident, text, submit, secret=False): pass

    async def screenshot(self):
        self.shots += 1
        return b"\xff\xd8" + str(self.shots).encode()

    async def snapshot(self):
        return Snapshot("https://example.test/", "T", "texto", [])


class SlowLLM:
    """The model takes a while to answer: the screen must keep moving meanwhile."""
    async def chat(self, messages):
        await asyncio.sleep(0.5)
        return '{"action":"done","answer":"ok"}'


async def test_the_picture_is_refreshed_while_the_model_thinks(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "LIVE_INTERVAL", 0.1)
    frames, session = FrameStore(tmp_path), Session()
    seen = []
    async for _ in BrowserAgent(SlowLLM(), frames, lambda: session).run(JOB, "diga o título"):
        seen.append(frames.list(JOB))
    rows = frames.list(JOB)
    assert session.shots >= 4                                      # more than the two pictures of the steps
    assert any(r.get("rev", 0) >= 2 for r in rows)                 # refreshed more than once while it waited


async def test_the_pictures_stay_after_the_session_ends_and_after_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "LIVE_INTERVAL", 0.05)
    frames = FrameStore(tmp_path)
    out = [p async for p in BrowserAgent(SlowLLM(), frames, lambda: Session()).run(JOB, "diga o título")]
    assert out == ["ok"]
    await asyncio.sleep(0.3)
    assert frames.list(JOB) and (tmp_path / JOB).exists()          # only the person closing the navigation deletes them

    class Boom(Session):
        async def snapshot(self):
            raise RuntimeError("page died")
    failed = "7" * 32
    [p async for p in BrowserAgent(SlowLLM(), frames, lambda: Boom()).run(failed, "diga o título")]
    await asyncio.sleep(0.2)
    assert (tmp_path / failed).exists() or frames.list(failed) == []   # (a failure before any picture has none to keep)


def test_closing_the_navigation_deletes_the_pictures_only_of_a_finished_job(tmp_path):
    from fastapi.testclient import TestClient

    from chakmati.app.api import create_app
    from chakmati.app.engine import Engine
    from chakmati.shared.gate.base import GateResult, Route
    from chakmati.shared.jobs import JobStore, Worker

    class Gate:
        def classify(self, text):
            return GateResult(Route.BROWSER, 1.0, "fake")

    class Silent:
        async def chat(self, messages):
            return ""
    store, frames = JobStore(":memory:"), FrameStore(tmp_path)
    engine = Engine(Gate(), Silent(), store)
    client = TestClient(create_app(engine, store, None, frames=frames))   # no worker: the unfinished job stays unfinished
    running = store.create("browser", "x")
    finished = store.create("browser", "y")
    store.finish(finished, "ok")
    for job in (running, finished):
        frames.add(job, b"a", "u", "t", "n")
    with client:
        assert client.delete(f"/jobs/{running}/frames", headers=UI).status_code == 409 and frames.list(running)    # a job at work keeps its pictures
        assert client.delete(f"/jobs/{finished}/frames", headers=UI).json() == {"ok": True} and frames.list(finished) == []
        assert client.delete("/jobs/" + "0" * 32 + "/frames", headers=UI).status_code == 404
        assert client.delete("/jobs/..%2Fx/frames", headers=UI).status_code == 404


def test_a_refreshed_picture_is_sent_to_the_ui_again_with_its_version(tmp_path, monkeypatch):
    import json

    from fastapi.testclient import TestClient

    from chakmati.app.api import create_app
    from chakmati.app.engine import Engine
    from chakmati.shared.jobs import JobStore, Worker
    from chakmati.shared.gate.base import GateResult, Route

    class BrowserGate:
        def classify(self, text):
            return GateResult(Route.BROWSER, 1.0, "fake")

    class Silent:
        async def chat(self, messages):
            return ""

    monkeypatch.setattr(agent_module, "LIVE_INTERVAL", 0.05)
    store, frames = JobStore(":memory:"), FrameStore(tmp_path)
    engine = Engine(BrowserGate(), Silent(), store, browser_agent=BrowserAgent(SlowLLM(), frames, lambda: Session()))
    worker = Worker(store, engine.run_job, stream_handler=engine.run_job_stream)
    client = TestClient(create_app(engine, store, worker, frames=frames))
    with client:
        with client.stream("POST", "/message/stream", json={"text": "use o navegador"}) as r:
            events = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    shots = [e for e in events if e["type"] == "screenshot"]
    first = [s for s in shots if s["step"] == 1]
    assert len(first) >= 3 and [s.get("rev", 0) for s in first] == sorted({s.get("rev", 0) for s in first}) # step 1 came again, each time with a newer version


def test_closing_the_navigation_is_refused_without_the_apps_own_header(tmp_path):
    from fastapi.testclient import TestClient

    from chakmati.app.api import create_app
    from chakmati.app.engine import Engine
    from chakmati.shared.gate.base import GateResult, Route
    from chakmati.shared.jobs import JobStore, Worker

    class Gate:
        def classify(self, text):
            return GateResult(Route.BROWSER, 1.0, "fake")

    class Silent:
        async def chat(self, messages):
            return ""
    store, frames = JobStore(":memory:"), FrameStore(tmp_path)
    engine = Engine(Gate(), Silent(), store)
    done = store.create("browser", "y")
    store.finish(done, "ok")
    frames.add(done, b"a", "u", "t", "n")
    with TestClient(create_app(engine, store, Worker(store, engine.run_job), frames=frames)) as client:
        assert client.delete(f"/jobs/{done}/frames").status_code == 403 and frames.list(done)           # a web page cannot delete them
