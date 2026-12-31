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


def test_regular_message_is_analyzed_automatically(monkeypatch) -> None:
    """هر پیام عادی خودکار با مدل تحلیل می‌شود؛ هیچ دکمه/گزینه‌ای در کار نیست."""
    analyzed: list[tuple[str, str]] = []

    async def fake_run_deep(_store, query, provider="api", user_id=None):
        analyzed.append((query, provider))
        return "🤖 تحلیل با مدل هوش مصنوعی\n\nغلامیان کم‌ریسک‌تر است."

    monkeypatch.setattr(bot, "analysis_provider", lambda: "api")
    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    message = _Message("یک پرسش عادی")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert analyzed == [("یک پرسش عادی", "api")]
    assert "غلامیان کم‌ریسک‌تر است" in message.sent[-1]
    # هیچ دکمه‌ی inline (تحلیل/API/لغو) زیر پاسخ نمی‌آید.
    assert message.markups[-1] is not None  # فقط منوی پایین چت (کلید ویس)
    assert not hasattr(message.markups[-1], "inline_keyboard")


def test_analysis_uses_cloud_api_when_key_is_configured(monkeypatch) -> None:
    monkeypatch.setattr(bot.api_llm, "enabled", lambda: True)
    monkeypatch.setattr(bot.llm, "server_reachable", lambda **_kwargs: False)
    assert bot.analysis_provider() == "api"


def test_analysis_falls_back_to_local_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "AI_ANALYSIS", True)
    monkeypatch.setattr(bot.api_llm, "enabled", lambda: False)
    monkeypatch.setattr(bot.llm, "server_reachable", lambda **_kwargs: True)
    monkeypatch.setattr(bot.llm, "model_is_available", lambda **_kwargs: True)

    assert bot.analysis_provider() == "local"


def test_analysis_can_be_disabled_for_debugging(monkeypatch) -> None:
    monkeypatch.setattr(bot, "AI_ANALYSIS", False)
    monkeypatch.setattr(bot.api_llm, "enabled", lambda: True)

    assert bot.analysis_provider() is None


def test_quick_answer_is_not_sent_when_no_model_is_available(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")

    def run_deep_must_not_run(*_args, **_kwargs):
        raise AssertionError("run_deep must not be called without a model")

    monkeypatch.setattr(bot, "run_deep", run_deep_must_not_run)
    message = _Message("استاد ابوالقاسمی")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert message.sent[-1] == bot.MODEL_UNAVAILABLE_MESSAGE
    assert "🎯 پاسخ داده" not in message.sent[-1]


def test_unknown_question_shows_warning_when_model_gives_nothing(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: "api")
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: None)

    async def fake_run_deep(*_args, **_kwargs):
        return "⚠️ تحلیل با مدل ممکن نشد."

    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    message = _Message("سیب زمینی چند؟")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    assert message.sent[-1].startswith("⚠️")


def test_professor_question_reacts_to_the_message(monkeypatch) -> None:
    """واکنش باید از مسیر واقعی بازو ثبت شود (پیام، نه آبجکت Update)."""
    monkeypatch.setattr(bot, "analysis_provider", lambda: "api")

    async def fake_run_deep(*_args, **_kwargs):
        return "🤖 تحلیل با مدل هوش مصنوعی\n\nپاسخ"

    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    monkeypatch.setattr(bot.reactions, "reaction_for_query", lambda *_args: "👍")

    reactions_sent: list[tuple[int, int, list[str]]] = []

    class _ReactionBot(SimpleNamespace):
        async def set_message_reaction(self, chat_id, message_id, reaction, **_kwargs):
            reactions_sent.append((chat_id, message_id, reaction))
            return True

    context = _context()
    context.bot = _ReactionBot(username="amoozeshbot", id=99)
    message = _Message("استاد غلامیان")
    message.message_id = 555
    message.chat_id = 100

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert reactions_sent == [(100, 555, ["👍"])]


def test_voice_reply_sent_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")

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
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")

    def synthesize_must_not_run(*_args, **_kwargs):
        raise AssertionError("voice must not be synthesized when toggle is off")

    monkeypatch.setattr(voice, "synthesize", synthesize_must_not_run)
    context = _context()
    context.user_data[bot.VOICE_KEY] = False
    message = _Message("استاد غلامیان")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert message.voices == [] and message.audios == []


def test_private_answer_carries_voice_keyboard(monkeypatch) -> None:
    """منوی «🔊 پاسخ صوتی» همراه هر پاسخ خصوصی می‌آید تا دیده شود."""
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)
    monkeypatch.setattr(bot.fallback, "answer", lambda _store, _q: "🎯 پاسخ داده")
    message = _Message("استاد غلامیان")

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))

    markup = message.markups[-1]
    assert markup.keyboard[0][0].text == bot.VOICE_BUTTON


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
