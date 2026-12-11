"""The person can open the browser of a running job in a window; closing that window (or the whole browser) does not stop the job."""

import sys

import pytest
from fastapi.testclient import TestClient

from chakmati.app.api import create_app
from chakmati.features.browser.agent import BrowserAgent
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import PlaywrightSession, Snapshot

CHROME = sys.platform == "darwin" and __import__("os").path.exists("/Applications/Google Chrome.app")
live = pytest.mark.skipif(not CHROME, reason="needs Google Chrome installed")
PAGE = "<html><head><meta charset='utf-8'><title>Pagina</title></head><body><button id=b>clique</button><p>texto</p></body></html>"
URL = "data:text/html;charset=utf-8," + __import__("urllib.parse", fromlist=["quote"]).quote(PAGE)   # survives a new browser: no route to set up again


async def started(tmp_path, name="p"):
    s = PlaywrightSession(str(tmp_path / name), headless=True)
    await s.start()
    await s._page.goto(URL)    # the session's own goto refuses data: addresses, as it should
    await s.snapshot()         # a step: the session remembers where it is
    return s


@live
async def test_the_browser_comes_back_without_a_window_when_the_person_closes_it(tmp_path):
    s = await started(tmp_path)
    await s._context.close()                                     # the person closes the window of the browser
    assert s._gone
    snap = await s.snapshot()                                    # the next step is not an error
    assert snap.url == URL and not s.visible and not s._gone
    assert len(await s.screenshot()) > 100
    await s.close()


@live
async def test_closing_only_the_tab_gives_a_new_tab_at_the_same_page(tmp_path):
    s = await started(tmp_path, "p2")
    await s._page.close()
    snap = await s.snapshot()
    assert snap.url == URL
    await s.close()


@live
async def test_a_step_in_flight_when_the_window_goes_away_is_retried(tmp_path):
    s = await started(tmp_path, "p3")
    await s._context.close()
    await s.scroll(True)                                         # the guarded step finds the browser gone, brings it back and goes on
    assert (await s.snapshot()).title == "Pagina"
    await s.close()


@live
async def test_opening_the_window_swaps_to_a_visible_browser_at_the_same_page(tmp_path, monkeypatch):
    seen = []
    real = PlaywrightSession.start

    async def start(self):                                       # never show a real window while testing: the flag that was asked for is what counts
        seen.append(self._headless)
        want, self._headless = self._headless, True
        await real(self)
        self._headless = want
    monkeypatch.setattr(PlaywrightSession, "start", start)
    s = await started(tmp_path, "p4")
    await s.open_window()
    assert seen == [True, False] and s.visible
    assert (await s.snapshot()).url == URL  # same profile, same page
    await s.open_window()                                        # already visible: only brought to the front, nothing is restarted
    assert seen == [True, False]
    await s._context.close()                                     # the person closes that window
    snap = await s.snapshot()
    assert snap.url == URL and not s.visible and seen[-1] is True   # back without a window
    await s.close()


# --- the job side: which browser is shown, and who may ask --------------------------------------------------------------------------------------------
class FakeSession:
    def __init__(self):
        self.opened = 0
        self.url = "https://example.test/"

    async def start(self): pass
    async def close(self): pass
    async def goto(self, url): self.url = url
    async def back(self): pass
    async def click(self, ident): pass
    async def scroll(self, down): pass
    async def screenshot(self): return b"\xff\xd8x"
    async def snapshot(self): return Snapshot(self.url, "t", "x", [])
    async def type(self, ident, text, submit, secret=False): pass
    async def open_window(self): self.opened += 1


class Gate:
    """Holds the model's answer until the test has asked to see the browser."""
    def __init__(self):
        import asyncio
        self.release = asyncio.Event()

    async def chat(self, messages):
        await self.release.wait()
        return '{"action":"done","answer":"ok"}'


async def test_a_running_job_shows_its_browser_and_a_finished_one_does_not(tmp_path):
    import asyncio
    session, gate = FakeSession(), Gate()
    agent = BrowserAgent(gate, FrameStore(tmp_path), lambda: session)
    job = "d" * 32
    run = asyncio.create_task(_drain(agent.run(job, "diga o título")))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if job in agent._live:
            break
    assert await agent.show(job) is True and session.opened == 1
    assert await agent.show("e" * 32) is False                   # no browser for another job
    gate.release.set()
    await run
    assert await agent.show(job) is False                        # the job ended: nothing to show


