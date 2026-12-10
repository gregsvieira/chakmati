"""When the steps run out or a login is not accepted the agent asks instead of going silent; and a password is never shown (pictures) nor read (snapshot)."""

import io
import json
import shutil
import sys

import pytest

from chakmati.features.browser.agent import BrowserAgent, MAX_EXTENSIONS, _go_on
from chakmati.features.browser.frames import FrameStore
from chakmati.features.browser.session import PlaywrightSession

from .test_inputs import JOB, LLM, AcceptingSession, FormSession

SCROLL = '{"action":"scroll","dir":"down"}'
DONE = '{"action":"done","answer":"pronto"}'


def make(llm, tmp_path, session, ask, steps=2):
    return BrowserAgent(llm, FrameStore(tmp_path), lambda: session, ask=ask, max_steps=steps)


async def run(agent, task="veja a página"):
    return [p async for p in agent.run(JOB, task)]


@pytest.mark.parametrize("said,expected", [
    (None, None), ("não", None), ("Não.", None), ("para", None), ("parar!", None), ("cancela", None),
    ("sim", ""), ("Sim!", ""), ("ok", ""), ("continua", ""),
    ("tenta com outra senha", "tenta com outra senha"), ("não, tenta de novo", "não, tenta de novo"),
])
def test_what_the_person_says_to_go_on(said, expected):
    assert _go_on(said) == expected


async def test_when_the_steps_run_out_it_asks_and_goes_on_from_the_same_page(tmp_path):
    asked, session = [], FormSession()

    async def ask(job_id, key, question, secret):
        asked.append((key, secret))
        return "sim"
    llm = LLM(SCROLL, SCROLL, SCROLL, DONE)
    assert await run(make(llm, tmp_path, session, ask)) == ["pronto"]
    assert asked == [("continuar", False)]
    assert len(llm.prompts) == 4   # two steps, the question, two more: nothing started over


async def test_saying_no_stops_with_the_number_of_steps(tmp_path):
    async def ask(job_id, key, question, secret): return "não"
    out = await run(make(LLM(SCROLL, SCROLL), tmp_path, FormSession(), ask))
    assert out == ["Parei depois de 2 passos sem concluir."]


async def test_the_new_goal_the_person_dictates_reaches_the_next_step(tmp_path):
    async def ask(job_id, key, question, secret): return "abre a primeira foto"
    llm = LLM(SCROLL, SCROLL, DONE)
    assert await run(make(llm, tmp_path, FormSession(), ask)) == ["pronto"]
    assert "abre a primeira foto" in llm.prompts[2] and "abre a primeira foto" not in llm.prompts[1]


async def test_nobody_to_ask_stops_as_before(tmp_path):
    out = await run(make(LLM(SCROLL, SCROLL), tmp_path, FormSession(), None))
    assert out == ["Parei depois de 2 passos sem concluir."]


async def test_it_cannot_be_told_to_go_on_forever(tmp_path):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append(key)
        return "sim"
    out = await run(make(LLM(*[SCROLL] * 20), tmp_path, FormSession(), ask))
    assert len(asked) == MAX_EXTENSIONS and out == [f"Parei depois de {2 * (MAX_EXTENSIONS + 1)} passos sem concluir."]


LOGIN = '{"action":"login"}'


def answers_for(extra=None):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append(key)
        return (extra or {}).get(key) or {"usuario": "maria.s", "senha": "s3gredo!", "outro_login": "sim"}[key]
    return asked, ask


async def test_a_login_the_site_did_not_accept_is_not_sent_again_without_asking(tmp_path):
    asked, ask = answers_for({"outro_login": "não"})
    session = FormSession()   # the page keeps showing the login form: it was refused
    out = await run(make(LLM(LOGIN, LOGIN), tmp_path, session, ask, steps=12))
    assert out == ["Parei: o site não aceitou o usuário e a senha. Confira os dados e peça de novo quando quiser."]
    assert asked == ["usuario", "senha", "outro_login"]
    assert len(session.typed) == 2 and session.clicks == [3]   # sent once, not again


