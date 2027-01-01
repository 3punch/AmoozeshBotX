from __future__ import annotations

import json
from typing import Any

import httpx
from baleRobot import AsyncBaleClient, InlineKeyboardMarkup, Update, User

from amoozesh_bot.bale import (
    BaleApplication,
    BaleBot,
    BaleContext,
    MessageWrapper,
    UpdateWrapper,
)


def raw_update(text: str = "/start") -> Update:
    return Update.from_dict(
        {
            "update_id": 41,
            "message": {
                "message_id": 9,
                "date": 1_700_000_000,
                "chat": {"id": 100, "type": "private"},
                "from": {"id": 7, "first_name": "کاربر"},
                "text": text,
            },
        }
    )


class FakeClient:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        self.updates: list[Update] = []

    async def get_me(self) -> User:
        return User(id=99, username="amoozesh_bale", first_name="آزمون")

    async def send_message(self, chat_id: Any, text: str, **kwargs: Any) -> Any:
        self.sent.append({"chat_id": chat_id, "text": text, **kwargs})
        return raw_update(text).message

    async def edit_message_text(
        self, chat_id: Any, message_id: int, text: str, **kwargs: Any
    ) -> Any:
        self.sent.append(
            {"edit": True, "chat_id": chat_id, "message_id": message_id, "text": text, **kwargs}
        )
        return True

    async def delete_message(self, chat_id: Any, message_id: int, **kwargs: Any) -> bool:
        self.sent.append({"delete": True, "chat_id": chat_id, "message_id": message_id})
        return True

    async def send_chat_action(self, chat_id: Any, action: Any, **kwargs: Any) -> bool:
        self.sent.append({"action": action, "chat_id": chat_id})
        return True

    async def answer_callback_query(self, callback_query_id: str, **kwargs: Any) -> bool:
        self.sent.append({"callback": callback_query_id, **kwargs})
        return True

    async def get_updates(self, **kwargs: Any) -> list[Update]:
        return self.updates

    async def aclose(self) -> None:
        self.closed = True


def test_update_wrapper_preserves_bale_fields_and_message_helpers() -> None:
    client = FakeClient()
    bot = BaleBot(client)  # type: ignore[arg-type]
    update = UpdateWrapper(raw_update("سلام"), bot)

    assert update.update_id == 41
    assert update.message is not None
    assert update.message.chat_id == 100
    assert update.message.from_user.id == 7
    assert update.message.chat is not None and update.message.chat.type == "private"
    assert update.message.date.year == 2023

    import asyncio

    asyncio.run(update.message.reply_text("پاسخ", reply_markup=InlineKeyboardMarkup.quick([])))
    assert client.sent[0]["chat_id"] == 100
    assert client.sent[0]["reply_to_message_id"] == 9


def test_application_dispatches_updates_and_closes_client(monkeypatch) -> None:
    client = FakeClient()
    client.updates = [raw_update("سلام")]
    seen: list[str] = []

    monkeypatch.setattr("amoozesh_bot.bale.AsyncBaleClient", lambda token: client)

    async def handler(update: UpdateWrapper, context: BaleContext) -> None:
        seen.append(update.message.text if update.message else "")
        assert context.bot.username == "amoozesh_bale"
        # متوقف کردن حلقه بعد از اولین آپدیت، بدون شبکه یا خواب.
        app.stop_running()

    app = BaleApplication("token", handler=handler)
    app.run_polling()

    assert seen == ["سلام"]
    assert client.closed is True
    assert app.client is None


def test_polling_continues_until_explicit_stop(monkeypatch) -> None:
    client = FakeClient()
    client.updates = [raw_update("سلام")]
    seen: list[str] = []
    monkeypatch.setattr("amoozesh_bot.bale.AsyncBaleClient", lambda token: client)

    async def handler(update: UpdateWrapper, context: BaleContext) -> None:
        seen.append(update.message.text if update.message else "")
        if len(seen) == 3:
            app.stop_running()

    app = BaleApplication("token", handler=handler)
    app.run_polling()

    assert seen == ["سلام", "سلام", "سلام"]
    assert app.stop_requested is True


