import pytest

from chakmati.app.engine import SYSTEM_PROMPTS, Engine
from chakmati.shared.gate.base import GateResult, Route
from chakmati.shared.jobs import QUEUED, JobStore


class FakeGate:
    def __init__(self, route):
        self.route = route

    def classify(self, text):
        return GateResult(self.route, 1.0, "fake")


class FakeLLM:
    def __init__(self):
        self.calls = []

    async def chat(self, messages):
        self.calls.append(messages)
        return "llm says hi"


@pytest.fixture
def store():
    return JobStore(":memory:")


async def test_chat_is_answered_inline(store):
    llm = FakeLLM()
    reply = await Engine(FakeGate(Route.CHAT), llm, store).handle("olá")
    assert reply.kind == "answer"
    assert reply.route is Route.CHAT
    assert reply.text == "llm says hi"
    assert reply.job_id is None
    assert llm.calls == [
        [
            {"role": "system", "content": SYSTEM_PROMPTS[Route.CHAT]},
            {"role": "user", "content": "olá"},
        ]
    ]


@pytest.mark.parametrize("route", [Route.RESEARCH, Route.TASK])
async def test_slow_routes_become_jobs_without_calling_llm(store, route):
    llm = FakeLLM()
    reply = await Engine(FakeGate(route), llm, store).handle("do the thing")
    assert reply.kind == "job"
    assert reply.route is route
    assert reply.text is None
    job = store.get(reply.job_id)
    assert job.status == QUEUED
    assert job.route == route.value
    assert job.prompt == "do the thing"
    assert llm.calls == []


async def test_run_job_uses_route_specific_system_prompt(store):
    llm = FakeLLM()
    engine = Engine(FakeGate(Route.RESEARCH), llm, store)
    reply = await engine.handle("find x")
    job = store.get(reply.job_id)
    assert await engine.run_job(job) == "llm says hi"
    system = llm.calls[0][0]
    assert system["role"] == "system" and system["content"].startswith(SYSTEM_PROMPTS[Route.RESEARCH])
    assert "Hoje é" in system["content"] and "internet" in system["content"]  # a research job knows the date, and admits it cannot search
    assert llm.calls[0][1] == {"role": "user", "content": "find x"}


class StreamingLLM(FakeLLM):
    def __init__(self, deltas=("Ol", "á")):
        super().__init__()
        self.deltas = list(deltas)

    async def stream_chat(self, messages):
        self.calls.append(messages)
        for d in self.deltas:
            yield d


async def collect(aiter):
    return [e async for e in aiter]


async def test_handle_stream_chat_emits_route_deltas_and_done(store):
    llm = StreamingLLM()
    events = await collect(Engine(FakeGate(Route.CHAT), llm, store).handle_stream("olá"))
    assert events == [
        {"type": "route", "route": "chat"},
        {"type": "delta", "text": "Ol"},
        {"type": "delta", "text": "á"},
        {"type": "done", "result": "Olá"},
    ]
    assert llm.calls[0][0]["content"] == SYSTEM_PROMPTS[Route.CHAT]


@pytest.mark.parametrize("route", [Route.RESEARCH, Route.TASK])
async def test_handle_stream_slow_route_emits_job_event_only(store, route):
    events = await collect(Engine(FakeGate(route), StreamingLLM(), store).handle_stream("faça"))
    assert [e["type"] for e in events] == ["route", "job"]
    assert events[1]["route"] == route.value and store.get(events[1]["job_id"]).prompt == "faça"


async def test_run_job_stream_uses_llm_stream_or_researcher_stream(store):
    llm = StreamingLLM(["a", "b"])
    engine = Engine(FakeGate(Route.TASK), llm, store)
    job_id = store.create("task", "p")
    assert await collect(engine.run_job_stream(store.get(job_id))) == ["a", "b"]

    class R:
        async def stream_answer(self, query, today=None, now=None):
            yield f"web:{query}"

    engine2 = Engine(FakeGate(Route.RESEARCH), llm, store, researcher=R())
    rid = store.create("research", "q")
    assert await collect(engine2.run_job_stream(store.get(rid))) == ["web:q"]