async def test_saying_yes_asks_for_new_data_and_tries_once_more(tmp_path):
    asked, ask = answers_for()
    session = AcceptingSession(accept_after=2)
    out = await run(make(LLM(LOGIN, LOGIN, DONE), tmp_path, session, ask, steps=12))
    assert asked == ["usuario", "senha", "outro_login", "usuario", "senha"]
    assert len(session.typed) == 4 and out == ["pronto"]


async def test_the_refusal_questions_and_notes_never_carry_the_password(tmp_path):
    asked, ask = answers_for({"outro_login": "não"})
    llm, frames = LLM(LOGIN, LOGIN), FrameStore(tmp_path)
    await run(BrowserAgent(llm, frames, lambda: FormSession(), ask=ask, max_steps=12))
    seen = json.dumps(llm.prompts) + json.dumps([f["note"] for f in frames.list(JOB)])
    assert "s3gredo!" not in seen and "maria.s" not in seen


# --- a real Chrome: the picture and the snapshot never carry a password ---------------------------------------------------------------------
CHROME = sys.platform == "darwin" and __import__("os").path.exists("/Applications/Google Chrome.app")
live = pytest.mark.skipif(not CHROME, reason="needs Google Chrome installed")

PAGE = """<html><body style="margin:0;background:#fff">
<input id="u" type="text" aria-label="user" style="position:absolute;left:20px;top:20px;width:300px;height:40px;font-size:20px">
<input id="p" type="password" name="password" style="position:absolute;left:20px;top:100px;width:300px;height:40px;font-size:20px">
<button id="eye" style="position:absolute;left:340px;top:100px" onclick="p.type = p.type === 'password' ? 'text' : 'password'">show</button>
<button id="rebuild" style="position:absolute;left:340px;top:160px"
  onclick="const n = p.cloneNode(); n.value = p.value; n.type = 'text'; n.removeAttribute('data-chk-secret'); p.replaceWith(n); n.id = 'p'">new</button>
</body></html>"""
SECRET = "Zx9-top-secret"


@pytest.fixture
async def page(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile"), headless=True)
    await s.start()
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body=PAGE, content_type="text/html"))
    await s.goto("https://example.test/login")
    yield s
    await s.close()


def dark_share(jpeg: bytes, box: tuple[int, int, int, int]) -> float:
    from PIL import Image
    img = Image.open(io.BytesIO(jpeg)).convert("L").crop(box)
    pixels = img.tobytes()
    return sum(1 for v in pixels if v < 80) / len(pixels)


FIELD = (22, 102, 318, 138)   # inside the password box


async def _typed(session):
    elements = (await session.snapshot()).elements
    ident = next(e["id"] for e in elements if e["type"] == "password")
    await session.type(ident, SECRET, False, secret=True)


@live
async def test_the_picture_paints_over_a_password_field(page):
    await _typed(page)
    assert dark_share(await page.screenshot(), FIELD) > 0.9


@live
async def test_the_picture_still_hides_it_after_the_eye_shows_the_text(page):
    await _typed(page)
    await page._page.click("#eye")
    assert await page._page.input_value("#p") == SECRET and await page._page.get_attribute("#p", "type") == "text"
    assert dark_share(await page.screenshot(), FIELD) > 0.9


@live
async def test_the_picture_hides_a_field_the_page_rebuilt_as_plain_text(page):
    await _typed(page)
    await page._page.click("#rebuild")   # a new node: our mark is gone, its name still says it is a password
    assert await page._page.get_attribute("#p", "data-chk-secret") is None
    assert dark_share(await page.screenshot(), FIELD) > 0.9


