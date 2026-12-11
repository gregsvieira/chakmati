"""The agent suggests that the person signs in themselves, in a window of the browser; it never sees what they type there."""

from chakmati.features.browser.agent import HAND_HINT, BrowserAgent
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import Snapshot

JOB = "9" * 32
LOGIN = [{"id": 1, "tag": "input", "type": "text", "label": "Número de celular, nome de usuário ou email"},
         {"id": 2, "tag": "input", "type": "password", "label": "Senha"},
         {"id": 3, "tag": "button", "type": "", "label": "Entrar"}]
HOME = [{"id": 1, "tag": "a", "type": "", "label": "Perfil"}]


class Page:
    """A browser that cannot open a window of its own."""
    def __init__(self):
        self.logged, self.visible, self.reopened, self.typed, self.url = False, False, 0, [], "https://www.instagram.com/"

    async def start(self): pass
    async def close(self): pass
    async def goto(self, url): self.url = url
    async def back(self): pass
    async def click(self, ident): pass
    async def scroll(self, down): pass
    async def screenshot(self): return b"\xff\xd8x"

    async def snapshot(self):
        if self.logged:
            return Snapshot(self.url, "Instagram", "feed", HOME)
        return Snapshot(self.url, "Entrar", "Entre na sua conta", LOGIN)

    async def type(self, ident, text, submit, secret=False):
        self.typed.append((ident, text, secret))


class Session(Page):
    async def reopen_visible(self):
        self.reopened += 1
        self.visible = True


class LLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def chat(self, messages):
        self.prompts.append(messages[-1]["content"])
        return self.replies.pop(0)


def build(tmp_path, session, llm, answers, on_entry=None):
    asked = []

    async def ask(job_id, key, question, secret, confirm=False):
        asked.append((key, question, secret, confirm))
        if key == "entrada" and on_entry:
            on_entry()
        return answers.pop(0) if answers else None
    return BrowserAgent(llm, FrameStore(tmp_path), lambda: session, ask=ask, check_wait=0.0), asked


async def run(agent):
    return [p async for p in agent.run(JOB, "entra no meu instagram")]


async def test_the_first_question_offers_the_window_and_signing_in_there_skips_user_and_password(tmp_path):
    s = Session()
    llm = LLM('{"action":"login"}', '{"action":"done","answer":"entrei"}')
    agent, asked = build(tmp_path, s, llm, ["abrir", "ok"], on_entry=lambda: setattr(s, "logged", True))
    assert await run(agent) == ["entrei"]
    assert asked[0][0] == "usuario" and asked[0][1].endswith(HAND_HINT)          # the offer is in the first question
    assert asked[1] == ("entrada", asked[1][1], False, True) and "Já resolvi" in asked[1][1]
    assert s.reopened == 1 and s.typed == []                                     # nothing typed by the agent: no user, no password
    assert "signed in themselves" in llm.prompts[1]                              # the model knows it can go on
    assert [k for k, *_ in asked] == ["usuario", "entrada"]                      # the password was never asked in the chat


async def test_a_refused_login_offers_the_window_too_and_the_person_takes_it(tmp_path):
    s = Session()
    llm = LLM('{"action":"login"}', '{"action":"done","answer":"?"}', '{"action":"done","answer":"entrei"}')
    agent, asked = build(tmp_path, s, llm, ["maria.s", "errada", "abrir", "ok"], on_entry=lambda: setattr(s, "logged", True))
    assert await run(agent) == ["entrei"]
    retry = next(a for a in asked if a[0] == "outro_login")
    assert retry[1].endswith(HAND_HINT) and s.reopened == 1
    assert [t[1] for t in s.typed] == ["maria.s", "errada"]                      # the first attempt used the chat; the second was the person's own, in the window


async def test_without_a_window_to_open_nothing_is_offered(tmp_path):
    s = Page()
    llm = LLM('{"action":"login"}', '{"action":"done","answer":"x"}')
    agent, asked = build(tmp_path, s, llm, ["maria.s", "s3gredo"])
    await run(agent)
    assert asked[0][1] == "Qual é o seu usuário (ou e-mail)?"                    # as before: no hint, and "abrir" is just a user name there


async def test_not_logged_in_after_the_window_asks_again_then_stops(tmp_path):
    s = Session()
    llm = LLM('{"action":"login"}')
    agent, asked = build(tmp_path, s, llm, ["abrir", "ok", "ok", "ok"])           # the person says it is done, but the page still asks to log in
    out = await run(agent)
    assert out == ["Parei: a tela de entrada continua aberta. Peça de novo quando estiver logado."]
    assert [k for k, *_ in asked].count("entrada") == 3 and "Ainda vejo a tela de entrada" in asked[2][1]


async def test_declining_in_the_window_stops_politely(tmp_path):
    s = Session()
    agent, asked = build(tmp_path, s, LLM('{"action":"login"}'), ["abrir", "nao"])
    assert await run(agent) == ["Tudo bem, parei por aqui. Peça de novo quando quiser continuar."]


async def test_the_password_question_never_carries_the_offer(tmp_path):
    s = Session()
    llm = LLM('{"action":"login"}', '{"action":"done","answer":"x"}')
    agent, asked = build(tmp_path, s, llm, ["maria.s", "s3gredo"])
    await run(agent)
    password = next(a for a in asked if a[0] == "senha")
    assert password[2] is True and "abrir" not in password[1]                    # a secret answer is never taken for a command
