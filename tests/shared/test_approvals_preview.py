"""The "Ouvir" of a proposal that has a voice note: any approval service can have one, not only the automations."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from chakmati.shared.approvals_api import router

UI = {"X-LiteAgent-UI": "1"}


class Service:
    def __init__(self, owned, audio=None, has_preview=True):
        self._owned, self._audio = owned, audio
        if has_preview:
            self.preview = lambda action_id: self._audio if action_id in self._owned else None

    def owns(self, action_id):
        return action_id in self._owned


def client(*services):
    app = FastAPI()
    app.include_router(router(lambda: list(services)))
    return TestClient(app)


def test_the_preview_comes_from_the_service_that_owns_the_action():
    c = client(Service({"a"}, None), Service({"b"}, b"OggSwa"))
    r = c.get("/actions/b/preview", headers=UI)
    assert r.status_code == 200 and r.content == b"OggSwa" and r.headers["content-type"] == "audio/ogg"
    assert r.headers["cache-control"] == "no-store"


def test_an_action_with_no_voice_note_is_a_404():
    c = client(Service({"a"}, None))
    assert c.get("/actions/a/preview", headers=UI).status_code == 404
    assert c.get("/actions/zzz/preview", headers=UI).status_code == 404


def test_a_service_with_no_preview_at_all_is_skipped():
    c = client(Service({"a"}, has_preview=False), Service({"b"}, b"OggS"))
    assert c.get("/actions/a/preview", headers=UI).status_code == 404
    assert c.get("/actions/b/preview", headers=UI).status_code == 200


def test_only_the_user_interface_may_listen():
    assert client(Service({"b"}, b"OggS")).get("/actions/b/preview").status_code == 403
