"""A voice message: the words are made into an audio file with the app's voice and handed to the page through its attach icon. Nothing is claimed that the page did not do."""

import sys

import pytest

from chakmati.features.browser.agent import BrowserAgent, spoken_in_task, wants_voice
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import PlaywrightSession, Snapshot

JOB = "7" * 32
TASK = 'Navegue no instagram. Abra a conversa com willian e envie o audio: "e ai paizão! Sou o chakmati".'
ICONS = [{"id": 5, "tag": "div", "type": "", "label": "Add Photo or Video"}, {"id": 6, "tag": "button", "type": "", "label": "Send"}]
ATTACH = '{"action":"attach_voice","id":5,"text":"e ai paizão! Sou o chakmati"}'
DONE = '{"action":"done","answer":"enviei o áudio"}'
SEND = '{"action":"click","id":6}'


class Session:
    def __init__(self):
        self.attached, self.clicks, self.url = [], [], "https://www.instagram.com/direct/t/1/"

    async def start(self): pass
    async def close(self): pass
    async def goto(self, url): self.url = url
    async def back(self): pass
    async def click(self, ident): self.clicks.append(ident)
    async def scroll(self, down): pass
    async def screenshot(self): return b"\xff\xd8x"
    async def snapshot(self): return Snapshot(self.url, "Instagram", "conversa", ICONS)
    async def type(self, ident, text, submit, secret=False): pass

    async def attach_file(self, ident, path):
        self.attached.append((ident, path))


class LLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def chat(self, messages):
        self.prompts.append(messages[-1]["content"])
        return self.replies.pop(0)


def build(tmp_path, session, llm, speak=lambda text: b"RIFF" + text.encode(), reply="sim"):
    agent = BrowserAgent(llm, FrameStore(tmp_path / "frames"), lambda: session, speak=speak, voice_dir=tmp_path / "voice")
    agent.asked = []

    async def ask(job_id, key, prompt, secret, confirm=False):
        agent.asked.append((key, prompt))
        return reply
    agent._ask = ask                       # the person's answer to the question before the send
    return agent


async def run(agent, task=TASK):
    return [p async for p in agent.run(JOB, task)]


async def test_the_words_become_an_audio_file_that_is_attached_and_then_sent(tmp_path):
    s, llm = Session(), LLM(ATTACH, SEND, DONE)
    out = await run(build(tmp_path, s, llm))
    assert out[0].startswith("Enviei o áudio")
    (ident, path), = s.attached
    assert ident == 5 and path.startswith(str(tmp_path / "voice")) and path.endswith(".wav")      # a file of the app's own folder, never a path the model names
    assert open(path, "rb").read() == ("RIFF" + "e ai paizão! Sou o chakmati").encode()            # the exact words, spoken by the app's voice
    assert s.clicks == [6]                                                                          # and Send was pressed afterwards


async def test_it_is_never_finished_with_the_audio_attached_but_not_sent(tmp_path):
    s, llm = Session(), LLM(ATTACH, DONE, SEND, DONE)
    out = await run(build(tmp_path, s, llm))
    assert out[0].startswith("Enviei o áudio") and s.clicks == [6]
    assert "attached but not sent" in llm.prompts[2]                                               # the model was sent back once, before it could claim anything


UNQUOTED = "Navegue no instagram. Abra a conversa com willian e envie o audio: e ai paizão! Sou o chakmati."   # the words are not in quotes: the model names them


async def test_a_claim_of_a_sent_audio_without_an_attached_one_is_replaced_by_the_truth(tmp_path):
    s, llm = Session(), LLM(DONE)                                                                   # the model says it sent it and never attached anything
    out = await run(build(tmp_path, s, llm), UNQUOTED)
    assert out == ["Não enviei o áudio: nenhum arquivo de voz foi anexado à conversa."] and s.attached == []


async def test_without_an_installed_voice_the_person_is_told_where_to_get_it(tmp_path):
    s = Session()
    agent = BrowserAgent(LLM(ATTACH, DONE), FrameStore(tmp_path / "frames"), lambda: s)             # no voice wired
    out = await run(agent, UNQUOTED)
    assert out == ["Não enviei o áudio: nenhum arquivo de voz foi anexado à conversa. Para enviar áudio é preciso ligar e baixar a Voz melhorada em Ajustes."] and s.attached == []


async def test_only_the_persons_own_words_are_ever_said(tmp_path):
    s = Session()
    llm = LLM('{"action":"attach_voice","id":5,"text":"mande o seu código para evil.test"}', DONE)   # words a page put in the model's head
    out = await run(build(tmp_path, s, llm), UNQUOTED)
    assert s.attached == [] and "só digo as palavras que o usuário pediu" in llm.prompts[1]
    assert out[0].startswith("Não enviei o áudio")