def test_polling_survives_api_and_unexpected_errors(monkeypatch) -> None:
    from baleRobot.errors import APIError

    class FlakyClient(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        async def get_updates(self, **kwargs: Any) -> list[Update]:
            self.calls += 1
            if self.calls == 1:
                raise APIError("another instance is polling", error_code=409)
            if self.calls == 2:
                raise RuntimeError("unexpected")
            return [raw_update("سلام")]

    client = FlakyClient()
    seen: list[str] = []
    monkeypatch.setattr("amoozesh_bot.bale.AsyncBaleClient", lambda token: client)

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("amoozesh_bot.bale.asyncio.sleep", no_sleep)

    async def handler(update: UpdateWrapper, context: BaleContext) -> None:
        seen.append(update.message.text if update.message else "")
        app.stop_running()

    app = BaleApplication("token", handler=handler)
    app.run_polling()

    assert client.calls == 3
    assert seen == ["سلام"]
    assert client.closed is True


def test_callback_wrapper_answers_and_edits(monkeypatch) -> None:
    client = FakeClient()
    bot = BaleBot(client)  # type: ignore[arg-type]
    raw = raw_update("پاسخ قبلی")
    callback = Update.from_dict(
        {
            "update_id": 42,
            "callback_query": {
                "id": "cb-1",
                "from": {"id": 7},
                "message": raw.message.to_dict(),
                "data": "deep:abc",
            },
        }
    ).callback_query
    assert callback is not None

    from amoozesh_bot.bale import CallbackQueryWrapper

    wrapped = CallbackQueryWrapper(callback, bot)

    import asyncio

    asyncio.run(wrapped.answer())
    asyncio.run(wrapped.edit_message_text("جدید"))
    assert client.sent[0]["callback"] == "cb-1"
    assert client.sent[1]["text"] == "جدید"


async def test_real_bale_client_serializes_reply_keyboard() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/getMe"):
            result = {"id": 99, "is_bot": True, "username": "amoozesh_bale"}
        else:
            result = {
                "message_id": 10,
                "date": 1_700_000_000,
                "chat": {"id": 100, "type": "private"},
                "text": "ok",
            }
        return httpx.Response(200, json={"ok": True, "result": result})

    client = AsyncBaleClient("token", transport=httpx.MockTransport(handler))
    bot = await BaleBot(client).initialize()
    raw_message = raw_update("سلام").message
    assert raw_message is not None
    message = MessageWrapper(raw_message, bot)
    markup = InlineKeyboardMarkup.quick([[("تحلیل", "deep:abc")]])
    await message.reply_text("پاسخ", reply_markup=markup)
    await client.aclose()

    assert len(requests) == 2
    payload = json.loads(requests[1].content)
    assert payload["chat_id"] == 100
    assert payload["reply_to_message_id"] == 9
    assert payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "deep:abc"


def test_balebot_send_voice_and_audio_use_client_methods() -> None:
    """ویس باید با sendVoice و فایل صوتی با sendAudio فرستاده شود."""

    class MediaClient(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.voice_calls: list[dict[str, Any]] = []
            self.audio_calls: list[dict[str, Any]] = []

        async def send_voice(self, chat_id: Any, voice: Any, **kwargs: Any) -> Any:
            self.voice_calls.append({"chat_id": chat_id, "voice": voice, **kwargs})
            return raw_update("ویس").message

        async def send_audio(self, chat_id: Any, audio: Any, **kwargs: Any) -> Any:
            self.audio_calls.append({"chat_id": chat_id, "audio": audio, **kwargs})
            return raw_update("صوت").message

    import asyncio

    client = MediaClient()
    bot = BaleBot(client)  # type: ignore[arg-type]
    message = MessageWrapper(raw_update("سلام").message, bot)

    asyncio.run(message.send_voice(b"ogg-bytes"))
    asyncio.run(message.send_audio(b"mp3-bytes"))

    assert client.voice_calls[0]["chat_id"] == 100
    assert client.voice_calls[0]["reply_to_message_id"] == 9
    assert client.voice_calls[0]["voice"].content == b"ogg-bytes"
    assert client.voice_calls[0]["voice"].content_type == "audio/ogg"
    assert client.voice_calls[0]["voice"].filename == "voice.opus"
    assert client.audio_calls[0]["audio"].content == b"mp3-bytes"
    assert client.audio_calls[0]["audio"].content_type == "audio/mpeg"


def test_balebot_set_message_reaction_sends_emoji_payload() -> None:
    """واکنش باید مستقیم متد setMessageReaction را با فرمت تایپ‌دار صدا بزند."""

    class ReactionClient(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[dict[str, Any]] = []

        async def _request(self, method: str, **params: Any) -> Any:
            self.calls.append({"method": method, **params})
            return True

    import asyncio

    client = ReactionClient()
    bot = BaleBot(client)  # type: ignore[arg-type]

    result = asyncio.run(bot.set_message_reaction(100, 9, ["🤣"]))

    assert result is True
    assert client.calls == [
        {
            "method": "setMessageReaction",
            "chat_id": 100,
            "message_id": 9,
            "reaction": [{"type": "emoji", "emoji": "🤣"}],
        }
    ]


def test_bot_react_uses_balebot_reaction_method() -> None:
    """_react_to_message باید متد واقعی BaleBot را پیدا و صدا بزند."""
    import asyncio

    import EntekhabVahedBot as bot_module

    class ReactionClient(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[dict[str, Any]] = []

        async def _request(self, method: str, **params: Any) -> Any:
            self.calls.append({"method": method, **params})
            return True

    bot_client = ReactionClient()
    bale_bot = BaleBot(bot_client)  # type: ignore[arg-type]
    message = MessageWrapper(raw_update("استاد تهرانیان چطوره؟").message, bale_bot)

    asyncio.run(bot_module._react_to_message(message, bale_bot, "🤣"))

    assert bot_client.calls == [
        {
            "method": "setMessageReaction",
            "chat_id": 100,
            "message_id": 9,
            "reaction": [{"type": "emoji", "emoji": "🤣"}],
        }
    ]


def test_reaction_falls_back_to_plain_string_payload() -> None:
    """اگر بله شکل تایپ‌دار را رد کند، شکل رشته‌ای امتحان می‌شود."""

    class PickyClient(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[dict[str, Any]] = []

        async def _request(self, method: str, **params: Any) -> Any:
            self.calls.append({"method": method, **params})
            if isinstance(params.get("reaction"), list) and isinstance(
                (params["reaction"] or [None])[0], dict
            ):
                raise ValueError("REACTION_INVALID")
            return True

    import asyncio

    client = PickyClient()
    bot = BaleBot(client)  # type: ignore[arg-type]

    assert asyncio.run(bot.set_message_reaction(100, 9, ["👍"])) is True
    assert [call["reaction"] for call in client.calls] == [
        [{"type": "emoji", "emoji": "👍"}],
        ["👍"],
    ]


def test_reaction_errors_are_propagated_when_every_shape_fails() -> None:
    """اگر همه‌ی شکل‌ها رد شوند، خطا بالا می‌رود تا در لاگ دلیل دیده شود."""

    class BrokenClient(FakeClient):
        async def _request(self, method: str, **params: Any) -> Any:
            raise ValueError("REACTION_FORBIDDEN")

    import asyncio

    import pytest

    bot = BaleBot(BrokenClient())  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="REACTION_FORBIDDEN"):
        asyncio.run(bot.set_message_reaction(100, 9, ["👍"]))


def test_voice_command_toggles_voice_reply(monkeypatch) -> None:
    """دستور /voice همان کلید منو را روشن/خاموش می‌کند."""
    import asyncio
    from types import SimpleNamespace

    import EntekhabVahedBot as bot_module

    monkeypatch.setattr(bot_module.voice, "available", lambda: True)
    monkeypatch.setattr(bot_module, "quick_action_keyboard", lambda _type=None: None)

    context = SimpleNamespace(user_data={}, args=[], bot=SimpleNamespace(id=1, username="b"))
    message = SimpleNamespace(text="/voice", chat=SimpleNamespace(type="private", id=5), sent=[])

    async def reply_text(text, **kwargs):
        message.sent.append(text)
        return SimpleNamespace(delete=None)

    message.reply_text = reply_text
    update = SimpleNamespace(message=message)

    asyncio.run(bot_module.voice_command(update, context))
    assert context.user_data[bot_module.VOICE_KEY] is True
    assert "روشن شد" in message.sent[-1]

    asyncio.run(bot_module.voice_command(update, context))
    assert context.user_data[bot_module.VOICE_KEY] is False
    assert "خاموش شد" in message.sent[-1]
