from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import EntekhabVahedBot as bot


class _Placeholder:
    def __init__(self, text: str) -> None:
        self.text = text

    async def edit_text(self, text: str) -> None:
        self.text = text


class _Message:
    def __init__(self, text: str) -> None:
        self.text = text
        self.sent: list[str] = []
        self.placeholders: list[_Placeholder] = []
        self.from_user = SimpleNamespace(id=7)

    async def reply_text(self, text: str, **kwargs: Any) -> _Placeholder:
        self.sent.append(text)
        placeholder = _Placeholder(text)
        self.placeholders.append(placeholder)
        return placeholder


def test_default_regular_message_is_sent_to_deep_analysis(monkeypatch) -> None:
    monkeypatch.setattr(bot, "MODEL_ONLY", True)
    monkeypatch.setattr(bot, "DEEP_ENABLED", True)
    calls: list[tuple[str, str | None]] = []

    async def fake_deep(_update, _context, kind, question_override=None):
        calls.append((kind, question_override))

    monkeypatch.setattr(bot, "_deep_command_inner", fake_deep)
    message = _Message("یک پرسش عادی")
    context = SimpleNamespace(bot=SimpleNamespace(username="amoozeshbot"), user_data={}, args=[])

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert calls == [("deep", "یک پرسش عادی")]


def test_default_message_executes_model_analysis(monkeypatch) -> None:
    monkeypatch.setattr(bot, "MODEL_ONLY", True)
    monkeypatch.setattr(bot, "DEEP_ENABLED", True)
    monkeypatch.setattr(bot, "MODEL_READY", True)
    calls: list[tuple[str, str]] = []

    def fake_analyze(store, query, provider):
        calls.append((query, provider))
        return {
            "ok": True,
            "text": "نتیجه‌ی تحلیل مدل",
            "provider": provider,
            "reason": "ok",
            "elapsed": 0.1,
            "meta": {},
        }

    monkeypatch.setattr(bot, "_analyze_serialized", fake_analyze)
    message = _Message("یک پرسش عادی")
    context = SimpleNamespace(bot=SimpleNamespace(username="amoozeshbot"), user_data={}, args=[])

    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), context))

    assert calls == [("یک پرسش عادی", "deep")]
    assert message.placeholders[-1].text.startswith(bot.DEEP_BUTTON)
    assert "نتیجه‌ی تحلیل مدل" in message.placeholders[-1].text


def test_model_only_unavailable_does_not_send_fast_answer(monkeypatch) -> None:
    monkeypatch.setattr(bot, "MODEL_ONLY", True)
    monkeypatch.setattr(bot, "MODEL_READY", False)

    def fast_answer_must_not_be_used(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("fast answer fallback was used")

    monkeypatch.setattr(bot.fallback, "answer", fast_answer_must_not_be_used)
    message = _Message("/deep یک پرسش")
    context = SimpleNamespace(args=["یک", "پرسش"])

    asyncio.run(bot._deep_command_inner(SimpleNamespace(message=message), context, "deep"))

    assert len(message.sent) == 1
    assert "در دسترس نیست" in message.sent[0]


def test_model_only_result_does_not_append_fast_data(monkeypatch) -> None:
    monkeypatch.setattr(bot, "MODEL_ONLY", True)

    def fast_answer_must_not_be_used(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("fast answer fallback was used")

    monkeypatch.setattr(bot.fallback, "answer", fast_answer_must_not_be_used)
    text = bot.compose_deep_text(
        None,
        "یک پرسش",
        {"ok": True, "text": "نتیجه‌ی تحلیل مدل", "provider": "local"},
    )

    assert text.startswith(bot.DEEP_BUTTON)
    assert "نتیجه‌ی تحلیل مدل" in text
    assert "داده‌ی پایه" not in text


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
