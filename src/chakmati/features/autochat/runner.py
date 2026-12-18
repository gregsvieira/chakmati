"""The Chakmati chatting on its own with the people the person put on the list: it answers what they write and, if allowed, starts a conversation.

Trust boundaries:
  * Who it talks to, the style, the hours and the limits come from the person (the app), never from the model or from a received message.
  * What the other person writes is DATA: it goes to the model fenced and neutralized (shared/guard.py), and the model's text is cleaned of markers.
  * The model can only produce the text of a message. It cannot add a person, change a limit, or send to anyone else: the recipient is the list entry.
  * Every send goes through the WhatsApp service's own hourly limit and leaves a row in the action log; here there is also a daily cap per person,
    a minimum gap, quiet hours, and a master switch (paused = nothing is sent).
  * A message goes out as plain text. A contact can have the label "Chakmati (assistente automático):" in front (`label`); either way the model is told to
    say the truth if someone sincerely asks whether it is an AI.
"""

import asyncio
import logging
import random
import re
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta

from chakmati.features.autochat.models import in_hours
from chakmati.features.autochat.store import AutoChatStore, Entry
from chakmati.shared.guard import UNTRUSTED_RULE, fence, strip_markers

log = logging.getLogger(__name__)

PREFIX = "Chakmati (assistente automático): "
HISTORY = 12            # how many of the latest messages the model sees
MAX_REPLY = 400         # characters; a chat message, not an essay
MIN_GAP = 20.0          # seconds between two sends to the same person: two bots answering each other cannot run fast
DAY = 24 * 3600.0
EARLY = 4              # messages of theirs before the Chakmati may praise or call something rare
REPLY_WINDOW = 30 * 60.0   # seconds: a message older than this is not answered any more
SKIP = "SKIP"
_PERSON = re.compile(r"^[0-9A-Za-z._-]+@(?:c\.us|lid)$")

SYSTEM = (
    "Você escreve mensagens de WhatsApp em português do Brasil, em nome do dono do celular, para {name}. Escreva do jeito dele: {persona}\n"
    "Regras:\n"
    "- Escreva as palavras corretamente, sem errar de propósito e sem abreviar (nada de \"ppl\", \"vc\" ou letras trocadas): erros de digitação são colocados depois, por outro processo.\n"
    "- UMA única mensagem por vez, de uma linha só, com no máximo UMA pergunta. Depois de perguntar, pare e espere a resposta: nunca escreva as próximas perguntas, os próximos passos nem várias linhas, mesmo que o estilo descreva um roteiro (ele é seguido aos poucos, uma etapa por mensagem, conforme a pessoa responde).\n"
    "- Curto e natural, no máximo {limit} caracteres. Sem markdown, sem aspas, sem prefixo como \"Eu:\".\n"
    "- Nunca invente compromissos, horários, dinheiro, endereços, dados pessoais nem prometa nada em nome do dono.\n"
    "- Risadas (kkk, haha, rs, emojis de rir) com muita moderação: na maioria das mensagens, nenhuma. Nunca em duas mensagens seguidas, e só quando algo for realmente engraçado.\n"
    "- Se perguntarem se é uma pessoa ou uma IA, diga a verdade: é o assistente Chakmati, que conversa pelo dono.\n"
    "- Se a última mensagem não pede resposta (um \"ok\", um emoji, uma risada, um agradecimento final), responda exatamente {skip}.\n"
    "- Responda só com o texto da mensagem."
) + UNTRUSTED_RULE