async def test_on_job_created_is_called_for_slow_routes_only(store):
    calls = []
    slow = Engine(FakeGate(Route.TASK), StreamingLLM(), store, on_job_created=lambda: calls.append(1))
    await slow.handle("faça")
    await collect(slow.handle_stream("faça de novo"))
    assert calls == [1, 1]
    chat = Engine(FakeGate(Route.CHAT), StreamingLLM(), store, on_job_created=lambda: calls.append(2))
    await chat.handle("oi")
    assert calls == [1, 1]


class FakeAssistant:
    def __init__(self):
        self.asked = []

    async def handle(self, text):
        self.asked.append(text)
        return "agenda: 2 eventos"


async def test_calendar_job_uses_the_assistant_and_never_the_plain_llm(store):
    llm, assistant = StreamingLLM(), FakeAssistant()
    engine = Engine(FakeGate(Route.CALENDAR), llm, store, calendar_assistant=assistant)
    reply = await engine.handle("o que tenho amanhã?")
    assert reply.kind == "job" and reply.route is Route.CALENDAR
    job = store.get(reply.job_id)
    assert await engine.run_job(job) == "agenda: 2 eventos"
    assert await collect(engine.run_job_stream(job)) == ["agenda: 2 eventos"]
    assert assistant.asked == ["o que tenho amanhã?"] * 2 and llm.calls == []


async def test_calendar_job_without_an_assistant_says_the_feature_is_off(store):
    llm = StreamingLLM()
    engine = Engine(FakeGate(Route.CALENDAR), llm, store)
    job = store.get((await engine.handle("marque reunião")).job_id)
    text = await engine.run_job(job)
    assert "desativ" in text.lower() and "CHAKMATI_CALENDAR_BACKEND" in text and llm.calls == []
    assert "".join(await collect(engine.run_job_stream(job))) == text


async def test_whatsapp_job_uses_the_assistant_and_never_the_plain_llm(store):
    llm, assistant = StreamingLLM(), FakeAssistant()
    engine = Engine(FakeGate(Route.WHATSAPP), llm, store, whatsapp_assistant=assistant)
    job = store.get((await engine.handle("tenho mensagens novas?")).job_id)
    assert await engine.run_job(job) == "agenda: 2 eventos"
    assert await collect(engine.run_job_stream(job)) == ["agenda: 2 eventos"]
    assert assistant.asked == ["tenho mensagens novas?"] * 2 and llm.calls == []


async def test_whatsapp_job_without_an_assistant_says_the_feature_is_off(store):
    engine = Engine(FakeGate(Route.WHATSAPP), StreamingLLM(), store)
    job = store.get((await engine.handle("manda oi pro João")).job_id)
    text = await engine.run_job(job)
    assert "desativ" in text.lower() and "CHAKMATI_WHATSAPP_BACKEND" in text
    assert "".join(await collect(engine.run_job_stream(job))) == text


class PendingWhatsApp:
    def __init__(self):
        self.waiting_for = "Maria Souza"

    def awaiting_choice(self, text):
        return text == self.waiting_for

    async def handle(self, text):
        return f"continued with {text}"


async def test_an_answer_to_a_pending_whatsapp_question_goes_back_to_the_whatsapp_assistant(store):
    engine = Engine(FakeGate(Route.CHAT), FakeLLM(), store, whatsapp_assistant=PendingWhatsApp())
    reply = await engine.handle("Maria Souza")  # the gate alone would call this plain chat
    assert reply.kind == "job" and reply.route is Route.WHATSAPP
    assert store.get(reply.job_id).prompt == "Maria Souza"
    other = await engine.handle("olá")
    assert other.kind == "answer" and other.route is Route.CHAT


async def test_the_stream_also_routes_a_pending_answer_to_whatsapp(store):
    engine = Engine(FakeGate(Route.CHAT), FakeLLM(), store, whatsapp_assistant=PendingWhatsApp())
    events = [e async for e in engine.handle_stream("Maria Souza")]
    assert events[0] == {"type": "route", "route": "whatsapp"} and events[1]["type"] == "job"


# --- attached files: the attachments, not the gate, decide the route ------------------------------------------------------------------
class FilesStub:
    def __init__(self):
        self.prompts = []

    async def stream(self, prompt):
        self.prompts.append(prompt)
        yield "do "
        yield "arquivo"

    async def answer(self, prompt):
        self.prompts.append(prompt)
        return "do arquivo"


