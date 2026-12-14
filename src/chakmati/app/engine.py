import asyncio
import random
import re
import time
from datetime import datetime
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from chakmati.features.automations.confirm import verdict
from chakmati.features.chat import patriot
from chakmati.features.chat.canned import canned_answer
from chakmati.shared import personality as personalities
from chakmati.shared import pronouns as pronoun_sets
from chakmati.shared.persona import AWAKE_SECONDS, PERSONA, standard_prompts, wake_reply
from chakmati.shared.timeguard import calendar_facts, needs_today, needs_web, today_line
from chakmati.shared.gate.base import Gate, Route
from chakmati.shared.jobs import Job, JobStore
from chakmati.shared.llm import ChatClient
from chakmati.features.files.assistant import encode as file_prompt
from chakmati.features.research import search_tool
from chakmati.features.research.tool import ResearchTool

_ROUTE_PROMPTS: dict[Route, str] = {
    Route.CHAT: "You are a concise, friendly assistant. Answer in the user's language. Never invent rules, permissions or security policies (you do not have a policy against visiting sites or using accounts): if a request needs a tool you do not have in this chat, say what you would need.",
    Route.RESEARCH: (
        "You are a research assistant. Answer in the user's language. "
        "You have no web access yet: say what you know and what you could not verify."
    ),
    Route.CALENDAR: (
        "You are a calendar assistant, but the calendar is not connected. Say so briefly "
        "in the user's language."
    ),
    Route.WHATSAPP: (
        "You are a WhatsApp assistant, but WhatsApp is not connected. Say so briefly in the user's language."
    ),
    Route.COMPUTER: "You can act on the computer, but that is not available. Say so briefly in the user's language.",
    Route.BROWSER: "You can use a web browser, but it is not available. Say so briefly in the user's language.",
    Route.HOME: "You control a smart home, but it is not connected. Say so briefly in the user's language.",
    Route.AUTOMATION: "You help create automations, but they are not available. Say so briefly in the user's language.",
    Route.TASK: (
        "You are a careful assistant for multi-step tasks. Answer in the user's "
        "language. You cannot run code or touch files yet: describe the steps."
    ),
}

# Every chat call starts with who the assistant is, so it never leaves the character (or the language).
SYSTEM_PROMPTS: dict[Route, str] = {route: f"{PERSONA} {text}" for route, text in _ROUTE_PROMPTS.items()}


CONFIRM_SECONDS = 30.0
COMPUTER_OFF = "As ações no computador estão desativadas neste motor."
HOME_OFF = "A casa inteligente está desativada. Configure o Home Assistant (CHAKMATI_HOME_BACKEND=homeassistant, URL e token)."
BROWSER_OFF = ("O navegador automático do Chakmati não está ligado, então não consigo navegar sozinho. Para abrir uma página no SEU navegador, diga o endereço ou o nome do site, "
               "por exemplo: \"abre https://www.stremio.com/downloads\". (Para ligar o navegador automático: em Ajustes, \"Navegador automático\" (precisa do Google Chrome instalado); rodando pelo código: CHAKMATI_BROWSER_BACKEND=chrome e uv sync --extra browser.)")
FILES_OFF = "Os arquivos anexados não estão disponíveis neste motor."
AUTOMATION_OFF = "As automações estão desativadas neste motor."

CALENDAR_OFF = (
    "A integração com a agenda está desativada. No robô, ligue em Ajustes > Integrações; "
    "ou use CHAKMATI_CALENDAR_BACKEND=auto (ou macos / ics) e reinicie."
)


WHATSAPP_OFF = (
    "A integração com o WhatsApp está desativada. No robô, ligue em Ajustes > Integrações; "
    "ou use CHAKMATI_WHATSAPP_BACKEND=openwa (com o OpenWA em execução) e reinicie."
)


@dataclass(frozen=True)
class Reply:
    kind: str  # "answer" | "job"
    route: Route
    text: str | None = None
    job_id: str | None = None


OFFLINE_NOTE = (
    "Você não tem acesso à internet agora e não conhece fatos recentes: se a resposta depender deles, diga que não sabe, "
    "sem inventar."
)


def _messages(route: Route, text: str, today: str | None = None, offline: bool = False) -> list[dict[str, str]]:
    """`today` is the line with today's date, added when the question depends on it; `offline` says the model cannot search."""
    system = SYSTEM_PROMPTS[route]
    if today:
        system += f" {today} Use estas informações de data, já calculadas, sem recalcular nem inventar datas."
    if offline:
        system += f" {OFFLINE_NOTE}"
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


