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
        "تحلیل دقیق تر با مدل هوش مصنوعی\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "• نتیجه: غلامیان بهتر است 😀\n"
        "https://example.com\n"
    )
    spoken = voice.clean_for_speech(text)
    assert "غلامیان بهتر است" in spoken
    assert "😀" not in spoken
    assert "━" not in spoken
    assert "https://" not in spoken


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


def test_voice_button_toggles_setting(monkeypatch) -> None:
    monkeypatch.setattr(bot, "MODEL_READY", True)
    monkeypatch.setattr(bot, "MODEL_SUMMARY", False)
    monkeypatch.setattr(bot, "DEEP_ENABLED", True)
    monkeypatch.setattr(voice, "available", lambda: True)

    from tests.test_menu_ui import FakeMessage, _no_replacement

    context = SimpleNamespace(
        user_data={}, bot=SimpleNamespace(username="amoozeshbot", id=99), args=[]
    )
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    message = FakeMessage(bot.VOICE_BUTTON)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))
    assert context.user_data[bot.VOICE_KEY] is True

    message = FakeMessage(bot.VOICE_BUTTON)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))
    assert context.user_data[bot.VOICE_KEY] is False
