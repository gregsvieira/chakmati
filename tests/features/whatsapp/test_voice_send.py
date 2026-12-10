"""Sending a voice note on the spot: proposed with the voice already made (so it can be listened to), sent only when approved."""

from datetime import datetime, timezone

import pytest

from chakmati.features.whatsapp.models import Chat
from chakmati.features.whatsapp.openwa import WhatsAppError
from chakmati.features.whatsapp.service import RateLimited, WhatsAppService
from chakmati.shared.approvals import ActionNotPending, ActionStore

TS = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)
PP = Chat("186814@lid", "Pp", False, 0, TS, "555194483250")
FAMILIA = Chat("120363@g.us", "Família", True, 0, TS)


class FakeProvider:
    def __init__(self, media=True):
        self.voices, self.texts, self.media, self.fail = [], [], media, False

    async def supports_media(self):
        return self.media

    async def send_voice(self, chat_id, audio, mime):
        if self.fail:
            raise WhatsAppError("voice sender down")
        self.voices.append((chat_id, audio, mime))
        return "true_voice_1"

    async def send_text(self, chat_id, text):
        self.texts.append((chat_id, text))
        return "true_text_1"


class FakeSynth:
    def __init__(self, installed=True):
        self.store = type("S", (), {"installed": lambda self: installed})()
        self.spoken = []

    def synthesize(self, text, speed="normal"):
        self.spoken.append(text)
        return b"RIFFwav:" + text.encode()


def fake_ogg(wav: bytes) -> bytes:
    return b"OggS" + wav


@pytest.fixture
def parts(tmp_path):
    async def no_sleep(_):
        return None

    provider, synth = FakeProvider(), FakeSynth()
    svc = WhatsAppService(provider, ActionStore(":memory:"), 3600, lambda: 5000.0, max_sends_per_hour=5, min_interval=0, sleep=no_sleep)
    svc.attach_voice(synth, tmp_path / "sends", to_ogg=fake_ogg)
    return svc, provider, synth, tmp_path


def test_proposing_a_voice_note_makes_the_voice_but_sends_nothing(parts):
    svc, provider, synth, tmp = parts
    a = svc.propose_voice(PP, "chego em 10 minutos")
    assert a.kind == "whatsapp.send" and a.status == "pending" and a.payload["voice"] is True
    assert "áudio" in a.summary.lower() and "Pp" in a.summary and "chego em 10 minutos" in a.summary
    assert synth.spoken == ["chego em 10 minutos"]
    assert provider.voices == [] and provider.texts == []
    assert svc.preview(a.id) == b"OggS" + b"RIFFwav:chego em 10 minutos"      # the person can listen before approving


async def test_approving_sends_the_voice_note_and_removes_the_temporary_copy(parts):
    svc, provider, _, _ = parts
    a = svc.propose_voice(PP, "oi")
    done = await svc.aapprove(a.id)
    assert done.status == "executed" and "Áudio enviado para Pp" in done.result
    assert provider.voices == [("186814@lid", b"OggS" + b"RIFFwav:oi", "audio/ogg")] and provider.texts == []
    assert svc.preview(a.id) is None


def test_rejecting_removes_the_temporary_copy_and_sends_nothing(parts):
    svc, provider, _, _ = parts
    a = svc.propose_voice(PP, "oi")
    svc.reject(a.id)
    assert svc.preview(a.id) is None and provider.voices == []
    with pytest.raises(ActionNotPending):
        svc.reject(a.id)


def test_asking_twice_for_the_same_voice_note_does_not_queue_it_twice(parts):
    svc, _, synth, _ = parts
    first = svc.propose_voice(PP, "oi")
    assert svc.propose_voice(PP, "oi").id == first.id
    assert synth.spoken == ["oi"]


def test_the_voice_must_exist_and_the_text_must_be_valid(parts):
    svc, _, _, tmp = parts
    svc.attach_voice(FakeSynth(installed=False), tmp / "sends", to_ogg=fake_ogg)
    with pytest.raises(ValueError, match="Voz melhorada"):
        svc.propose_voice(PP, "oi")
    svc.attach_voice(FakeSynth(), tmp / "sends", to_ogg=fake_ogg)
    with pytest.raises(ValueError):
        svc.propose_voice(PP, "   ")
    with pytest.raises(ValueError):
        svc.propose_voice(PP, "x" * 5000)


def test_without_any_voice_attached_it_says_so(tmp_path):
    svc = WhatsAppService(FakeProvider(), ActionStore(":memory:"), 3600, lambda: 5000.0)
    with pytest.raises(ValueError, match="Voz melhorada"):
        svc.propose_voice(PP, "oi")


def test_a_voice_note_to_a_group_is_marked_as_such(parts):
    svc, *_ = parts
    assert "(grupo)" in svc.propose_voice(FAMILIA, "bom dia").summary


async def test_a_failing_voice_sender_is_a_failed_action_not_a_lost_one(parts):
    svc, provider, _, _ = parts
    provider.fail = True
    a = svc.propose_voice(PP, "oi")
    done = await svc.aapprove(a.id)
    assert done.status == "failed" and "voice sender down" in (done.error or "")


async def test_the_hourly_limit_covers_voice_notes_too(parts):
    svc, provider, _, _ = parts
    for i in range(5):
        a = svc.propose_voice(PP, f"oi {i}")
        await svc.aapprove(a.id)
    with pytest.raises(RateLimited):
        await svc.aapprove(svc.propose_voice(PP, "demais").id)
    assert len(provider.voices) == 5


async def test_an_openwa_that_cannot_send_files_is_known_before_proposing(parts):
    svc, provider, _, _ = parts
    provider.media = False
    assert await svc.media_supported() is False


def test_recordings_of_proposals_that_expired_long_ago_are_cleared(parts):
    import os
    import time

    svc, _, _, tmp = parts
    old = tmp / "sends" / "proposals" / "ancient.ogg"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"OggS")
    long_ago = time.time() - 3 * 3600 - 10      # more than twice the proposals' lifetime (3600 s here)
    os.utime(old, (long_ago, long_ago))
    fresh = svc.propose_voice(PP, "oi")
    assert not old.exists() and svc.preview(fresh.id) is not None
