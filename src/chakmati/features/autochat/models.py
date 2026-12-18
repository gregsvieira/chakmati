"""A person the Chakmati chats with on its own: who, how to sound, and the limits it keeps.

Everything here is chosen by the person in the app (never by the model, never by a received message): who is on the list, the style, when it may
write and how much. A group is never on the list, only a one-to-one conversation."""

import re
from dataclasses import dataclass
from datetime import datetime

_PERSON = re.compile(r"^[0-9A-Za-z._-]+@(?:c\.us|lid)$")
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class ContactError(ValueError):
    pass


@dataclass(frozen=True)
class Contact:
    chat_id: str
    name: str
    persona: str                       # how to write, in the person's own words ("curto, informal, sem ponto final, brinca com futebol")
    initiate: bool = False             # may start a conversation (not only answer)
    initiate_every_minutes: int = 240  # the quiet time before it starts one
    topics: tuple[str, ...] = ()       # what the person wants to deal with this one: brought up when it starts a conversation, and steered toward in the answers
    hours: dict | None = None          # {"from": "09:00", "to": "22:00"}: outside it, it stays quiet (answers wait too)
    daily_cap: int = 20                # messages sent to this person in a day (answers and openers together)
    label: bool = False                # the message starts with "Chakmati (assistente automático):". Off by default: the text goes out as it is
    casual: bool = True                # all lowercase, no punctuation, and now and then a typo of a neighbouring key (done in code, not asked of the model)
    reply_delay_seconds: int = 4       # a pause before answering, so it does not answer in the same second


def _text(raw, field: str, low: int, high: int) -> str:
    if not isinstance(raw, str) or _CONTROL.search(raw.replace("\n", " ")) or not low <= len(raw.strip()) <= high:
        raise ContactError(f"{field} must be text with {low}-{high} characters")
    return raw.strip()


def _int(raw, field: str, low: int, high: int, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise ContactError(f"{field} must be a whole number from {low} to {high}")
    return raw


def _bool(raw, field: str, default: bool) -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ContactError(f"{field} must be true or false")
    return raw


def _hours(raw) -> dict | None:
    if raw is None:
        return None   # no quiet hours unless the person sets some
    if not isinstance(raw, dict) or not _CLOCK.match(str(raw.get("from", ""))) or not _CLOCK.match(str(raw.get("to", ""))):
        raise ContactError('hours must look like {"from": "09:00", "to": "22:00"}')
    return {"from": raw["from"], "to": raw["to"]}


def parse_contact(raw: dict) -> Contact:
    if not isinstance(raw, dict):
        raise ContactError("a contact must be an object")
    chat_id = raw.get("chat_id")
    if not isinstance(chat_id, str) or not _PERSON.match(chat_id):
        raise ContactError("chat_id must be a person (…@c.us or …@lid): groups are never on the list")
    topics = raw.get("topics") or []
    if not isinstance(topics, list) or len(topics) > 5:
        raise ContactError("topics must be a list of up to 5 short texts")
    return Contact(
        chat_id=chat_id,
        name=_text(raw.get("name"), "name", 1, 80),
        persona=_text(raw.get("persona"), "persona", 1, 1500),
        initiate=_bool(raw.get("initiate"), "initiate", False),
        initiate_every_minutes=_int(raw.get("initiate_every_minutes"), "initiate_every_minutes", 30, 1440, 240),
        topics=tuple(_text(t, "each topic", 1, 200) for t in topics),
        hours=_hours(raw.get("hours")),
        daily_cap=_int(raw.get("daily_cap"), "daily_cap", 1, 60, 20),
        label=_bool(raw.get("label"), "label", False),
        casual=_bool(raw.get("casual"), "casual", True),
        reply_delay_seconds=_int(raw.get("reply_delay_seconds"), "reply_delay_seconds", 0, 15, 4),
    )


def contact_body(c: Contact) -> dict:
    return {"chat_id": c.chat_id, "name": c.name, "persona": c.persona, "initiate": c.initiate, "initiate_every_minutes": c.initiate_every_minutes,
            "topics": list(c.topics), "hours": c.hours, "daily_cap": c.daily_cap, "label": c.label, "casual": c.casual, "reply_delay_seconds": c.reply_delay_seconds}


def in_hours(hours: dict | None, when: datetime) -> bool:
    if not hours:
        return True
    start, end = hours["from"], hours["to"]
    now = f"{when:%H:%M}"
    return start <= now < end if start <= end else (now >= start or now < end)   # "22:00"-"06:00" crosses midnight