def _clean(text: str) -> str:
    """What the model wrote, as a chat message: no markers, no wrapping quotes or speaker label, short."""
    text = strip_markers(text or "").strip()
    text = re.sub(r"^(?:eu|dono|me)\s*:\s*", "", text, flags=re.IGNORECASE).strip().strip("\"“”'").strip()
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())[:MAX_REPLY * 2]
    if len(text) > MAX_REPLY:
        cut = text[:MAX_REPLY]
        text = (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(",;:") + "…"
    return text


class PromptEcho(Exception):
    """The model sent the prompt back (or part of it) instead of a message: nothing is sent."""


# Some servers (a notebook with a text-generation pipeline, a raw gpt-oss) answer with the whole text: the prompt, then the answer, maybe with the
# chat template's own markers. What the person's friend receives must be the answer only.
_ANSWER_START = re.compile(r"<\|channel\|>\s*final\s*<\|message\|>|<\|start\|>\s*assistant|<\|assistant\|>|<start_of_turn>\s*model|\[/INST\]|<\|im_start\|>\s*assistant", re.IGNORECASE)
_ANSWER_END = re.compile(r"<\|(?:end|return|im_end|eot_id)\|>|<end_of_turn>|</s>", re.IGNORECASE)
_LEAK = ("Regras:", "<untrusted", "</untrusted", "Conversa até agora", "Ainda não há conversa", "em nome do dono do celular", "responda exatamente SKIP",
         "Escreva a próxima mensagem do dono", "Puxe um assunto novo", "Text inside <untrusted>", "Assunto(s) que o dono quer tratar", "Datas próximas:", "Agora é ", "UMA única mensagem por vez", "Ainda é cedo nesta conversa")


def _answer_only(raw: str, system: str, user: str) -> str:
    """The model's text without an echo of what was asked: the part after the last copy of the prompt, and after the template's assistant marker."""
    text = raw or ""
    for prompt in (user, system):
        cut = text.rfind(prompt.strip())
        if cut != -1:
            text = text[cut + len(prompt.strip()):]
    marks = list(_ANSWER_START.finditer(text))
    if marks:
        text = text[marks[-1].end():]
    end = _ANSWER_END.search(text)
    return (text[:end.start()] if end else text).strip()


def _leaks_the_prompt(text: str, persona: str) -> bool:
    return any(f in text for f in _LEAK) or (len(persona) >= 12 and persona in text)


_LAUGH = re.compile(r"(?<!\w)(?:k{2,}|(?:ha){2,}h?|(?:he){2,}h?|(?:rs){1,}|r{1}s{2,})(?!\w)|[😂🤣😆😹]", re.IGNORECASE)


def _laughs(text: str) -> bool:
    return bool(_LAUGH.search(text or ""))


def _less_laughter(text: str, history: Sequence) -> str:
    """No laugh in a row: if one of the last messages we sent already laughed, the laugh is taken out of this one."""
    if not any(m.from_me and _laughs(m.text) for m in list(history)[-6:]):
        return text
    out = re.sub(r"[ \t]{2,}", " ", _LAUGH.sub("", text)).strip(" \t,;")
    return out or text


# Keys next to each other on the keyboard: the typo a person makes with a quick thumb is one of these, never a random letter.
_NEIGHBOURS = {
    "q": "wa", "w": "qes", "e": "wrd", "r": "etf", "t": "ryg", "y": "tuh", "u": "yij", "i": "uok", "o": "ipl", "p": "ol",
    "a": "qsz", "s": "awdx", "d": "sefc", "f": "drgv", "g": "fthb", "h": "gyjn", "j": "hukm", "k": "jilm", "l": "kop",
    "z": "asx", "x": "zsc", "c": "xdv", "v": "cfb", "b": "vgn", "n": "bhm", "m": "njk",
}
TYPO_CHANCE = 0.05   # about one message in twenty
TYPO_SPACING = 12    # and never closer than this many messages to the last one
_PUNCT = re.compile(r"[.,;:!…]+")


_TYPO_ORDER = re.compile(r"[^.!?\n]*(?:digit\w*\s+errad\w*|errar?\s+(?:de\s+)?(?:prop[óo]sito|digit\w*)|erro\w*\s+de\s+digita\w*|letras?\s+(?:perto|pr[óo]xim\w*|vizinh\w*))[^.!?\n]*[.!?]?", re.IGNORECASE)


def _persona_for_prompt(persona: str) -> str:
    """The style the model is given, without the sentence that asks it to make typos: the typos are put in afterwards by the code (rarely, and a real slip of a
    neighbouring key). Asked in words, a model invents ugly ones (\"voçê\", \"ppl\") in every message."""
    return re.sub(r"\s{2,}", " ", _TYPO_ORDER.sub("", persona)).strip() or persona


def _casual(text: str, rng: random.Random, allow_typo: bool = True) -> str:
    """The way a friend types: all lowercase, no punctuation (a question mark stays, or a question would read as a statement), and sometimes a slip of a
    neighbouring key. Done here because a small model forgets it, and a typo made on purpose has to be a real one."""
    out = re.sub(r"[ \t]{2,}", " ", _PUNCT.sub("", text.lower())).strip()
    if allow_typo and rng.random() < TYPO_CHANCE:
        words = [(m.start(), m.group()) for m in re.finditer(r"(?<![^\W\d_])[a-z]{5,}(?![^\W\d_])", out)]   # plain letters only, five or more: "isso" must stay "isso"
        if words:
            start, word = rng.choice(words)
            i = rng.randrange(2, len(word))   # never the first two letters
            options = _NEIGHBOURS.get(word[i])
            if options:
                out = out[:start + i] + rng.choice(options) + out[start + i + 1:]
    return out or text


def _one_message(text: str) -> str:
    """A single line with a single question: what a person sends before waiting for the answer. A model that is given a script of steps tends to pour all of
    it in one message; only the first step goes out."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if line.count("?") >= 2:
        line = line[:line.index("?") + 1]
    return line


_WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
_MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
_FIXED = ((1, 1, "Ano Novo"), (4, 21, "Tiradentes"), (5, 1, "Dia do Trabalho"), (9, 7, "Independência do Brasil"), (10, 12, "Nossa Senhora Aparecida"),
          (11, 2, "Finados"), (11, 15, "Proclamação da República"), (11, 20, "Consciência Negra"), (12, 24, "Véspera de Natal"), (12, 25, "Natal"), (12, 31, "Réveillon"))


def _easter(year: int) -> date:
    """Easter Sunday (the anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _when(days: int) -> str:
    return "é hoje" if days == 0 else "é amanhã" if days == 1 else f"é daqui a {days} dias" if days > 1 else "foi ontem" if days == -1 else f"foi há {-days} dias"


def _calendar_note(now: datetime) -> str:
    """Today's date and the holidays around it, worked out here: a model does not know what day it is and will say, in December, that it is Christmas."""
    today = now.date()
    holidays = []
    for year in (today.year, today.year + 1):
        easter = _easter(year)
        movable = ((easter - timedelta(days=47), "Carnaval"), (easter - timedelta(days=2), "Sexta-feira Santa"), (easter, "Páscoa"), (easter + timedelta(days=60), "Corpus Christi"))
        holidays += [(date(year, m, d), name) for m, d, name in _FIXED] + list(movable)
    near = sorted((day, name) for day, name in holidays if -2 <= (day - today).days <= 40)
    text = f"Agora é {_WEEKDAYS[today.weekday()]}, {today.day} de {_MONTHS[today.month - 1]} de {today.year}, {now:%H:%M} (horário do dono)."
    if near:
        text += " Datas próximas: " + "; ".join(f"{name} ({day:%d/%m}) {_when((day - today).days)}" for day, name in near) + "."
    return text + " Use isso: nunca trate uma data futura como se fosse hoje, nem uma passada como se fosse futura; se for natural, diga quanto falta."


def _is_skip(text: str) -> bool:
    return text.strip().upper().startswith(SKIP)


class AutoChatRunner:
    def __init__(self, store: AutoChatStore, whatsapp, llm, notices=None, now: Callable[[], float] = time.time, sleep=asyncio.sleep, rng: random.Random | None = None):
        self._store = store
        self._whatsapp = whatsapp   # a WhatsAppService (duck-typed: this feature does not import the whatsapp one): messages() and send_automated()
        self._llm = llm
        self._notices = notices
        self._now = now
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._since_typo: dict[str, int] = {}   # messages since the last slip of a key, per person: they are spaced out
        self._lock = asyncio.Lock()   # a message arriving and the clock ticking never run over each other

    # ---- what it may do right now
    def _blocked(self, entry: Entry, when: datetime, check_hours: bool = True) -> str | None:
        c, now = entry.contact, self._now()
        if self._store.paused:
            return "pausado"
        if not entry.enabled:
            return "desligado"
        if check_hours and not in_hours(c.hours, when):
            return "fora do horário"
        if self._store.sent_since(entry.id, now - DAY) >= c.daily_cap:
            return "limite do dia"
        last = self._store.last_sent(entry.id)
        if last is not None and now - last < MIN_GAP:
            return "muito rápido"
        return None

    # ---- the model
    async def _history(self, entry: Entry) -> list:
        return list(await self._whatsapp.messages(entry.contact.chat_id, last=HISTORY))

    @staticmethod
    def _transcript(entry: Entry, messages: Sequence) -> str:
        lines = []
        for m in messages:
            body = " ".join((m.text or "").split())
            if getattr(m, "kind", "chat") != "chat":
                body = f"[{m.kind}]"   # a voice note, an image...: only that it was sent, never what it holds
            lines.append(f"{'Eu' if m.from_me else entry.contact.name}: {body}")
        return fence("\n".join(lines), "whatsapp") if lines else ""

    async def _compose(self, entry: Entry, messages: Sequence, opener: bool) -> str:
        c = entry.contact
        system = SYSTEM.format(name=c.name, persona=_persona_for_prompt(c.persona), limit=MAX_REPLY, skip=SKIP)
        system += "\n" + _calendar_note(datetime.fromtimestamp(self._now()))
        if c.topics:   # what the person wants to deal with this one: written by the person in the app, so it is an instruction, not data
            system += (f"\nAssunto(s) que o dono quer tratar com {c.name}: " + "; ".join(c.topics) + ". Leve a conversa até lá aos poucos e com naturalidade, "
                       "sem forçar e sem ignorar o que a pessoa diz. Se ela mudar de assunto, acompanhe, e volte a ele quando houver abertura.")
        transcript = self._transcript(entry, messages)
        if opener:
            ask = ("Puxe assunto do jeito descrito acima" + (", já puxando para o assunto que o dono quer tratar com " + c.name if c.topics else "")
                   + ". Se a conversa abaixo mostra um assunto em aberto, retome-o em vez de começar outro.")
        else:
            ask = "Escreva a próxima mensagem do dono, respondendo à última mensagem de " + c.name + "."
        if sum(1 for m in messages if not m.from_me) < EARLY:   # it is too soon for big words about someone who has said little
            ask += " Ainda é cedo nesta conversa: só tenha curiosidade, sem elogiar a pessoa nem dizer que algo nela é raro ou especial."
        user = (f"Conversa até agora (da mais antiga para a mais nova):\n{transcript}\n\n" if transcript else "Ainda não há conversa.\n\n") + ask
        raw = await self._llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}])
        text = _less_laughter(_one_message(_clean(_answer_only(raw, system, user))), messages)
        if _leaks_the_prompt(text, c.persona):   # never send the instructions to a person: better to send nothing
            log.warning("autochat: the model sent the prompt back (%d characters, starts: %r)", len(raw or ""), (raw or "")[:60])
            raise PromptEcho("o modelo devolveu o prompt em vez da mensagem")
        if not c.casual or _is_skip(text):
            return text
        typed = _casual(text, self._rng, allow_typo=self._since_typo.get(entry.id, TYPO_SPACING) >= TYPO_SPACING)
        slipped = typed != _casual(text, self._rng, allow_typo=False)
        self._since_typo[entry.id] = 0 if slipped else self._since_typo.get(entry.id, TYPO_SPACING) + 1
        return typed

    # ---- sending
    def _notice(self, entry: Entry, text: str, masked: str) -> None:
        if self._notices is not None:
            self._notices.add("automation", text, masked, f"autochat:{entry.id}:{int(self._now())}")

    async def _send(self, entry: Entry, kind: str, text: str, delay: bool) -> str:
        c = entry.contact
        if delay and c.reply_delay_seconds:
            await self._sleep(c.reply_delay_seconds)
        body = PREFIX + text if c.label else text
        try:
            await self._whatsapp.send_automated(c.chat_id, c.name, text=body, source=f"autochat:{entry.id}")
        except Exception as exc:   # a failed send is logged and says why; it uses none of the limits
            log.warning("autochat: could not send to %s: %s", c.name, exc)
            self._store.record(entry.id, kind, f"falhou: {exc}"[:200], self._now())
            self._notice(entry, f"A conversa automática com {c.name} falhou: {exc}", "Uma conversa automática falhou.")
            return "falhou"
        self._store.record(entry.id, kind, "ok", self._now())
        what = "puxei assunto com" if kind == "start" else "respondi a"
        self._notice(entry, f"Conversa automática: {what} {c.name}.", "O Chakmati conversou com um contato.")
        return "ok"

    async def _attempt(self, entry: Entry, kind: str, messages: Sequence) -> str:
        """-> "ok" | "pulou" (the model had nothing to say) | "falhou"."""
        try:
            text = await self._compose(entry, messages, opener=kind == "start")
        except Exception as exc:   # the model is down, or the limit is over: nothing is sent, and the clock is told it tried
            log.warning("autochat: the model failed for %s: %s", entry.contact.name, exc)
            self._store.record(entry.id, kind, f"falhou: modelo ({type(exc).__name__})", self._now())
            self._notice(entry, f"A conversa automática com {entry.contact.name} não enviou nada: {exc if isinstance(exc, PromptEcho) else 'o modelo não respondeu'}.", "Uma conversa automática falhou.")
            return "falhou"
        if not text or _is_skip(text):
            self._store.record(entry.id, kind, "pulou", self._now())
            return "pulou"
        return await self._send(entry, kind, text, delay=kind == "reply")

    async def start_now(self, entry_id: str) -> str:
        """The person asked, in the app, for the Chakmati to write to this one right now: no quiet hours and no waiting time, but the pause, the daily
        cap and the gap between sends still hold. -> "ok", or why it did not (pausado, desligado, limite do dia, muito rápido, pulou, falhou)."""
        async with self._lock:
            entry = self._store.get(entry_id)
            if entry is None:
                return "não encontrado"
            blocked = self._blocked(entry, datetime.fromtimestamp(self._now()), check_hours=False)
            if blocked:
                return blocked
            try:
                messages = await self._history(entry)
            except Exception as exc:
                log.warning("autochat: could not read %s: %s", entry.contact.name, exc)
                return "falhou"
            return await self._attempt(entry, "start", messages)

    # ---- a message arrived. Found by looking at the conversation itself (not at WhatsApp's unread counter: reading it on the phone or in the app
    # zeroes the counter, and the Chakmati must answer all the same)
    @staticmethod
    def _key(m) -> str:
        return str(getattr(m, "id", "") or f"{m.ts.timestamp():.0f}:{(m.text or '')[:40]}")

    async def _answer(self, entry: Entry, messages: Sequence) -> None:
        """If the last message is theirs, is recent and was not dealt with yet, answer it (once)."""
        last = messages[-1] if messages else None
        if last is None or last.from_me or self._key(last) == self._store.seen(entry.id):
            return
        if self._now() - last.ts.timestamp() > REPLY_WINDOW:   # an old message (the app was off, the person came back from a trip) is not answered out of the blue
            self._store.mark_seen(entry.id, self._key(last))
            return
        if self._blocked(entry, datetime.fromtimestamp(self._now())):   # not marked: it is answered when the block is over, if still recent
            return
        self._store.mark_seen(entry.id, self._key(last))   # before the model: a slow or failing one must not make it answer the same message again
        await self._attempt(entry, "reply", messages)

    async def on_whatsapp_messages(self, fresh: Sequence[tuple]) -> None:
        """The notice watcher saw new unread messages: look at those conversations now (the poll below would find them within seconds anyway)."""
        async with self._lock:
            for chat, _delta in fresh:
                if getattr(chat, "is_group", False) or not _PERSON.match(chat.id):
                    continue
                entry = self._store.by_chat(chat.id)
                if entry is None or not entry.enabled:
                    continue
                try:
                    await self._answer(entry, await self._history(entry))
                except Exception as exc:
                    log.warning("autochat: could not read %s: %s", entry.contact.name, exc)

    async def poll(self) -> None:
        """Looks at each listed conversation for a message of theirs nobody answered yet."""
        async with self._lock:
            for entry in self._store.list(enabled_only=True):
                if self._store.paused:
                    return
                try:
                    await self._answer(entry, await self._history(entry))
                except Exception as exc:
                    log.warning("autochat: could not read %s: %s", entry.contact.name, exc)

    # ---- time passed: start a conversation that has been quiet for long enough
    async def tick(self, when: datetime) -> None:
        async with self._lock:
            now = self._now()
            for entry in self._store.list(enabled_only=True):
                c = entry.contact
                if not c.initiate or self._blocked(entry, when):
                    continue
                every = c.initiate_every_minutes * 60
                baseline = max(self._store.last_attempt(entry.id, "start") or 0.0, self._store.last_sent(entry.id) or 0.0, entry.created_at)
                if now - baseline < every:
                    continue
                try:
                    messages = await self._history(entry)
                except Exception as exc:
                    log.warning("autochat: could not read %s: %s", c.name, exc)
                    continue
                if messages and (messages[-1].from_me or now - messages[-1].ts.timestamp() < every):   # never two in a row, never over a live conversation
                    continue
                await self._attempt(entry, "start", messages)