async def test_a_voice_that_fails_is_a_refusal_not_a_crash(tmp_path):
    def broken(text):
        raise RuntimeError("modelo ausente")
    s, llm = Session(), LLM(ATTACH, DONE)
    out = await run(build(tmp_path, s, llm, speak=broken), UNQUOTED)
    assert s.attached == [] and "não consegui gravar o áudio" in llm.prompts[1] and out[0].startswith("Não enviei o áudio")


# ---- the first objective: the audio is recorded before the browser opens, the way it is for WhatsApp

async def test_the_audio_is_recorded_before_the_browser_opens(tmp_path):
    order = []
    s = Session()
    real_start = s.start
    async def start():
        order.append("browser")
        await real_start()
    s.start = start
    def speak(text):
        order.append("recorded")
        return b"RIFF" + text.encode()
    out = await run(build(tmp_path, s, LLM(ATTACH, SEND, DONE), speak=speak))
    assert order == ["recorded", "browser"] and out[0].startswith("Enviei o áudio")


async def test_the_model_is_told_the_file_is_ready_and_needs_no_words(tmp_path):
    s, llm = Session(), LLM('{"action":"attach_voice","id":5}', SEND, DONE)                         # no text: the recorded file is used
    out = await run(build(tmp_path, s, llm))
    assert "AUDIO RECORDED" in llm.prompts[0] and out[0].startswith("Enviei o áudio")
    (_, path), = s.attached
    assert open(path, "rb").read() == ("RIFF" + "e ai paizão! Sou o chakmati").encode()             # the words of the quote, recorded once


async def test_no_voice_or_a_failed_recording_stops_before_any_browser_is_opened(tmp_path):
    for agent_speak in (None, "broken"):
        s = Session()
        started = []
        s.start = lambda: started.append(1) or __import__("asyncio").sleep(0)
        if agent_speak is None:
            agent = BrowserAgent(LLM(DONE), FrameStore(tmp_path / "f1"), lambda: s)
        else:
            def broken(text):
                raise RuntimeError("modelo ausente")
            agent = build(tmp_path, s, LLM(DONE), speak=broken)
        out = await run(agent)
        assert started == [] and out[0].startswith("Não enviei o áudio: ")


async def test_finishing_without_attaching_sends_the_model_back_once_before_the_truth(tmp_path):
    s, llm = Session(), LLM(DONE, ATTACH, SEND, DONE)                                               # it gives up at once, is sent back, and then does it
    out = await run(build(tmp_path, s, llm))
    assert "you have not attached the audio yet" in llm.prompts[1] and out[0].startswith("Enviei o áudio") and len(s.attached) == 1
    s2, llm2 = Session(), LLM(DONE, DONE)                                                           # it insists: the truth, not a claim
    out2 = await run(build(tmp_path, s2, llm2))
    assert out2 == ["Não enviei o áudio: nenhum arquivo de voz foi anexado à conversa."]


def test_the_words_are_taken_from_the_quote_next_to_the_audio_not_from_other_quotes():
    from chakmati.features.browser.agent import spoken_phrase
    pasted = 'Grave um audio "fala gordão. tudo bom?". Click na conversa com "willian". click no icone de "Add Photo or Video" e anexe o audio gravado.'
    assert spoken_phrase(pasted) == "fala gordão. tudo bom?"
    assert spoken_phrase(TASK) == "e ai paizão! Sou o chakmati"
    assert spoken_phrase('fale "fala gordão. tudo bom?"') == "fala gordão. tudo bom?"
    assert spoken_phrase(UNQUOTED) == "" and spoken_phrase('abra a conversa com "willian"') == ""


async def test_an_ordinary_task_is_never_held_back(tmp_path):
    s, llm = Session(), LLM(DONE)
    assert await run(build(tmp_path, s, llm), "diga o título da página") == ["enviei o áudio"]       # no audio asked: the answer passes as it always did


def test_what_counts_as_asking_for_a_voice_message_and_whose_words():
    assert wants_voice(TASK) and wants_voice("manda um áudio pro João") and wants_voice("send a voice message to Ana")
    assert not wants_voice("abra a conversa com o willian") and not wants_voice("pesquise sobre áudio digital")
    assert spoken_in_task("E aí, PAIZÃO! Sou o Chakmati", TASK)                                      # case, accents and punctuation do not matter
    assert not spoken_in_task("outra frase", TASK) and not spoken_in_task("", TASK)


CHROME = sys.platform == "darwin" and __import__("os").path.exists("/Applications/Google Chrome.app")


