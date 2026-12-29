from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import EntekhabVahedBot as bot
import voice


class _Placeholder:
    def __init__(self, text: str) -> None:
        self.text = text

    async def edit_text(self, text: str) -> None:
        self.text = text

    async def delete(self) -> bool:
        return True


class _Message:
    def __init__(self, text: str) -> None:
        self.text = text
        self.sent: list[str] = []
        self.markups: list[Any] = []
        self.placeholders: list[_Placeholder] = []
        self.from_user = SimpleNamespace(id=7)
        self.voices: list[bytes] = []
        self.audios: list[bytes] = []
        self.actions: list[Any] = []

    async def reply_text(self, text: str, **kwargs: Any) -> _Placeholder:
        self.sent.append(text)
        self.markups.append(kwargs.get("reply_markup"))
        placeholder = _Placeholder(text)
        self.placeholders.append(placeholder)
        return placeholder

    async def send_voice(self, audio: bytes) -> None:
        self.voices.append(audio)

    async def send_audio(self, audio: bytes) -> None:
        self.audios.append(audio)

    @property
    def chat(self) -> SimpleNamespace:
        return SimpleNamespace(type="private", id=100, send_action=self._send_action)

    async def _send_action(self, action: Any) -> bool:
        self.actions.append(action)
        return True


def _context() -> SimpleNamespace:
    return SimpleNamespace(
        bot=SimpleNamespace(username="amoozeshbot", id=99), user_data={}, args=[]
    )


def test_regular_message_gets_fast_data_answer(monkeypatch) -> None:
    """پیش‌فرض: هر پرسش عادی بلافاصله از داده پاسخ می‌گیرد؛ بدون تحلیل مدل."""
    calls: list[str] = []

    def fake_answer(_store, query: str) -> str:
        calls.append(query)
        return "🎯 نتیجه: غلامیان انتخاب کم‌ریسک‌تری است."

    monkeypatch.setattr(bot.fallback, "answer", fake_answer)
    message = _Message("یک پرسش عادی")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert calls == ["یک پرسش عادی"]
    assert "نتیجه: غلامیان" in message.sent[-1]
    assert "تحلیل دقیق تر با مدل هوش مصنوعی" not in message.sent[-1]


def test_data_answer_offers_api_button_when_key_is_set(monkeypatch) -> None:
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    monkeypatch.setattr(bot, "can_offer_api", lambda: True)
    message = _Message("غلامیان یا تهرانیان؟")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    markup = message.markups[-1]
    assert markup is not None
    button = markup.inline_keyboard[0][0]
    assert button.text == bot.API_BUTTON
    assert button.callback_data.startswith("api:")
    assert len(button.callback_data) < 64


def test_data_answer_without_api_key_has_no_button(monkeypatch) -> None:
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    monkeypatch.setattr(bot, "can_offer_api", lambda: False)
    message = _Message("استاد ابوالقاسمی")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert message.markups[-1] is None


def test_unknown_question_shows_greeting_without_button(monkeypatch) -> None:
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: None)
    message = _Message("سیب زمینی چند؟")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert message.markups[-1] is None
    assert message.sent[-1].startswith("سلام")


def test_voice_reply_sent_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    monkeypatch.setattr(bot, "can_offer_api", lambda: False)

    async def fake_synthesize(_text: str):
        return b"ogg-bytes", "voice"

    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    context = _context()
    context.user_data[bot.VOICE_KEY] = True
    message = _Message("استاد غلامیان")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert message.voices == [b"ogg-bytes"]
    assert message.audios == []


def test_voice_reply_not_sent_when_disabled(monkeypatch) -> None:
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    monkeypatch.setattr(bot, "can_offer_api", lambda: False)

    def synthesize_must_not_run(*_args, **_kwargs):
        raise AssertionError("voice must not be synthesized when toggle is off")

    monkeypatch.setattr(voice, "synthesize", synthesize_must_not_run)
    context = _context()
    context.user_data[bot.VOICE_KEY] = False
    message = _Message("استاد غلامیان")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert message.voices == [] and message.audios == []


def test_polling_restarts_after_unexpected_clean_exit(monkeypatch) -> None:
    class FakeApplication:
        def __init__(self) -> None:
            self.stop_requested = False
            self.calls = 0

        def run_polling(self, **kwargs: Any) -> None:
            self.calls += 1
            if self.calls == 1:
                # پایان غیرمنتظره و بدون درخواست توقف: باید restart شود.
                return
            if self.calls == 2:
                raise RuntimeError("network down")
            self.stop_requested = True

    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    app = FakeApplication()

    bot._run_polling_with_retries(app)

    assert app.calls == 3
    assert app.stop_requested is True


def test_retry_loop_does_not_stop_after_backoff_schedule(monkeypatch) -> None:
    class FakeApplication:
        def __init__(self) -> None:
            self.stop_requested = False
            self.calls = 0

        def run_polling(self, **kwargs: Any) -> None:
            self.calls += 1
            if self.calls <= len(bot.POLL_RETRY_DELAYS) + 2:
                raise RuntimeError("network down")
            self.stop_requested = True

    monkeypatch.setattr(bot.time, "sleep", lambda _seconds: None)
    app = FakeApplication()

    bot._run_polling_with_retries(app)

    assert app.calls == len(bot.POLL_RETRY_DELAYS) + 3
    assert app.stop_requested is True


def test_intentional_stop_is_not_retried(monkeypatch) -> None:
    class FakeApplication:
        def __init__(self) -> None:
            self.stop_requested = True
            self.calls = 0

        def run_polling(self, **kwargs: Any) -> None:
            self.calls += 1
            raise RuntimeError("connection failed during shutdown")

    def sleep_must_not_be_called(_seconds: float) -> None:
        raise AssertionError("an intentional stop must not be retried")

    monkeypatch.setattr(bot.time, "sleep", sleep_must_not_be_called)
    app = FakeApplication()

    bot._run_polling_with_retries(app)

    assert app.calls == 1
