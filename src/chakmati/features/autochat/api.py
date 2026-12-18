"""HTTP routes of the conversations the Chakmati has on its own. Writes come from the app's own window (ui_only): the model and received messages cannot add anyone."""

import asyncio
import time
import unicodedata

from fastapi import APIRouter, Depends, HTTPException

from chakmati.features.autochat.models import ContactError, contact_body, parse_contact
from chakmati.features.autochat.store import AutoChatStore
from chakmati.shared.http import ui_only

MAX_CONTACTS = 10


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)).strip()


def entry_json(e, store: AutoChatStore) -> dict:
    return {"id": e.id, "enabled": e.enabled, **contact_body(e.contact), "last_sent_at": store.last_sent(e.id)}


def router(store: AutoChatStore | None, whatsapp=None, runner=None) -> APIRouter:
    router = APIRouter()

    def need() -> AutoChatStore:
        if store is None:
            raise HTTPException(status_code=503, detail="autochat is disabled (set CHAKMATI_AUTOCHAT=1, with WhatsApp on)")
        return store

    @router.get("/autochat")
    async def overview():
        s = need()
        return {"paused": s.paused, "contacts": [entry_json(e, s) for e in await asyncio.to_thread(s.list)]}

    async def resolve(body: dict) -> dict:
        """The list entry names a person by `chat_id`, or by `name` (matched against the WhatsApp chats: exactly one person, never a group)."""
        if body.get("chat_id") or whatsapp is None or not isinstance(body.get("name"), str):
            return body
        wanted = _plain(body["name"])
        found = [c for c in await whatsapp.chats(limit=500) if not c.is_group and _plain(c.name) == wanted]
        if len(found) != 1:
            raise HTTPException(status_code=422, detail=f"preciso de exatamente uma conversa com o nome “{body['name']}”: achei {len(found)}. Use chat_id.")
        return {**body, "chat_id": found[0].id, "name": found[0].name}

    @router.post("/autochat/contacts", dependencies=[Depends(ui_only)])
    async def add(body: dict):
        s = need()
        try:
            contact = parse_contact(await resolve(body))
        except ContactError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        if len(s.list()) >= MAX_CONTACTS:
            raise HTTPException(status_code=409, detail=f"limite de {MAX_CONTACTS} pessoas atingido")
        if s.by_chat(contact.chat_id) is not None:
            raise HTTPException(status_code=409, detail="essa pessoa já está na lista")
        return entry_json(s.add(contact, time.time()), s)

    @router.patch("/autochat/contacts/{entry_id}", dependencies=[Depends(ui_only)])
    async def change(entry_id: str, body: dict):
        """Changes the style and the choices of a person already on the list (never who it is: chat_id stays)."""
        s = need()
        entry = s.get(entry_id)
        if entry is None:
            raise HTTPException(status_code=404)
        try:
            contact = parse_contact({**contact_body(entry.contact), **{k: v for k, v in body.items() if k not in ("chat_id", "name")}})
        except ContactError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return entry_json(s.update(entry_id, contact), s)

    @router.post("/autochat/contacts/{entry_id}/enable", dependencies=[Depends(ui_only)])
    async def enable(entry_id: str):
        if not need().set_enabled(entry_id, True):
            raise HTTPException(status_code=404)
        return {"ok": True}

    @router.post("/autochat/contacts/{entry_id}/disable", dependencies=[Depends(ui_only)])
    async def disable(entry_id: str):
        if not need().set_enabled(entry_id, False):
            raise HTTPException(status_code=404)
        return {"ok": True}

    @router.delete("/autochat/contacts/{entry_id}", dependencies=[Depends(ui_only)])
    async def remove(entry_id: str):
        if not need().delete(entry_id):
            raise HTTPException(status_code=404)
        return {"ok": True}

    @router.get("/autochat/contacts/{entry_id}/log")
    async def log(entry_id: str):
        s = need()
        if s.get(entry_id) is None:
            raise HTTPException(status_code=404)
        return s.recent(entry_id)

    @router.post("/autochat/contacts/{entry_id}/start", dependencies=[Depends(ui_only)])
    async def start(entry_id: str):
        """Write to this person right now (no quiet hours, no waiting time)."""
        if need().get(entry_id) is None or runner is None:
            raise HTTPException(status_code=404)
        outcome = await runner.start_now(entry_id)
        return {"ok": outcome == "ok", "outcome": outcome}

    @router.post("/autochat/pause", dependencies=[Depends(ui_only)])
    async def pause():
        need().set_paused(True)
        return {"paused": True}

    @router.post("/autochat/resume", dependencies=[Depends(ui_only)])
    async def resume():
        need().set_paused(False)
        return {"paused": False}

    return router
