from __future__ import annotations

import asyncio
from types import SimpleNamespace

import EntekhabVahedBot as bot
import voice


class _Chat:
    def __init__(self) -> None:
        self.actions: list[object] = []

    async def send_action(self, action: object) -> bool:
        self.actions.append(action)
        return True


class _VoiceMessage:
    def __init__(self) -> None:
        self.chat = _Chat()
        self.voices: list[bytes] = []
        self.audios: list[bytes] = []

    async def send_voice(self, audio: bytes) -> None:
        self.voices.append(audio)

    async def send_audio(self, audio: bytes) -> None:
        self.audios.append(audio)


def test_clean_for_speech_removes_emoji_and_separators() -> None:
    text = (
        "🤖 تحلیل با مدل هوش مصنوعی\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "• نتیجه: غلامیان بهتر است 😀\n"
        "https://example.com\n"
    )
    spoken = voice.clean_for_speech(text)
    assert "غلامیان بهتر است" in spoken
    assert "😀" not in spoken
    assert "━" not in spoken
    assert "https://" not in spoken


def test_clean_for_speech_caps_length() -> None:
    spoken = voice.clean_for_speech("کلمه " * 500)
    assert len(spoken) <= voice.VOICE_MAX_CHARS + 1  # + «…»


def test_maybe_send_voice_does_nothing_when_off() -> None:
    message = _VoiceMessage()
    context = SimpleNamespace(user_data={})
    asyncio.run(bot._maybe_send_voice(message, context, "متن پاسخ"))
    assert message.voices == []
    assert message.audios == []


def test_maybe_send_voice_sends_voice_when_on(monkeypatch) -> None:
    async def fake_synthesize(text: str):
        return b"ogg-bytes", "voice"

    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    message = _VoiceMessage()
    context = SimpleNamespace(user_data={bot.VOICE_KEY: True})
    asyncio.run(bot._maybe_send_voice(message, context, "متن پاسخ"))

    assert message.voices == [b"ogg-bytes"]
    assert message.audios == []


def test_maybe_send_voice_falls_back_to_audio(monkeypatch) -> None:
    async def fake_synthesize(text: str):
        return b"mp3-bytes", "audio"

    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    message = _VoiceMessage()
    context = SimpleNamespace(user_data={bot.VOICE_KEY: True})
    asyncio.run(bot._maybe_send_voice(message, context, "متن پاسخ"))

    assert message.voices == []
    assert message.audios == [b"mp3-bytes"]


def test_maybe_send_voice_silently_ignores_synthesis_failure(monkeypatch) -> None:
    async def broken_synthesize(text: str):
        raise RuntimeError("edge-tts down")

    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", broken_synthesize)

    message = _VoiceMessage()
    context = SimpleNamespace(user_data={bot.VOICE_KEY: True})
    asyncio.run(bot._maybe_send_voice(message, context, "متن پاسخ"))

    assert message.voices == [] and message.audios == []


def test_voice_button_toggles_setting(monkeypatch) -> None:
    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: None)

    from tests.test_menu_ui import FakeMessage, _no_replacement

    context = SimpleNamespace(
        user_data={}, bot=SimpleNamespace(username="amoozeshbot", id=99), args=[]
    )
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    message = FakeMessage(bot.VOICE_BUTTON)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))
    assert context.user_data[bot.VOICE_KEY] is True
    assert "روشن شد" in message.sent[0][0]

    message = FakeMessage(bot.VOICE_BUTTON)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))
    assert context.user_data[bot.VOICE_KEY] is False
    assert "خاموش شد" in message.sent[0][0]


def test_voice_button_without_service_warns(monkeypatch) -> None:
    monkeypatch.setattr(voice, "available", lambda: False)

    from tests.test_menu_ui import FakeMessage, _no_replacement

    context = SimpleNamespace(
        user_data={}, bot=SimpleNamespace(username="amoozeshbot", id=99), args=[]
    )
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    message = FakeMessage(bot.VOICE_BUTTON)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert context.user_data[bot.VOICE_KEY] is True
    assert "آماده نیست" in message.sent[0][0]


def test_rejected_voice_falls_back_to_audio_file(monkeypatch) -> None:
    """اگر بله پیام صوتی را نپذیرد، همان صدا به‌صورت فایل صوتی می‌رود."""

    async def fake_synthesize(text: str):
        return b"ogg-bytes", "voice", b"mp3-bytes"

    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    class _StrictMessage(_VoiceMessage):
        async def send_voice(self, audio: bytes) -> None:
            raise bot.BadRequest("voice too large")

    message = _StrictMessage()
    context = SimpleNamespace(user_data={bot.VOICE_KEY: True})
    asyncio.run(bot._maybe_send_voice(message, context, "متن پاسخ"))

    assert message.audios == [b"mp3-bytes"]