@live
async def test_the_model_never_reads_the_value_of_a_password_field(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile3"), headless=True)
    await s.start()
    html = PAGE.replace(' aria-label="user"', ' aria-label=""').replace('name="password"', 'name="x"')   # no aria-label, nothing to say it is a password: only the type
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body=html, content_type="text/html"))
    await s.goto("https://example.test/login")
    await _typed(s)
    await s._page.click("#eye")
    labels = json.dumps((await s.snapshot()).elements)
    await s.close()
    assert SECRET not in labels


async def test_done_is_not_believed_while_the_page_still_asks_for_the_password(tmp_path):
    asked, ask = answers_for({"outro_login": "não"})
    session = FormSession()   # the site shows no error: the form just stays
    out = await run(make(LLM(LOGIN, '{"action":"done","answer":"entrei"}'), tmp_path, session, ask, steps=12))
    assert out == ["Parei: o site não aceitou o usuário e a senha. Confira os dados e peça de novo quando quiser."]
    assert asked == ["usuario", "senha", "outro_login"]


async def test_saying_yes_after_a_false_done_logs_in_again_with_new_data(tmp_path):
    asked, ask = answers_for()
    session = AcceptingSession(accept_after=2)
    out = await run(make(LLM(LOGIN, '{"action":"done","answer":"entrei"}', LOGIN, DONE), tmp_path, session, ask, steps=12))
    assert asked == ["usuario", "senha", "outro_login", "usuario", "senha"] and len(session.typed) == 4 and out == ["pronto"]


async def test_done_is_fine_when_the_login_form_is_gone(tmp_path):
    asked, ask = answers_for()
    out = await run(make(LLM(LOGIN, '{"action":"done","answer":"entrei"}'), tmp_path, AcceptingSession(), ask, steps=12))
    assert out == ["entrei"] and "outro_login" not in asked


# --- the site sends a verification code (WhatsApp, SMS, e-mail): the person is asked for it in the conversation -------------------------------
from chakmati.features.browser.agent import code_field  # noqa: E402
from chakmati.features.browser.session import BrowserError, Snapshot  # noqa: E402

CODE_PAGE = Snapshot(
    "https://www.instagram.com/accounts/login/two_step_verification", "Instagram",
    "Check your WhatsApp messages Enter the code we sent to your WhatsApp account at +55 ** *****-**81. Trust this device",
    [{"id": 1, "tag": "input", "type": "", "label": "Code"}, {"id": 2, "tag": "input", "type": "checkbox", "label": "Trust this device"},
     {"id": 3, "tag": "div", "type": "", "label": "Continue"}, {"id": 4, "tag": "div", "type": "", "label": "Try another way"}])


class CodeSession(FormSession):
    """The page asks for a code until it was typed and the form sent `accept_after` times."""
    def __init__(self, accept_after=1):
        super().__init__()
        self.accept_after = accept_after

    async def snapshot(self):
        if len(self.clicks) < self.accept_after:
            return CODE_PAGE
        return Snapshot("https://www.instagram.com/", "Início", "Seu feed", [{"id": 1, "tag": "a", "type": "", "label": "Perfil"}])


def test_only_a_page_that_asks_for_a_code_has_a_code_field():
    assert code_field(CODE_PAGE)["id"] == 1
    plain = Snapshot("https://x.test/", "Busca", "Resultados da busca", [{"id": 1, "tag": "input", "type": "text", "label": "Search code samples"}])
    assert code_field(plain) is None                       # a box with "code" in it on an ordinary page
    no_box = Snapshot("https://x.test/", "Aviso", "Enter the code we sent", [{"id": 1, "tag": "div", "type": "", "label": "Continue"}])
    assert code_field(no_box) is None


