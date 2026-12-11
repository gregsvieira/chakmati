"""A stopped browser job keeps the plan step it was on: "continue" goes on from that step, not from the start."""

import pytest

from chakmati.features.browser.agent import BrowserAgent
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.resume import ResumeStore, resume_request
from chakmati.features.browser.session import Snapshot

JOB = "d" * 32
TASK = ('Abre a minha primeira foto do instagram\nGOAL (confirmed by the user): Abrir a foto\n'
        'PLAN (confirmed by the user):\n1. Abrir o Instagram\n2. Abrir o perfil\n3. Abrir a primeira foto')


@pytest.mark.parametrize("text,step", [
    ("continue", None), ("Continua", None), ("pode continuar", None), ("retoma de onde parou", None), ("continue de onde parou", None),
    ("ok, continue", None), ("continue do passo 3", 3), ("continua a partir do passo 2", 2), ("segue", None),
])
def test_only_a_plain_ask_to_go_on_counts(text, step):
    assert resume_request(text) == (True, step)


@pytest.mark.parametrize("text", [
    "continue a música", "continua o texto que eu escrevi ontem", "continue lendo o artigo e me resuma", "abre o instagram", "", "x" * 200,
])
def test_a_request_that_only_starts_with_continue_is_not_one(text):
    assert resume_request(text)[0] is False


def test_the_store_keeps_the_last_step_and_forgets_old_or_cleared(tmp_path):
    now = [1000.0]
    store = ResumeStore(tmp_path / "r.json", clock=lambda: now[0])
    assert store.load() is None
    store.save(TASK, 2, 3, "https://www.instagram.com/p/")
    assert store.load()["step"] == 2 and store.load()["url"] == "https://www.instagram.com/p/"
    now[0] += 25 * 3600
    assert store.load() is None                       # a day later the page is not what it was
    now[0] = 1000.0
    store.clear()
    assert store.load() is None
    (tmp_path / "r.json").write_text("not json")
    assert store.load() is None


class Session:
    def __init__(self):
        self.url, self.visited = "https://www.instagram.com/", []

    async def start(self): pass
    async def close(self): pass
    async def goto(self, url): self.url = url; self.visited.append(url)
    async def back(self): pass
    async def click(self, ident): pass
    async def scroll(self, down): pass
    async def screenshot(self): return b"\xff\xd8x"
    async def snapshot(self): return Snapshot(self.url, "Instagram", "feed", [{"id": 1, "tag": "a", "type": "", "label": "Perfil"}])
    async def type(self, ident, text, submit, secret=False): pass


class LLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def chat(self, messages):
        self.prompts.append(messages[-1]["content"])
        if not self.replies:
            raise RuntimeError("stopped")                 # the job dies here, like a crash or a Parar
        return self.replies.pop(0)


def agent(tmp_path, llm, session, store):
    return BrowserAgent(llm, FrameStore(tmp_path / "frames"), lambda: session, resume=store)


async def run(a, task):
    return [p async for p in a.run(JOB, task)]


async def test_a_stopped_job_remembers_its_step_and_continue_goes_on_from_it(tmp_path):
    store = ResumeStore(tmp_path / "r.json")
    first = Session()
    out = await run(agent(tmp_path, LLM('{"action":"click","id":1,"step":1}', '{"action":"goto","url":"https://www.instagram.com/perfil/","step":2}'), first, store), TASK)
    assert out and "Não consegui continuar" in out[0]
    saved = store.load()
    assert saved["step"] == 2 and saved["total"] == 3 and saved["url"].startswith("https://www.instagram.com/")
    assert "RESUMING" not in saved["task"] and "PLAN (confirmed" in saved["task"]       # the request and its plan, not the app's notes

    second, llm = Session(), LLM('{"action":"done","answer":"abri"}')
    a = agent(tmp_path, llm, second, store)
    assert a.can_resume("continue") and not a.can_resume("abre o google")
    assert await run(a, "continue") == ["abri"]
    assert second.visited[0] == saved["url"]                                              # opens where it stopped, not at the start
    assert "RESUMING" in llm.prompts[0] and "Plan steps 1 to 1 are already done" in llm.prompts[0] and "Go on from step 2" in llm.prompts[0]
    assert "Abrir o perfil" in llm.prompts[0]
    assert store.load() is None                                                           # finished: nothing left to continue


async def test_continue_from_a_named_step(tmp_path):
    store = ResumeStore(tmp_path / "r.json")
    store.save(TASK, 2, 3, "https://www.instagram.com/")
    llm = LLM('{"action":"done","answer":"ok"}')
    await run(agent(tmp_path, llm, Session(), store), "continue do passo 3")
    assert "Go on from step 3" in llm.prompts[0] and "Abrir a primeira foto" in llm.prompts[0]


async def test_the_screen_shows_the_step_it_resumed_at(tmp_path):
    store = ResumeStore(tmp_path / "r.json")
    store.save(TASK, 2, 3, "https://www.instagram.com/")
    frames = FrameStore(tmp_path / "frames")
    a = BrowserAgent(LLM('{"action":"done","answer":"ok"}'), frames, lambda: Session(), resume=store)
    await run(a, "continue")
    rows = frames.list(JOB)
    assert rows[0]["note"] == "Retomando" and rows[0]["plan"].startswith("Passo 2 de 3")


async def test_without_a_stopped_job_continue_is_just_a_request(tmp_path):
    store = ResumeStore(tmp_path / "r.json")
    assert not agent(tmp_path, LLM(), Session(), store).can_resume("continue")


async def test_a_page_that_is_not_public_is_not_reopened_on_resume(tmp_path):
    store = ResumeStore(tmp_path / "r.json")
    store.save(TASK, 2, 3, "http://localhost:8765/admin")
    s = Session()
    await run(agent(tmp_path, LLM('{"action":"done","answer":"ok"}'), s, store), "continue")
    assert "http://localhost:8765/admin" not in s.visited


def test_the_engine_turns_continue_into_a_browser_job_only_when_there_is_one(tmp_path):
    from chakmati.app.engine import Engine
    from chakmati.shared.gate.base import GateResult, Route
    from chakmati.shared.jobs import JobStore

    class Gate:
        def classify(self, text):
            return GateResult(Route.CHAT, 1.0, "fake")

    class Silent:
        async def chat(self, messages):
            return "chat"
    store = ResumeStore(tmp_path / "r.json")
    jobs = JobStore(":memory:")
    engine = Engine(Gate(), Silent(), jobs, browser_agent=agent(tmp_path, LLM(), Session(), store))
    import asyncio
    assert asyncio.run(engine.handle("continue")).kind == "answer"              # nothing stopped: an ordinary message
    store.save(TASK, 2, 3, "https://www.instagram.com/")
    reply = asyncio.run(engine.handle("continue"))
    assert reply.kind == "job" and reply.route == Route.BROWSER and jobs.get(reply.job_id).prompt == "continue"