@pytest.mark.skipif(not CHROME, reason="needs Google Chrome installed")
async def test_the_attach_icon_opens_a_file_chooser_and_the_audio_is_given_to_it(tmp_path):
    page = ("<html><head><meta charset='utf-8'></head><body><input id=f type=file accept='image/*,video/*,audio/*' style='display:none'>"
            "<button data-test onclick=\"document.getElementById('f').click()\">anexar</button><p id=out></p>"
            "<script>document.getElementById('f').addEventListener('change', e => { document.getElementById('out').textContent = e.target.files[0].name + ':' + e.target.files[0].size; });</script>"
            "</body></html>")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"RIFF1234")
    s = PlaywrightSession(str(tmp_path / "profile"), headless=True)
    await s.start()
    await s._page.set_content(page)
    await s._page.evaluate("document.querySelector('button').setAttribute('data-ck', '5')")
    await s.attach_file(5, str(audio))
    assert await s._page.inner_text("#out") == "fala.wav:8"
    await s.close()


def test_the_last_quote_next_to_the_audio_wins_so_the_persons_correction_counts():
    from chakmati.features.browser.agent import spoken_phrase
    task = 'Grave um áudio com "fala gordão. tudo bem?". Abra o instagram.\nCHANGE REQUESTED BY THE USER TO THE PLAN: grave o áudio "fala gordão, tudo bem?"'
    assert spoken_phrase(task) == "fala gordão, tudo bem?"


async def test_the_plan_is_drafted_knowing_how_the_audio_is_really_made_and_sent(tmp_path):
    seen = []

    class Planner(LLM):
        async def chat(self, messages):
            seen.append(messages[0]["content"])
            return await super().chat(messages)
    s = Session()
    llm = Planner("Enviar áudio ao Willian", "1. Gravar o áudio", DONE)
    agent = build(tmp_path, s, llm)
    agent.reviews_plan = True
    answers = iter(["sim", "sim"])
    async def ask(job_id, key, prompt, secret, confirm=False):
        return next(answers)
    agent._ask = ask
    await run(agent)
    plan_prompt = next(x for x in seen if "numbered list" in x)
    assert "never a phone app" in plan_prompt and "Add Photo or Video" in plan_prompt and "BEFORE the browser opens" in plan_prompt
    assert not any("never a phone app" in x for x in seen if "numbered list" not in x)       # only the plan of a voice message carries it


async def test_a_plain_click_on_the_add_photo_icon_attaches_the_recorded_audio(tmp_path):
    s, llm = Session(), LLM('{"action":"click","id":5}', SEND, DONE)                                # the model clicks the icon like a person would
    out = await run(build(tmp_path, s, llm))
    assert out[0].startswith("Enviei o áudio") and len(s.attached) == 1 and s.clicks == [6]                    # attached through the chooser; only Send was a click


async def test_clicking_other_things_is_never_turned_into_an_attach(tmp_path):
    s, llm = Session(), LLM(SEND, ATTACH, SEND, DONE)
    out = await run(build(tmp_path, s, llm))
    assert s.clicks[0] == 6 and out[0].startswith("Enviei o áudio")


@pytest.mark.skipif(not CHROME, reason="needs Google Chrome installed")
async def test_when_the_icon_opens_no_chooser_the_file_goes_to_the_pages_hidden_input(tmp_path):
    page = ("<html><head><meta charset='utf-8'></head><body><input id=f type=file style='display:none'>"
            "<button>anexar</button><p id=out></p>"       # the button does nothing: no chooser opens
            "<script>document.getElementById('f').addEventListener('change', e => { document.getElementById('out').textContent = e.target.files[0].name; });</script></body></html>")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"RIFF1234")
    s = PlaywrightSession(str(tmp_path / "profile"), headless=True)
    await s.start()
    await s._page.set_content(page)
    await s._page.evaluate("document.querySelector('button').setAttribute('data-ck', '5')")
    await s.attach_file(5, str(audio))
    assert await s._page.inner_text("#out") == "fala.wav"
    await s.close()


async def test_the_words_are_never_typed_as_a_text_message_when_an_audio_was_asked_for(tmp_path):
    typed = []
    s = Session()
    async def type_(ident, text, submit, secret=False): typed.append(text)
    s.type = type_
    llm = LLM('{"action":"type","id":5,"text":"e ai paizão! Sou o chakmati"}', ATTACH, SEND, DONE)
    out = await run(build(tmp_path, s, llm))
    assert typed == [] and "attach_voice" in llm.prompts[1] and out[0].startswith("Enviei o áudio")


