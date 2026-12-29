from __future__ import annotations

import asyncio
from types import SimpleNamespace

import EntekhabVahedBot as bot
import voice
from baleRobot import ReplyKeyboardMarkup


class FakeMessage:
    def __init__(self, text: str) -> None:
        self.text = text
        self.actions: list[object] = []
        self.chat = SimpleNamespace(type="private", id=100, send_action=self._send_action)
        self.chat_id = 100
        self.message_id = 10
        self.from_user = SimpleNamespace(id=7)
        self.sent: list[tuple[str, dict]] = []

    async def _send_action(self, action: object) -> bool:
        self.actions.append(action)
        return True

    async def reply_text(self, text: str, **kwargs):
        self.sent.append((text, kwargs))
        return SimpleNamespace(delete=self._delete_placeholder)

    async def _delete_placeholder(self) -> bool:
        return True


async def _no_replacement(*_args) -> bool:
    return False


DEEP_OPTION_TEXT = "تحلیل دقیق تر با مدل هوش مصنوعی"


def _start() -> tuple[FakeMessage, SimpleNamespace]:
    message = FakeMessage("/start")
    update = SimpleNamespace(message=message)
    context = SimpleNamespace(user_data={}, bot=SimpleNamespace(username="amoozeshbot"))
    return message, update, context


def test_private_start_shows_voice_toggle_keyboard(monkeypatch) -> None:
    monkeypatch.setattr(voice, "available", lambda: True)
    message, update, context = _start()
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    asyncio.run(bot.start_command(update, context))

    markup = message.sent[0][1]["reply_markup"]
    assert isinstance(markup, ReplyKeyboardMarkup)
    assert markup.keyboard[0][0].text == bot.VOICE_BUTTON
    assert "پاسخ صوتی" in message.sent[0][0]


def test_private_start_shows_voice_keyboard_even_without_tts_service(monkeypatch) -> None:
    """دکمه‌ی پاسخ صوتی نباید پنهان شود؛ وگرنه کاربر از وجودش باخبر نمی‌شود."""
    monkeypatch.setattr(voice, "available", lambda: False)
    message, update, context = _start()
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    asyncio.run(bot.start_command(update, context))

    markup = message.sent[0][1]["reply_markup"]
    assert isinstance(markup, ReplyKeyboardMarkup)
    assert markup.keyboard[0][0].text == bot.VOICE_BUTTON


def test_model_analysis_option_is_removed_everywhere(monkeypatch) -> None:
    """گزینه‌ی «تحلیل دقیق تر با مدل هوش مصنوعی» نباید هیچ‌جا پیشنهاد شود."""
    monkeypatch.setattr(voice, "available", lambda: True)
    message, update, context = _start()
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)

    asyncio.run(bot.start_command(update, context))

    markup = message.sent[0][1]["reply_markup"]
    buttons = [b.text for row in (markup.keyboard if markup else []) for b in row]
    assert DEEP_OPTION_TEXT not in buttons
    assert DEEP_OPTION_TEXT not in message.sent[0][0]


def test_old_deep_button_text_now_gets_regular_data_answer(monkeypatch) -> None:
    """ارسال متنِ دکمه‌ی قدیمی باید مثل هر پرسش عادی پاسخ داده بگیرد."""
    monkeypatch.setattr(voice, "available", lambda: True)
    monkeypatch.setattr(bot, "_maybe_replacement", _no_replacement)
    context = SimpleNamespace(
        user_data={}, bot=SimpleNamespace(username="amoozeshbot", id=99), args=[]
    )
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")

    analyzed: list[str] = []

    async def fake_run_deep(_store, query, provider="api", user_id=None):
        analyzed.append(query)
        return "🤖 تحلیل با مدل هوش مصنوعی\n\nپاسخ تحلیلی"

    monkeypatch.setattr(bot, "analysis_provider", lambda: "api")
    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    message = FakeMessage(DEEP_OPTION_TEXT)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    # متن دکمه‌ی قدیمی یک پرسش عادی است: تحلیل خودکار می‌شود، مسیر دیگری وجود ندارد.
    assert analyzed == [DEEP_OPTION_TEXT]
    assert "پاسخ تحلیلی" in message.sent[-1][0]