class Engine:
    def __init__(
        self,
        gate: Gate,
        llm: ChatClient,
        store: JobStore,
        researcher: ResearchTool | None = None,
        on_job_created: Callable[[], object] | None = None,
        calendar_assistant=None,
        whatsapp_assistant=None,
        automation_assistant=None,
        automation_service=None,
        home_assistant=None,
        home_service=None,
        computer_assistant=None,
        computer_service=None,
        browser_agent=None,
        file_assistant=None,
        personality: str = personalities.DEFAULT,
        pronouns: str = pronoun_sets.DEFAULT,
        rng: random.Random | None = None,
        typing_delay: float = 0.012,
        now: Callable[[], float] = time.time,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ):
        self._personality = personalities.normalize(personality)  # the regional way of speaking added to short chat answers (shared/personality.py)
        self._pronouns = pronoun_sets.normalize(pronouns)  # how the person is addressed: picks the words code adds, and one line for the model
        self._rng = rng or random.Random()
        self._typing_delay = typing_delay  # seconds between the pieces of a fixed answer: it is typed out, not dropped whole
        self._now = now
        self._clock = clock
        self._awake_until = 0.0
        self._gate = gate
        self._llm = llm
        self._store = store
        self._researcher = researcher
        self._on_job_created = on_job_created
        self._calendar = calendar_assistant
        self._whatsapp = whatsapp_assistant
        self._automation = automation_assistant
        self._automation_service = automation_service
        self._home = home_assistant
        self._home_service = home_service
        self._computer = computer_assistant
        self._computer_service = computer_service
        self._browser = browser_agent
        self._files = file_assistant

    @property
    def personality(self) -> str:
        return self._personality

    def set_personality(self, personality_id: str) -> bool:
        """Changes the way of speaking at once (no restart); False, and nothing changes, for an unknown one."""
        if not personalities.valid(personality_id):
            return False
        self._personality = personality_id
        return True

    @property
    def pronouns(self) -> str:
        return self._pronouns

    def set_pronouns(self, pronouns_id: str) -> bool:
        """Changes how the person is addressed at once; False, and nothing changes, for an unknown one."""
        if not pronoun_sets.valid(pronouns_id):
            return False
        self._pronouns = pronouns_id
        return True

    def _flavored(self, answer: str) -> str:
        return personalities.flavor(answer, self._personality, self._rng, self._pronouns)

    def flavor_notice(self, text: str) -> str:
        """A proactive notice ("Você recebeu 2 novas mensagens de Pp") in the chosen way of speaking, as it is now."""
        return self._flavored(text)

    def _job_answer(self, route: str, text: str) -> str:
        """What a job says, in the chosen way of speaking. Lists, approvals and code stay exact (`eligible`); so does anything that quotes
        what somebody wrote in WhatsApp, which no slang may be wrapped around."""
        if route == Route.WHATSAPP.value and any(mark in text for mark in (":", '"', "“", "«")):
            return text
        if route in (Route.CALENDAR.value, Route.WHATSAPP.value, Route.HOME.value, Route.AUTOMATION.value):
            return self._flavored(text)
        return text

    def _msgs(self, route: Route, text: str, today: str | None = None, offline: bool = False) -> list[dict[str, str]]:
        """The model's messages, plus (only when the person said their pronouns) the one line that tells it how to address them."""
        messages = _messages(route, text, today, offline)
        if line := pronoun_sets.prompt_line(self._pronouns):
            messages[0]["content"] += f" {line}"
        return messages

    def _can_search(self, route: Route) -> bool:
        """The plain chat may call `search_web` when search is on and the model's client can take tools (a paid AI behind the fallback keeps the old path)."""
        return route is Route.CHAT and self._researcher is not None and hasattr(self._llm, "stream_with_tools")

    async def _reply_deltas(self, route: Route, text: str, today: str | None, offline: bool) -> AsyncIterator[str]:
        """The model's reply as it is written. In the plain chat the model may ask for one web search first (the keyword guard in `_plan` catches the
        common cases; this is for whatever its list missed): the search is run here, its text fenced, and the answer is written from it."""
        messages = self._msgs(route, text, today, offline)
        if not self._can_search(route):
            async for delta in self._llm.stream_chat(messages):  # type: ignore[attr-defined]
                yield delta
            return
        call = None
        async for kind, value in self._llm.stream_with_tools(messages, [search_tool.SEARCH_TOOL]):  # type: ignore[attr-defined]
            if kind == "text":
                yield value  # type: ignore[misc]
            elif call is None and isinstance(value, dict) and value.get("name") == search_tool.TOOL_NAME:
                call = value  # one search per question: later calls are ignored
        if call is None:
            return
        result, urls = await search_tool.run(self._researcher, call.get("arguments"))  # type: ignore[arg-type]
        asked = [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": search_tool.TOOL_NAME, "arguments": call.get("arguments") or {}}}]}]
        again = [
            {"role": "system", "content": search_tool.system_after_search(messages[0]["content"], today_line(self._clock()))},
            messages[1], *asked, {"role": "tool", "tool_name": search_tool.TOOL_NAME, "content": result},
        ]
        async for delta in self._llm.stream_chat(again):  # type: ignore[attr-defined]  # no tools offered now: it cannot loop
            yield delta
        if urls:
            yield "\n\nFontes:\n" + "\n".join(f"- {u}" for u in urls)

    async def _flavored_stream(self, deltas: AsyncIterator[str]) -> AsyncIterator[str]:
        """The model's pieces as they come, except that a short answer is held until it is complete, so the opening and closing can go around it
        and are then typed out. The moment it turns out to be long (or a list) the held text is released and the rest streams untouched."""
        if self._personality == personalities.DEFAULT:
            async for delta in deltas:
                yield delta
            return
        held: list[str] = []
        released = False
        async for delta in deltas:
            if released:
                yield delta
                continue
            held.append(delta)
            if not personalities.eligible("".join(held)):
                released = True
                yield "".join(held)
        if released:
            return
        text = "".join(held)
        styled = self._flavored(text)
        if styled == text:
            yield text
            return
        for piece in re.findall(r"\S+\s*|\s+", styled):
            yield piece
            if self._typing_delay:
                await asyncio.sleep(self._typing_delay)

    def _notify_job(self) -> None:
        if self._on_job_created is not None:
            self._on_job_created()

    @property
    def awake(self) -> bool:
        """True after a wake phrase, while the assistant waits for the command."""
        return self._now() < self._awake_until

    @property
    def awake_for(self) -> float:
        """Seconds left of the wait for a command (0 when asleep)."""
        return max(0.0, self._awake_until - self._now())

    def _wake(self, text: str) -> str | None:
        greeting = wake_reply(text, prompts=personalities.listening_prompts(self._personality, self._pronouns) or standard_prompts(self._pronouns))
        self._awake_until = self._now() + AWAKE_SECONDS if greeting else 0.0  # any other message is the command: waiting ends
        return greeting

    def _awaiting_whatsapp_choice(self, text: str) -> bool:
        """The text answers "which Maria?", a question the WhatsApp assistant just asked: it must go back to it."""
        return self._whatsapp is not None and hasattr(self._whatsapp, "awaiting_choice") and self._whatsapp.awaiting_choice(text)

    def expect_answer(self, seconds: float = CONFIRM_SECONDS) -> None:
        """A yes/no/redo is expected: the microphone listens without a wake phrase for a while."""
        self._awake_until = self._now() + seconds

    def _awaiting_automation_choice(self, text: str) -> bool:
        return self._automation is not None and hasattr(self._automation, "awaiting_choice") and self._automation.awaiting_choice(text)

    def _resumable(self, text: str) -> bool:
        """The message is the person asking to go on with a browser job that was stopped (and there is one)."""
        return self._browser is not None and getattr(self._browser, "can_resume", lambda _t: False)(text)

    async def _confirmation(self, text: str) -> str | None:
        """A short yes/no while something waits for confirmation (a new automation, opening the house): does or drops it."""
        for service in (self._automation_service, self._home_service, self._computer_service):
            pending = service.pending_confirmation() if service is not None else None
            answer = verdict(text) if pending is not None else None
            if answer is None:
                continue
            if answer == "yes":
                done = await service.aapprove(pending.id)
                return done.result or done.error or "Feito."
            service.reject(pending.id)
            return getattr(service, "cancel_text", "Certo, não criei a automação.")
        return None

    async def _plan_text(self, job: Job) -> str:
        """The steps of this job, shown first ("Plano: 1. ... 2. ..."), or "" when the job is too simple to need one. Never stops the job."""
        try:
            if job.route == Route.COMPUTER.value and self._computer is not None and hasattr(self._computer, "plan"):
                steps = await self._computer.plan(job.prompt)
            elif job.route == Route.BROWSER.value and self._browser is not None:
                steps = self._browser.plan(job.prompt)
            else:
                steps = None
        except Exception:
            steps = None
        if not steps:
            return ""
        return "Plano:\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1)) + "\n\n"

    async def _computer_job(self, job: Job) -> str:
        if self._computer is None:
            return COMPUTER_OFF
        result = await self._computer.handle(job.prompt)
        if "Confirma?" in result:
            self._awake_until = self._now() + CONFIRM_SECONDS
        return result

    async def _home_job(self, job: Job) -> str:
        if self._home is None:
            return HOME_OFF
        result = await self._home.handle(job.prompt)
        if "Confirma?" in result:
            self._awake_until = self._now() + CONFIRM_SECONDS
        return result

    async def _automation_job(self, job: Job) -> str:
        if self._automation is None:
            return AUTOMATION_OFF
        result = await self._automation.handle(job.prompt)
        if "Confirma?" in result or "Qual destes" in result or "?" in result[-3:]:
            self._awake_until = self._now() + CONFIRM_SECONDS  # an answer is expected: listen without a wake phrase
        return result

    async def _plan(self, text: str) -> tuple[Route, str | None, bool]:
        """The route, plus today's date when the question needs it, plus whether the model must admit it cannot search."""
        if self._awaiting_whatsapp_choice(text):
            return Route.WHATSAPP, None, False
        if self._awaiting_automation_choice(text):
            return Route.AUTOMATION, None, False
        route = (await asyncio.to_thread(self._gate.classify, text)).route
        now = self._clock()
        today, offline = None, False
        if route in (Route.CHAT, Route.RESEARCH):
            if needs_web(text, now):  # events and recent facts: look them up, never let the model guess
                if self._researcher is not None:
                    route = Route.RESEARCH
                else:
                    today, offline = today_line(now), True
            elif route is Route.CHAT and needs_today(text):  # the model can solve it once it knows the date, and the sums are done here
                today = " ".join([today_line(now), *calendar_facts(text, now)])
        return route, today, offline

    async def _patriotic(self, text: str, answer: patriot.Patriotic) -> AsyncIterator[str]:
        """The pieces of a patriotic answer as they are typed: the fixed parts word by word, the model's part as the model writes it."""
        for part in answer.parts:
            if part == patriot.MODEL:
                if hasattr(self._llm, "stream_chat"):
                    async for delta in self._llm.stream_chat(self._msgs(Route.CHAT, text)):  # type: ignore[attr-defined]
                        yield delta
                else:
                    yield await self._llm.chat(self._msgs(Route.CHAT, text))
                continue
            for piece in re.findall(r"\S+\s*|\s+", part):
                yield piece
                if self._typing_delay:
                    await asyncio.sleep(self._typing_delay)

    async def show_browser(self, job_id: str) -> bool:
        """Opens the browser of a running job in a window for the person. False when there is none to show."""
        return self._browser is not None and hasattr(self._browser, "show") and await self._browser.show(job_id)

    async def handle(self, text: str, attachments: list[str] | None = None) -> Reply:
        fixed = self._wake(text) or await self._confirmation(text) or canned_answer(text)
        if fixed is not None:
            return Reply("answer", Route.CHAT, text=fixed)
        if attachments and self._files is not None:
            job_id = self._store.create(Route.FILES.value, file_prompt(text, attachments))
            self._notify_job()
            return Reply("job", Route.FILES, job_id=job_id)
        if (patriotic := patriot.match(text, self._pronouns)) is not None:
            return Reply("answer", Route.CHAT, text="".join([piece async for piece in self._patriotic(text, patriotic)]).strip())
        if self._resumable(text):   # "continue": the browser job that was stopped goes on from its step
            job_id = self._store.create(Route.BROWSER.value, text)
            self._notify_job()
            return Reply("job", Route.BROWSER, job_id=job_id)
        route, today, offline = await self._plan(text)
        if not route.is_slow:
            if self._can_search(route):
                answer = "".join([piece async for piece in self._reply_deltas(route, text, today, offline)])
            else:
                answer = await self._llm.chat(self._msgs(route, text, today, offline))
            return Reply("answer", route, text=self._flavored(answer))
        job_id = self._store.create(route.value, text)
        self._notify_job()
        return Reply("job", route, job_id=job_id)

    async def _calendar_job(self, job: Job) -> str:
        if self._calendar is None:
            return CALENDAR_OFF
        return await self._calendar.handle(job.prompt)

    async def _files_job(self, job: Job) -> str:
        if self._files is None:
            return FILES_OFF
        return await self._files.answer(job.prompt)

    async def _whatsapp_job(self, job: Job) -> str:
        if self._whatsapp is None:
            return WHATSAPP_OFF
        return await self._whatsapp.handle(job.prompt)

    async def run_job(self, job: Job) -> str:
        if job.route == Route.CALENDAR.value:
            return self._job_answer(job.route, await self._calendar_job(job))
        if job.route == Route.WHATSAPP.value:
            return self._job_answer(job.route, await self._whatsapp_job(job))
        if job.route == Route.AUTOMATION.value:
            return self._job_answer(job.route, await self._automation_job(job))
        if job.route == Route.HOME.value:
            return self._job_answer(job.route, await self._home_job(job))
        if job.route == Route.FILES.value:
            return await self._files_job(job)
        if job.route in (Route.COMPUTER.value, Route.BROWSER.value):
            return "".join([piece async for piece in self.run_job_stream(job)])
        now = self._clock()
        today = today_line(now)  # research answers are about "now": they always know what day it is
        if self._researcher is not None and job.route == Route.RESEARCH.value:
            return (await self._researcher.answer(job.prompt, today=today, now=now)).render()
        offline = job.route == Route.RESEARCH.value  # a research job with search switched off
        return await self._llm.chat(self._msgs(Route(job.route), job.prompt, today if offline else None, offline))

    async def handle_stream(self, text: str, attachments: list[str] | None = None) -> AsyncIterator[dict]:
        """Like `handle`, as a sequence of events: route, then either the reply as delta events
        followed by done (chat), or a single job event for slow work (follow it via the job stream)."""
        fixed = self._wake(text) or await self._confirmation(text) or canned_answer(text)
        if fixed is not None:
            yield {"type": "route", "route": Route.CHAT.value}
            yield {"type": "delta", "text": fixed}
            yield {"type": "done", "result": fixed}
            return
        if (patriotic := patriot.match(text, self._pronouns)) is not None:
            yield {"type": "route", "route": Route.CHAT.value}
            parts: list[str] = []
            async for piece in self._patriotic(text, patriotic):
                parts.append(piece)
                yield {"type": "delta", "text": piece}
            yield {"type": "done", "result": "".join(parts).strip()}
            return
        if attachments and self._files is not None:
            yield {"type": "route", "route": Route.FILES.value}
            job_id = self._store.create(Route.FILES.value, file_prompt(text, attachments))
            self._notify_job()
            yield {"type": "job", "job_id": job_id, "route": Route.FILES.value}
            return
        if self._resumable(text):
            yield {"type": "route", "route": Route.BROWSER.value}
            job_id = self._store.create(Route.BROWSER.value, text)
            self._notify_job()
            yield {"type": "job", "job_id": job_id, "route": Route.BROWSER.value}
            return
        route, today, offline = await self._plan(text)
        yield {"type": "route", "route": route.value}
        if route.is_slow:
            job_id = self._store.create(route.value, text)
            self._notify_job()
            yield {"type": "job", "job_id": job_id, "route": route.value}
            return
        parts: list[str] = []
        async for delta in self._flavored_stream(self._reply_deltas(route, text, today, offline)):
            parts.append(delta)
            yield {"type": "delta", "text": delta}
        yield {"type": "done", "result": "".join(parts)}

    async def run_job_stream(self, job: Job) -> AsyncIterator[str]:
        """Streaming counterpart of `run_job`: yields the answer as it is produced."""
        if job.route == Route.CALENDAR.value:
            yield self._job_answer(job.route, await self._calendar_job(job))
            return
        if job.route == Route.WHATSAPP.value:
            yield self._job_answer(job.route, await self._whatsapp_job(job))
            return
        if job.route == Route.AUTOMATION.value:
            yield self._job_answer(job.route, await self._automation_job(job))
            return
        if job.route == Route.HOME.value:
            yield self._job_answer(job.route, await self._home_job(job))
            return
        if job.route == Route.FILES.value:
            if self._files is None:
                yield FILES_OFF
                return
            async for piece in self._files.stream(job.prompt):
                yield piece
            return
        if job.route == Route.COMPUTER.value:
            if plan := await self._plan_text(job):
                yield plan  # first thing the person sees: what is about to be done, and with which tool or model
            yield await self._computer_job(job)
            return
        if job.route == Route.BROWSER.value:
            if self._browser is None:
                yield BROWSER_OFF
                return
            if not getattr(self._browser, "reviews_plan", False):  # when the person reviews the plan first, the generic list is not shown on top of it
                if plan := await self._plan_text(job):
                    yield plan
            async for piece in self._browser.run(job.id, job.prompt):
                yield piece
            return
        now = self._clock()
        today = today_line(now)
        if self._researcher is not None and job.route == Route.RESEARCH.value:
            async for delta in self._researcher.stream_answer(job.prompt, today=today, now=now):
                yield delta
            return
        offline = job.route == Route.RESEARCH.value
        async for delta in self._llm.stream_chat(self._msgs(Route(job.route), job.prompt, today if offline else None, offline)):  # type: ignore[attr-defined]
            yield delta