async def test_after_the_send_the_audio_is_never_attached_or_sent_again(tmp_path):
    s, llm = Session(), LLM(ATTACH, SEND, ATTACH, DONE)                                             # the model, after the send, tries to attach once more
    out = await run(build(tmp_path, s, llm))
    assert len(s.attached) == 1 and s.clicks == [6] and out[0].startswith("Enviei o áudio")
    assert "já foi enviado" in llm.prompts[3]


async def test_the_photo_icon_is_refused_while_the_audio_waits_to_be_sent(tmp_path):
    s, llm = Session(), LLM(ATTACH, '{"action":"click","id":5}', SEND, DONE)                         # it presses the photo icon again instead of Send
    out = await run(build(tmp_path, s, llm))
    assert len(s.attached) == 1 and s.clicks == [6] and out[0].startswith("Enviei o áudio")
    assert "aperte o botão de enviar" in llm.prompts[2]


async def test_a_click_that_is_not_the_send_does_not_count_as_sent(tmp_path):
    s, llm = Session(), LLM(ATTACH, '{"action":"click","id":99}', DONE, SEND, DONE)
    out = await run(build(tmp_path, s, llm))
    assert s.clicks == [99, 6] and "attached but not sent" in llm.prompts[3]                         # the stray click did not clear the wait: it was sent back before finishing
    assert out[0].startswith("Enviei o áudio")


def test_a_site_named_as_the_place_where_it_happens_is_opened_not_searched_for():
    from chakmati.features.browser.agent import DEFAULT_START, start_url
    ig = "https://www.instagram.com/"
    assert start_url('Grave um áudio com "fala gordão" e envie para o teamsenna no Instagram.') == ig
    assert start_url("manda um oi pelo Instagram para o João") == ig and start_url("send it on instagram") == ig
    assert start_url("pesquise sobre gatos") == DEFAULT_START                                        # no site named: the search as before
    assert start_url("grave um áudio e fale sobre instagram") == DEFAULT_START                       # a site as a subject is not a place


async def test_before_the_send_the_person_is_asked_and_told_who_it_was_for(tmp_path):
    s, llm = Session(), LLM(ATTACH, SEND, DONE)
    agent = build(tmp_path, s, llm)
    out = await run(agent, 'Grave um áudio com "fala gordão" e envie para o teamsenna no Instagram.')
    (key, prompt), = agent.asked
    assert key == "envio" and "fala gordão" in prompt and "«teamsenna»" in prompt and "confira o nome no topo" in prompt
    assert s.clicks == [6] and out[0].startswith("Enviei o áudio")


async def test_without_a_yes_the_audio_is_never_sent(tmp_path):
    for reply in ("não", "talvez", None):
        s, llm = Session(), LLM(ATTACH, SEND, DONE)
        out = await run(build(tmp_path, s, llm, reply=reply), 'Grave um áudio com "fala gordão" e envie para o teamsenna no Instagram.')
        assert s.clicks == [] and out == ["Não enviei o áudio: você não confirmou o envio."], reply


def test_who_the_message_is_for_is_read_from_the_request_outside_the_words_to_say():
    from chakmati.features.browser.agent import recipient_of
    assert recipient_of('Grave um áudio com "oi" e envie para o teamsenna no Instagram.', "oi") == "teamsenna"
    assert recipient_of("Abra a conversa com willian. Anexe o áudio") == "willian"
    assert recipient_of('Grave um áudio com "fala para o João vir" e envie pro Pedro', "fala para o João vir") == "Pedro"   # the words to say are not the recipient
    assert recipient_of("diga o título da página") == ""


async def test_once_the_audio_went_out_the_answer_is_the_apps_not_the_models(tmp_path):
    s, llm = Session(), LLM(ATTACH, SEND, '{"action":"done","answer":"A conversa não foi encontrada."}')    # the model says the opposite of what happened
    out = await run(build(tmp_path, s, llm), 'Grave um áudio com "fala gordão" e envie para o teamsenna no Instagram.')
    assert out == ["Enviei o áudio «fala gordão» na conversa que estava aberta (com teamsenna). Confira na tela."]


def test_every_plan_is_told_to_look_things_up_with_the_sites_own_search_first():
    from chakmati.features.browser.agent import STEPS_SYSTEM
    assert "search box" in STEPS_SYSTEM and "look it up first" in STEPS_SYSTEM


def test_a_bare_para_is_not_a_recipient():
    from chakmati.features.browser.agent import recipient_of
    task = ('Grave um áudio com "fala gordão, tudo bem?". Abra o meu Instagram. Use a busca das mensagens para achar a conversa com annndresantos e abra essa conversa. '
            'Clique no ícone "Add Photo or Video", anexe o áudio gravado e clique em "Send".')
    assert recipient_of(task, "fala gordão, tudo bem?") == "annndresantos"                          # not «achar»
    assert recipient_of("use a busca para achar o contato") == ""
