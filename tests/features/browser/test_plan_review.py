"""The person confirms the goal, then the steps, before any browser opens; "my photo" is never finished on someone else's page."""

from chakmati.features.browser.agent import BrowserAgent, handle_of, on_profile, own_account_task
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import Snapshot

JOB = "c" * 32
GOAL = "Abrir a foto própria do usuário"
STEPS = "1. Abrir o Instagram\n2. Abrir o perfil do usuário pelo menu\n3. Abrir a primeira foto"
DONE = '{"action":"done","answer":"abri a foto"}'


class Session:
    def __init__(self, events):
        self.events, self.url, self.started = events, "https://www.instagram.com/", False

    async def start(self): self.started = True; self.events.append("start")
    async def close(self): pass
    async def goto(self, url): self.url = url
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
            raise RuntimeError("no more replies")
        return self.replies.pop(0)


def build(tmp_path, llm, answers, events):
    asked = []

    async def ask(job_id, key, question, secret, confirm=False):
        asked.append((key, question, secret))
        events.append(f"ask:{key}")
        return answers.pop(0) if answers else None
    session = Session(events)
    return BrowserAgent(llm, FrameStore(tmp_path), lambda: session, ask=ask, review=True), session, asked


async def run(agent, task="Abre a minha primeira foto do instagram"):
    return [p async for p in agent.run(JOB, task)]


async def test_goal_then_steps_are_confirmed_before_the_browser_opens(tmp_path):
    events = []
    llm = LLM(GOAL, STEPS, DONE)
    agent, _, asked = build(tmp_path, llm, ["sim", "sim", "joaoteste"], events)
    await run(agent)
    assert events[:3] == ["ask:objetivo", "ask:plano", "start"]            # nothing opens before both answers
    assert GOAL in asked[0][1] and "Está certo?" in asked[0][1]
    assert "Abrir o perfil do usuário pelo menu" in asked[1][1] and "Posso seguir?" in asked[1][1]
    assert all(secret is False for _, _, secret in asked)                   # neither is secret: the person may answer by voice
    sent = llm.prompts[2]                                                   # the first browser step already carries the confirmed goal and plan
    assert "GOAL (confirmed by the user): " + GOAL in sent and "PLAN (confirmed by the user)" in sent


async def test_the_person_rewrites_the_goal_and_changes_the_steps(tmp_path):
    events = []
    llm = LLM(GOAL, STEPS, DONE)
    agent, _, _ = build(tmp_path, llm, ["Abrir a segunda foto do meu perfil", "pule o passo 1, já estou logado", "joaoteste"], events)
    await run(agent)
    assert "GOAL (confirmed by the user): Abrir a segunda foto do meu perfil" in llm.prompts[2]
    assert "CHANGE REQUESTED BY THE USER TO THE PLAN: pule o passo 1" in llm.prompts[2]


async def test_no_at_either_round_stops_with_the_browser_closed(tmp_path):
    for answers, asks in ((["não"], ["ask:objetivo"]), (["sim", "não"], ["ask:objetivo", "ask:plano"])):
        events = []
        agent, session, _ = build(tmp_path, LLM(GOAL, STEPS), answers, events)
        out = await run(agent)
        assert out == ["Tudo bem, não abri o navegador."] and events == asks and not session.started


async def test_no_answer_in_time_stops_too(tmp_path):
    events = []
    agent, session, _ = build(tmp_path, LLM(GOAL, STEPS), [], events)
    assert await run(agent) == ["Tudo bem, não abri o navegador."] and not session.started


async def test_a_model_that_cannot_draft_still_gets_a_reviewable_plan(tmp_path):
    events = []
    agent, _, asked = build(tmp_path, LLM(), ["sim", "sim", "x"], events)          # the model raises on every draft
    await run(agent, "pesquise sobre gatos")
    assert asked[0][1].startswith("Objetivo: pesquise sobre gatos")
    assert asked[1][1].startswith("Passos para") and "1. " in asked[1][1]


async def test_without_the_review_flag_nothing_changes(tmp_path):
    session = Session([])
    asked = []

    async def ask(*a, **k): asked.append(a)
    agent = BrowserAgent(LLM(DONE), FrameStore(tmp_path), lambda: session, ask=ask)
    assert not agent.reviews_plan
    assert await run(agent, "diga o título") == ["abri a foto"] and not asked


async def test_my_photo_is_not_finished_on_someone_elses_page(tmp_path):
    events = []
    goto = '{"action":"goto","url":"https://www.instagram.com/joaoteste/"}'
    llm = LLM(GOAL, STEPS, DONE, goto, DONE)                               # done on the feed -> sent back -> opens the profile -> done
    agent, session, asked = build(tmp_path, llm, ["sim", "sim", "@JoaoTeste"], events)
    out = await run(agent)
    assert [k for k, _, _ in asked] == ["objetivo", "plano", "perfil"]    # the handle is asked once, as plain text
    assert asked[2][2] is False
    assert out == ["abri a foto"] and session.url.endswith("/joaoteste/")
    assert "their handle is joaoteste" in llm.prompts[4]                    # the model was told where to go


async def test_a_task_that_is_not_about_the_persons_own_page_never_asks_for_a_handle(tmp_path):
    events = []
    agent, _, asked = build(tmp_path, LLM(GOAL, STEPS, DONE), ["sim", "sim"], events)
    await run(agent, "diga o título da página do g1")
    assert [k for k, _, _ in asked] == ["objetivo", "plano"]


def test_what_counts_as_a_task_about_the_persons_own_page():
    for yes in ("Navega no instagram. Abre meu perfil. Clica na minha primeira foto", "open my profile", "abre a minha conta", "mostra minhas fotos", "abre a própria conta"):
        assert own_account_task(yes), yes
    for no in ("pesquise sobre gatos", "abre o perfil do g1 no instagram", "compare preços de tênis"):
        assert not own_account_task(no), no


def test_handles_are_read_from_what_people_type_and_nothing_else():
    assert handle_of("@Maria.S") == "maria.s" and handle_of("https://www.instagram.com/maria.s/") == "maria.s" and handle_of("instagram.com/maria.s/?hl=pt") == "maria.s"
    assert handle_of("") == "" and handle_of("não sei") == "" and handle_of("a") == "" and handle_of("x" * 41) == ""


def test_the_handle_must_be_a_whole_part_of_the_path_not_a_piece_of_the_site_name():
    assert on_profile("https://www.instagram.com/maria.s/", "maria.s") and on_profile("https://www.tiktok.com/@maria.s", "maria.s")
    assert not on_profile("https://www.instagram.com/maria.s2/", "maria.s") and not on_profile("https://www.instagram.com/", "gram")
    assert not on_profile("https://www.instagram.com/p/Dgvax4muVNT/", "maria.s")