async def test_a_code_page_asks_the_person_in_the_conversation_and_never_shows_it(tmp_path):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append((key, secret))
        return "482913"
    session, llm, frames = CodeSession(), LLM('{"action":"done","answer":"entrei"}'), FrameStore(tmp_path)
    out = await run(BrowserAgent(llm, frames, lambda: session, ask=ask, max_steps=12))
    assert out == ["entrei"] and asked == [("codigo", True)]                 # asked, and as a hidden answer
    assert session.typed == [(1, "482913", False, True)] and session.clicks == [3]   # typed as a secret, then "Continue" (not "Try another way")
    seen = json.dumps(llm.prompts) + json.dumps([f["note"] for f in frames.list(JOB)])
    assert "482913" not in seen


async def test_a_refused_code_is_asked_again_and_then_given_up(tmp_path):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append(question)
        return "000000"
    out = await run(make(LLM('{"action":"done","answer":"entrei"}'), tmp_path, CodeSession(accept_after=99), ask, steps=12))
    assert len(asked) == 3 and "novo código" in asked[1]
    assert out == ["Não consegui concluir: o site ainda pede o código de verificação. Peça de novo quando tiver o código."]


async def test_no_code_in_time_stops_politely(tmp_path):
    async def ask(job_id, key, question, secret): return None
    out = await run(make(LLM(), tmp_path, CodeSession(), ask, steps=12))
    assert out == ["Não recebi o código a tempo, então parei. Peça de novo quando quiser continuar."]


async def test_nobody_to_ask_for_the_code_is_said(tmp_path):
    out = await run(make(LLM(), tmp_path, CodeSession(), None, steps=12))
    assert out == ["O site pediu um código de verificação, mas não consigo perguntar agora."]


async def test_typing_nothing_into_a_personal_field_is_refused_not_passed_as_the_persons_words(tmp_path):
    session = FormSession()
    llm = LLM('{"action":"type","id":1,"text":""}', DONE)
    await run(make(llm, tmp_path, session, None, steps=12), task="acesse meu instagram")
    assert session.typed == [] and "texto vazio" in llm.prompts[1]


# --- the box of the code is not in the snapshot (floating label, covered by its own label): the page is still recognised and the code still typed ---
from chakmati.features.browser.agent import code_page  # noqa: E402

NO_BOX_PAGE = Snapshot(CODE_PAGE.url, "Instagram", CODE_PAGE.text,
                       [{"id": 1, "tag": "input", "type": "checkbox", "label": "Trust this device"}, {"id": 2, "tag": "div", "type": "", "label": "Continue"}])


class SelfFindingSession(FormSession):
    """A session that can find the box of the code in the page itself (as the real browser does)."""
    def __init__(self):
        super().__init__()
        self.codes, self.submitted = [], 0

    async def snapshot(self):
        return NO_BOX_PAGE if not self.submitted else Snapshot("https://www.instagram.com/", "Início", "Seu feed", [{"id": 1, "tag": "a", "type": "", "label": "Perfil"}])

    async def fill_code(self, code):
        self.codes.append(code)
        return True

    async def submit_code(self):
        self.submitted += 1


def test_a_code_page_is_recognised_by_what_it_says_not_by_finding_the_box():
    assert code_page(NO_BOX_PAGE) and code_field(NO_BOX_PAGE) is None
    assert not code_page(Snapshot("https://x.test/", "Artigo", "Enter the code we sent " + "palavra " * 400, []))   # a long page that merely mentions codes


async def test_a_code_the_snapshot_does_not_list_is_still_asked_and_typed_by_the_browser(tmp_path):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append((key, secret))
        return "482913"
    session, llm, frames = SelfFindingSession(), LLM('{"action":"done","answer":"entrei"}'), FrameStore(tmp_path)
    out = await run(BrowserAgent(llm, frames, lambda: session, ask=ask, max_steps=12))
    assert out == ["entrei"] and asked == [("codigo", True)]
    assert session.codes == ["482913"] and session.submitted == 1
    assert "482913" not in json.dumps(llm.prompts) + json.dumps([f["note"] for f in frames.list(JOB)])


