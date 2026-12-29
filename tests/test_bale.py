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