async def test_a_message_with_attachments_becomes_a_files_job_whatever_the_gate_says(store):
    from chakmati.features.files.assistant import decode

    ids = ["a" * 32]
    engine = Engine(FakeGate(Route.CHAT), FakeLLM(), store, file_assistant=FilesStub())
    reply = await engine.handle("resuma o arquivo", ids)
    assert (reply.kind, reply.route) == ("job", Route.FILES)
    job = store.get(reply.job_id)
    assert job.route == "files" and decode(job.prompt) == ("resuma o arquivo", ids)
    assert await engine.run_job(job) == "do arquivo"
    assert "".join([p async for p in engine.run_job_stream(job)]) == "do arquivo"


async def test_the_stream_of_a_message_with_attachments_is_a_route_and_a_job_event(store):
    events = await collect(Engine(FakeGate(Route.CHAT), FakeLLM(), store, file_assistant=FilesStub()).handle_stream("o que diz?", ["b" * 32]))
    assert [e["type"] for e in events] == ["route", "job"] and events[1]["route"] == "files"


async def test_without_the_files_assistant_attachments_are_ignored_and_the_chat_answers(store):
    reply = await Engine(FakeGate(Route.CHAT), FakeLLM(), store).handle("oi tudo bem?", ["c" * 32])
    assert reply.kind == "answer"


# ----------------------------------------------------------------------------- the chosen way of speaking is heard on every route, not only in chat
class OneRoll:
    """random.Random stand-in: every roll succeeds (opening and closing) and the first phrase is picked."""

    def random(self):
        return 0.0

    def choice(self, seq):
        return seq[0]


def speaking(route, assistant, personality="carioca"):
    return Engine(FakeGate(route), StreamingLLM(), JobStore(":memory:"), whatsapp_assistant=assistant, calendar_assistant=assistant,
                  personality=personality, pronouns="ele", rng=OneRoll(), typing_delay=0)


async def test_the_default_personality_leaves_a_job_answer_alone():
    engine = speaking(Route.CALENDAR, FakeAssistant(), personality="padrao")
    job = engine._store.get((await engine.handle("e aí?")).job_id)
    assert await engine.run_job(job) == "agenda: 2 eventos"


class Listing:
    def __init__(self, text):
        self.text = text

    async def handle(self, _):
        return self.text


@pytest.mark.parametrize("route,plain", [(Route.CALENDAR, "agenda: 2 eventos"), (Route.WHATSAPP, "Nenhuma conversa com mensagens não lidas.")])
async def test_a_short_job_answer_takes_the_personality_in_both_ways_to_run_a_job(route, plain):
    engine = speaking(route, Listing(plain))
    job = engine._store.get((await engine.handle("e aí?")).job_id)
    sync, streamed = await engine.run_job(job), "".join(await collect(engine.run_job_stream(job)))
    core = plain.rstrip(".")      # the closing vocative takes the place of the full stop
    assert sync != plain and core in sync
    assert streamed != plain and core in streamed


@pytest.mark.parametrize("text", [
    "Conversas com mensagens não lidas:\n- Maria: 2 não lida(s)",      # a list stays exact
    "Maria disse: chego às 10",                                       # what somebody wrote is not wrapped in slang
    "Enviar para Maria? [[action:abc]]",                              # a pending approval stays exact
])
async def test_lists_quoted_messages_and_approvals_are_never_dressed_up(text):
    engine = speaking(Route.WHATSAPP, Listing(text))
    job = engine._store.get((await engine.handle("lê")).job_id)
    assert await engine.run_job(job) == text
    assert "".join(await collect(engine.run_job_stream(job))) == text


def test_the_engine_dresses_a_notice_with_the_personality_it_has_now():
    engine = speaking(Route.CHAT, None)
    assert engine.flavor_notice("Você recebeu 2 novas mensagens de Pp") != "Você recebeu 2 novas mensagens de Pp"
    engine.set_personality("padrao")
    assert engine.flavor_notice("Você recebeu 2 novas mensagens de Pp") == "Você recebeu 2 novas mensagens de Pp"