async def test_without_any_way_to_type_the_code_it_says_so_instead_of_reporting_done(tmp_path):
    class Blind(FormSession):
        async def snapshot(self): return NO_BOX_PAGE
    async def ask(job_id, key, question, secret): return "1"
    out = await run(make(LLM('{"action":"done","answer":"entrei"}'), tmp_path, Blind(), ask, steps=12))
    assert out == ["O site pediu um código de verificação, mas não achei onde digitá-lo. Digite o código direto na janela do navegador."]


FLOATING = """<html><body style="margin:0;background:#fff">
<div style="position:absolute;left:20px;top:20px;width:300px;height:60px;border:1px solid #888">
  <span style="position:absolute;left:8px;top:4px;font-size:12px;pointer-events:auto">Code</span>
  <input id="c" style="position:absolute;left:0;top:0;width:300px;height:60px;border:0;padding-top:22px;font-size:20px"></div>
<div id="go" role="button" style="position:absolute;left:20px;top:120px;width:300px;height:40px;background:#07f;color:#fff"
  onclick="document.title = 'sent:' + document.getElementById('c').value">Continue</div>
<div role="button" style="position:absolute;left:20px;top:180px;width:300px;height:40px" onclick="document.title='other'">Try another way</div>
</body></html>"""


@live
async def test_the_real_browser_finds_the_code_box_types_and_presses_continue(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile4"), headless=True)
    await s.start()
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body=FLOATING, content_type="text/html"))
    await s.goto("https://example.test/two_step_verification")
    assert await s.fill_code("482913") is True
    assert dark_share(await s.screenshot(), (22, 22, 318, 78)) > 0.5     # the code is painted over in the picture
    await s.submit_code()
    title = await s._page.title()
    await s.close()
    assert title == "sent:482913"          # "Continue", not "Try another way"


@live
async def test_no_box_on_the_page_says_so(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile5"), headless=True)
    await s.start()
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body="<html><body><p>Nada</p></body></html>", content_type="text/html"))
    await s.goto("https://example.test/x")
    found = await s.fill_code("1")
    await s.close()
    assert found is False


# --- any personal field that is still empty: finishing in front of it sends the model back once to ask --------------------------------------------
from chakmati.features.browser.agent import empty_personal_gate  # noqa: E402

PHONE_PAGE = Snapshot("https://x.test/checkout/contact", "Contato", "Informe seu telefone para continuar",
                      [{"id": 1, "tag": "input", "type": "tel", "label": "Telefone", "empty": True}, {"id": 2, "tag": "div", "type": "", "label": "Continuar"}])


def test_an_empty_personal_field_with_a_button_that_sends_it_is_a_gate():
    assert empty_personal_gate(PHONE_PAGE)["id"] == 1


@pytest.mark.parametrize("elements", [
    [{"id": 1, "tag": "input", "type": "tel", "label": "Telefone", "empty": False}, {"id": 2, "tag": "div", "type": "", "label": "Continuar"}],   # already filled
    [{"id": 1, "tag": "input", "type": "tel", "label": "Telefone"}, {"id": 2, "tag": "div", "type": "", "label": "Continuar"}],                     # unknown
    [{"id": 1, "tag": "input", "type": "text", "label": "Pesquisar", "empty": True}, {"id": 2, "tag": "div", "type": "", "label": "Continuar"}],   # a search box
    [{"id": 1, "tag": "input", "type": "tel", "label": "Telefone", "empty": True}],                                                                # nothing sends it
    [{"id": 1, "tag": "input", "type": "password", "label": "Senha", "empty": True}, {"id": 2, "tag": "div", "type": "", "label": "Entrar"}],     # a login has its own action
])
def test_what_is_not_a_gate(elements):
    assert empty_personal_gate(Snapshot("https://x.test/", "x", "x", elements)) is None


class GateSession(FormSession):
    def __init__(self):
        super().__init__()

    async def snapshot(self): return PHONE_PAGE


