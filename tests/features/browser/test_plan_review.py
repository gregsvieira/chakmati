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


async def test_a_no_or_silence_never_ends_the_run_the_draft_just_stays(tmp_path):
    for answers in (["não", "não", "x"], [None, None, None]):
        events = []
        llm = LLM(GOAL, STEPS, DONE)
        agent, session, _ = build(tmp_path, llm, answers, events)
        out = await run(agent)
        assert out == ["abri a foto"] and session.started
        assert "GOAL (confirmed by the user): " + GOAL in llm.prompts[2] and "CHANGE REQUESTED" not in llm.prompts[2]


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
    for yes in ("Navega no instagram. Abre meu perfil. Clica na minha primeira foto", "open my profile", "mostra minhas fotos", "abre a própria foto de perfil"):
        assert own_account_task(yes), yes
    for no in ("pesquise sobre gatos", "abre o perfil do g1 no instagram", "compare preços de tênis",
               "Faça login na minha conta. Acesse mensagens e abra a conversa com willian e envie o audio", "abre a minha conta"):   # logging in is not about a profile
        assert not own_account_task(no), no


def test_handles_are_read_from_what_people_type_and_nothing_else():
    assert handle_of("@Maria.S") == "maria.s" and handle_of("https://www.instagram.com/maria.s/") == "maria.s" and handle_of("instagram.com/maria.s/?hl=pt") == "maria.s"
    assert handle_of("") == "" and handle_of("não sei") == "" and handle_of("a") == "" and handle_of("x" * 41) == ""


def test_the_handle_must_be_a_whole_part_of_the_path_not_a_piece_of_the_site_name():
    assert on_profile("https://www.instagram.com/maria.s/", "maria.s") and on_profile("https://www.tiktok.com/@maria.s", "maria.s")
    assert not on_profile("https://www.instagram.com/maria.s2/", "maria.s") and not on_profile("https://www.instagram.com/", "gram")
    assert not on_profile("https://www.instagram.com/p/Dgvax4muVNT/", "maria.s")


# --- a request that names an item by kind only ("minha foto") is asked about, not guessed ----------------------------------------------------------------
async def test_an_ambiguous_request_is_asked_about_with_the_models_own_question_and_the_answer_shapes_the_goal(tmp_path):
    events = []
    llm = LLM("? Qual foto você quer abrir?", "Abrir a primeira foto do perfil do usuário", STEPS, DONE)
    agent, _, asked = build(tmp_path, llm, ["a primeira do perfil", "sim", "sim", "joaoteste"], events)
    await run(agent, "Entre no meu perfil e clique na minha foto.")
    assert [k for k, _, _ in asked][:3] == ["detalhe", "objetivo", "plano"]       # the question comes before the goal is even written
    assert asked[0][1] == "Qual foto você quer abrir?" and asked[0][2] is False       # the model's words, plain text: it can be answered by voice
    assert "CLARIFIED by the user: a primeira do perfil" in llm.prompts[1] and "CLARIFIED by the user: a primeira do perfil" in llm.prompts[-1]
    assert events.index("ask:detalhe") < events.index("start")


async def test_no_question_is_ever_canned_a_clear_request_asks_nothing_before_the_goal(tmp_path):
    events = []
    llm = LLM("Enviar o áudio gravado na conversa com willian", STEPS, DONE)           # the model sees nothing open
    agent, _, asked = build(tmp_path, llm, ["sim", "sim"], events)
    await run(agent, 'Grave um áudio com "oi". Abra o Instagram. Clique no ícone "Add Photo or Video", anexe o áudio e clique em "Send".')
    assert [k for k, _, _ in asked] == ["objetivo", "plano"]                          # the words "photo" and "video" of an icon label do not start a question about photos


def test_the_objective_prompt_forbids_questions_about_what_the_request_does_not_mention():
    from chakmati.features.browser.agent import OBJECTIVE_SYSTEM
    assert "never about things the request does not mention" in OBJECTIVE_SYSTEM and "Never ask when the request is clear" in OBJECTIVE_SYSTEM


async def test_the_model_may_ask_its_own_question_once(tmp_path):
    events = []
    llm = LLM("? Qual conversa: a do João ou a da Maria?", "Abrir a conversa do João", STEPS, DONE)
    agent, _, asked = build(tmp_path, llm, ["a do João", "sim", "sim"], events)
    await run(agent, "pesquise algo sobre gatos")
    assert asked[0][0] == "detalhe" and asked[0][1] == "Qual conversa: a do João ou a da Maria?"
    assert asked[1][0] == "objetivo" and "Abrir a conversa do João" in asked[1][1]


async def test_a_model_that_keeps_asking_does_not_loop(tmp_path):
    events = []
    llm = LLM("? uma?", "? outra?", STEPS, DONE)
    agent, _, asked = build(tmp_path, llm, ["x", "sim", "sim"], events)
    await run(agent, "pesquise algo sobre gatos")
    assert [k for k, _, _ in asked] == ["detalhe", "objetivo", "plano"]            # one question only; the goal falls back to the request
    assert asked[1][1].startswith("Objetivo: pesquise algo sobre gatos")


async def test_a_request_about_messages_gets_neither_the_photo_question_nor_the_handle_question(tmp_path):
    events = []
    llm = LLM("Enviar um áudio na conversa com willian", STEPS, DONE)
    agent, _, asked = build(tmp_path, llm, ["sim", "sim"], events)
    await run(agent, "Navegue no instagram. Faça login na minha conta. Acesse mensagens e abra a conversa com willian e envie o audio: oi")
    assert [k for k, _, _ in asked] == ["objetivo", "plano"]                       # nothing about photos, no @ at the end


async def test_the_handle_question_names_the_goal_it_is_for(tmp_path):
    events = []
    llm = LLM(GOAL, STEPS, DONE, DONE)
    agent, _, asked = build(tmp_path, llm, ["sim", "sim", "@joaoteste"], events)
    await run(agent, "Abre minha primeira foto do instagram")
    handle = next(q for k, q, _ in asked if k == "perfil")
    assert handle.startswith(f"Para «{GOAL}»: qual é o seu usuário (@)")


def test_the_confirmed_plan_is_read_back_line_by_line():
    from chakmati.features.browser.agent import plan_lines
    task = "pedido\nGOAL (confirmed by the user): Abrir X\nPLAN (confirmed by the user):\n1. Abrir o site\n2) Buscar a pessoa\n3. Enviar\nCHANGE REQUESTED BY THE USER TO THE PLAN: nada"
    assert plan_lines(task) == ["Abrir o site", "Buscar a pessoa", "Enviar"]
    assert plan_lines("sem plano") == []


async def test_each_frame_says_which_plan_line_the_job_is_on(tmp_path):
    events = []
    llm = LLM("Objetivo", "1. Abrir o site\n2. Buscar a pessoa\n3. Enviar", '{"action":"scroll","dir":"down","step":2}', '{"action":"done","answer":"ok","step":3}')
    agent, _, _ = build(tmp_path, llm, ["sim", "sim"], events)
    await run(agent, "Faça algo no site")
    plans = [f.get("plan") for f in agent._frames.list(JOB)]
    assert plans[0] == "Passo 1 de 3: Abrir o site"                        # before the model said anything: the first line
    assert "Passo 2 de 3: Buscar a pessoa" in plans                         # what the model reported, shown on the next frame