async def test_a_browser_that_cannot_open_a_window_is_not_an_error(tmp_path):
    import asyncio
    session, gate = FakeSession(), Gate()

    async def boom(): raise RuntimeError("no chrome")
    session.open_window = boom
    agent = BrowserAgent(gate, FrameStore(tmp_path), lambda: session)
    job = "d" * 32
    run = asyncio.create_task(_drain(agent.run(job, "diga o título")))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if job in agent._live:
            break
    assert await agent.show(job) is False
    gate.release.set()
    await run


async def _drain(gen):
    return [p async for p in gen]


def test_only_the_apps_own_window_may_open_the_browser_and_only_for_a_real_job(tmp_path):
    from chakmati.app.engine import Engine
    from chakmati.shared.gate.base import GateResult, Route
    from chakmati.shared.jobs import JobStore, Worker

    class OneGate:
        def classify(self, text):
            return GateResult(Route.BROWSER, 1.0, "fake")

    opened = []

    async def show_browser(job_id):
        opened.append(job_id)
        return job_id.startswith("a")
    store = JobStore(":memory:")
    engine = Engine(OneGate(), Gate(), store)
    engine.show_browser = show_browser
    client = TestClient(create_app(engine, store, Worker(store, engine.run_job)))
    ui = {"X-LiteAgent-UI": "1"}
    assert client.post(f"/jobs/{'a' * 32}/browser/open").status_code == 403                       # no header: not the app's window
    assert client.post(f"/jobs/{'a' * 32}/browser/open", headers=ui).json() == {"ok": True}
    assert client.post(f"/jobs/{'b' * 32}/browser/open", headers=ui).status_code == 404           # no browser to show for it
    assert client.post("/jobs/not-a-job/browser/open", headers=ui).status_code == 404
    assert opened == ["a" * 32, "b" * 32]                                                  # a malformed id never reaches the engine


# --- the button stays after the job: a plain Chrome window on the profile, at the last page ----------------------------------------------------------------
async def test_after_the_job_the_button_opens_the_profile_at_the_last_page(tmp_path):
    frames = FrameStore(tmp_path)
    job = "f" * 32
    frames.add(job, b"\xff\xd8x", "https://www.instagram.com/gregovieira/", "t", "Concluído")
    opened = []

    async def reopen(url):
        opened.append(url)
        return True
    agent = BrowserAgent(Gate(), frames, lambda: FakeSession(), reopen=reopen)
    assert await agent.show(job) is True and opened == ["https://www.instagram.com/gregovieira/"]
    assert await agent.show("9" * 32) is False and len(opened) == 1          # a job with no pictures has no page to go back to
    assert await BrowserAgent(Gate(), frames, lambda: FakeSession()).show(job) is False   # nothing wired to open it


async def test_the_profile_window_is_chrome_on_the_agents_own_profile_and_only_http(tmp_path, monkeypatch):
    from chakmati.features.browser import session as mod
    calls = []

    class Proc:
        async def wait(self): return 0

    async def fake_exec(*argv, **kw):
        calls.append(argv)
        return Proc()
    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(mod.sys, "platform", "darwin")
    assert await mod.open_profile_window(str(tmp_path / "prof"), "https://www.instagram.com/x/") is True
    assert calls[-1] == ("open", "-na", "Google Chrome", "--args", "--use-mock-keychain", "--password-store=basic",
                         f"--user-data-dir={tmp_path / 'prof'}", "https://www.instagram.com/x/")   # the agent's cookie key: without it the session is lost
    await mod.open_profile_window(str(tmp_path / "prof"), "javascript:alert(1)")
    assert calls[-1][-1] == "https://www.google.com/"                        # never anything but a web address
    monkeypatch.setattr(mod.sys, "platform", "linux")
    assert await mod.open_profile_window(str(tmp_path / "prof"), "https://a.test/") is False