async def test_finishing_in_front_of_an_empty_personal_field_goes_back_once_to_ask(tmp_path):
    asked = []

    async def ask(job_id, key, question, secret):
        asked.append((key, secret))
        return "11 99999-0000"
    ask_phone = '{"action":"ask","key":"telefone","question":"Qual é o seu telefone?"}'
    typed = '{"action":"type","id":1,"from":"telefone","enter":false}'
    session, llm = GateSession(), LLM('{"action":"done","answer":"pronto"}', ask_phone, typed, '{"action":"done","answer":"pronto"}')
    out = await run(make(llm, tmp_path, session, ask, steps=12))
    assert out == ["pronto"] and asked == [("telefone", False)]
    assert "still asks for" in llm.prompts[1] and "Telefone" in llm.prompts[1]
    assert session.typed == [(1, "11 99999-0000", False, False)]


async def test_the_reminder_comes_once_per_page(tmp_path):
    out = await run(make(LLM('{"action":"done","answer":"pronto"}', '{"action":"done","answer":"pronto"}'), tmp_path, GateSession(), None, steps=12))
    assert out == ["pronto"]   # the second done is accepted: the task may simply not need that field


@live
async def test_the_snapshot_says_which_fields_are_empty(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile6"), headless=True)
    await s.start()
    html = '<html><body><input type="tel" aria-label="Telefone"><input type="text" aria-label="Nome" value="Ana"><button>Continuar</button></body></html>'
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body=html, content_type="text/html"))
    await s.goto("https://example.test/c")
    by = {e["label"]: e for e in (await s.snapshot()).elements}
    await s.close()
    assert by["Telefone"]["empty"] is True and by["Nome"]["empty"] is False and by["Continuar"]["empty"] is None


# --- the site turns the password box into plain text after the form was sent (Instagram does): it is still the password box -------------------------
REVEALED = Snapshot("https://www.instagram.com/", "Instagram", "Log into Instagram",
                    [{"id": 1, "tag": "input", "type": "text", "label": "Mobile number, username or email"},
                     {"id": 2, "tag": "input", "type": "text", "label": "Password", "secret": True},
                     {"id": 3, "tag": "div", "type": "", "label": "Log in"}])


class RevealedSession(FormSession):
    async def snapshot(self): return REVEALED


async def test_a_password_box_turned_into_text_still_counts_for_login_and_for_the_retry_question(tmp_path):
    asked, ask = answers_for({"outro_login": "não"})
    session = RevealedSession()
    out = await run(make(LLM(LOGIN, LOGIN), tmp_path, session, ask, steps=12))
    assert asked == ["usuario", "senha", "outro_login"]        # before: the second login was refused in silence and nobody was asked
    assert out == ["Parei: o site não aceitou o usuário e a senha. Confira os dados e peça de novo quando quiser."]
    assert len(session.typed) == 2 and session.clicks == [3]


async def test_done_is_not_believed_while_the_revealed_password_box_is_still_there(tmp_path):
    asked, ask = answers_for({"outro_login": "não"})
    out = await run(make(LLM(LOGIN, '{"action":"done","answer":"entrei"}'), tmp_path, RevealedSession(), ask, steps=12))
    assert out[0].startswith("Parei: o site não aceitou") and asked[-1] == "outro_login"


async def test_typing_nothing_is_refused_in_any_field_so_a_filled_box_is_never_wiped(tmp_path):
    filled = Snapshot("https://x.test/", "x", "x", [{"id": 1, "tag": "input", "type": "text", "label": "gregovieira"}])   # a filled box is labelled by its value

    class Filled(FormSession):
        async def snapshot(self): return filled
    session, llm = Filled(), LLM('{"action":"type","id":1,"text":""}', DONE)
    await run(make(llm, tmp_path, session, None, steps=12), task="veja a página")
    assert session.typed == [] and "texto vazio" in llm.prompts[1]


@live
async def test_the_snapshot_marks_a_secret_box_even_when_the_page_shows_its_text(page):
    await _typed(page)
    await page._page.click("#eye")
    by = {e["label"]: e for e in (await page.snapshot()).elements}
    assert by["user"]["secret"] is False
    secret = next(e for e in (await page.snapshot()).elements if e["tag"] == "input" and e["type"] == "text" and e["label"] != "user")
    assert secret["secret"] is True


# --- any site, not only the one that showed the problem: a box is a secret by what it says and how it is drawn, not by one site's markup ------------
OTHER_SITES = """<html><head><meta charset="utf-8"></head><body style="margin:0;background:#fff">
<label for="a" style="position:absolute;left:20px;top:0">Digite sua senha</label>
<input id="a" type="text" style="position:absolute;left:20px;top:20px;width:300px;height:40px;font-size:20px">
<input id="b" type="text" aria-label="PIN" style="-webkit-text-security:disc;position:absolute;left:20px;top:80px;width:300px;height:40px;font-size:20px">
<label for="c" style="position:absolute;left:20px;top:140px">Contraseña</label>
<input id="c" type="text" style="position:absolute;left:20px;top:160px;width:300px;height:40px;font-size:20px">
<input id="d" type="text" aria-label="Nome completo" style="position:absolute;left:20px;top:220px;width:300px;height:40px;font-size:20px">
<label style="position:absolute;left:20px;top:280px"><input id="e" type="checkbox"> Mostrar senha</label>
<input id="f" type="text" placeholder="Pesquisar" style="position:absolute;left:20px;top:320px;width:300px;height:40px;font-size:20px">
<a href="#x" style="position:absolute;left:20px;top:380px">Esqueci minha senha</a>
</body></html>"""


@live
async def test_a_box_is_a_secret_by_its_label_or_by_how_it_is_drawn_on_any_site(tmp_path):
    s = PlaywrightSession(str(tmp_path / "profile7"), headless=True)
    await s.start()
    await s._page.route("https://example.test/**", lambda route: route.fulfill(body=OTHER_SITES, content_type="text/html"))
    await s.goto("https://example.test/form")
    for sel, text in (("#a", "AAAA1111"), ("#b", "BBBB2222"), ("#c", "CCCC3333"), ("#d", "Maria Souza"), ("#f", "ffff")):
        await s._page.fill(sel, text)
    elements = (await s.snapshot()).elements
    marked = {e["label"]: e["secret"] for e in elements if e["tag"] == "input"}
    assert marked["PIN"] is True                                  # dots drawn by the CSS
    flags = {i: await s._page.get_attribute(i, "data-chk-secret") for i in ("#a", "#b", "#c", "#d", "#f")}
    assert flags["#a"] == "1" and flags["#b"] == "1" and flags["#c"] == "1"      # the words of the label, in Portuguese and in Spanish
    assert flags["#d"] is None and flags["#f"] is None            # a name and a search box are not
    assert await s._page.get_attribute("#e", "data-chk-secret") is None          # "show password" is a checkbox, not a password
    labels = json.dumps(elements)
    for secret in ("AAAA1111", "BBBB2222", "CCCC3333"):
        assert secret not in labels                               # and the model never reads what is in them
    shot = await s.screenshot()
    assert dark_share(shot, (22, 22, 318, 58)) > 0.9 and dark_share(shot, (22, 82, 318, 118)) > 0.9 and dark_share(shot, (22, 162, 318, 198)) > 0.9
    assert dark_share(shot, (22, 222, 318, 258)) < 0.2            # the name stays readable
    await s.close()


def test_the_password_check_is_one_function_for_every_step():
    import re
    from pathlib import Path
    source = Path(__import__("chakmati.features.browser.agent", fromlist=["x"]).__file__).read_text(encoding="utf-8")
    assert not re.search(r'e\.get\("type"\) == "password"', source)   # no step decides by type alone
