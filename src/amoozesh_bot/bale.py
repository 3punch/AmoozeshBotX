"""لایه‌ی باریک بله برای ربات آموزش.

``baleRobot`` اشیای API را به‌صورت داده‌کلاس می‌دهد؛ منطق ربات ما کمی از
سبک کتابخانه‌ی قدیمی استفاده می‌کند. این ماژول فقط همان پل کوچک را می‌سازد:
پیام‌های دریافتی را به اشیای قابل استفاده در هندلرها تبدیل می‌کند و polling را
با ``AsyncBaleClient`` اجرا می‌کند. هیچ وابستگی به پیام‌رسان دیگر در این لایه
نیست.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from baleRobot import AsyncBaleClient, ChatAction
from baleRobot.errors import BaleError, NetworkError, ServerError, TooManyRequests
from baleRobot.types.input import InputFile
from baleRobot.types.keyboards import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from baleRobot.types.messages import Message as BaleMessage
from baleRobot.types.updates import Update as BaleUpdate
from baleRobot.types.users import Chat as BaleChat

log = logging.getLogger("amoozeshbot.bale")


def _as_datetime(value: Any) -> Any:
    """تاریخ عددی بله را به ``datetime`` تبدیل می‌کند (برای تشخیص صف کهنه)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return value
    return value


class BaleBot:
    """رپر ناهمگام کلاینت بله با مشخصات بازوی جاری."""

    def __init__(self, client: AsyncBaleClient) -> None:
        self.client = client
        self._me: Any = None

    async def initialize(self) -> BaleBot:
        self._me = await self.client.get_me()
        return self

    @property
    def id(self) -> int:
        return int(getattr(self._me, "id", 0) or 0)

    @property
    def username(self) -> str | None:
        return getattr(self._me, "username", None)

    @property
    def first_name(self) -> str:
        return getattr(self._me, "first_name", "") or ""

    async def get_updates(self, **kwargs: Any) -> list[BaleUpdate]:
        return await self.client.get_updates(**kwargs)

    async def send_message(
        self,
        chat_id: str | int,
        text: str,
        *,
        reply_markup: Any = None,
        reply_to_message_id: int | None = None,
        **kwargs: Any,
    ) -> MessageWrapper:
        raw = await self.client.send_message(
            chat_id,
            text,
            reply_markup=reply_markup,
            reply_to_message_id=reply_to_message_id,
            **kwargs,
        )
        return MessageWrapper(raw, self)

    async def edit_message_text(
        self,
        chat_id: str | int,
        message_id: int,
        text: str,
        *,
        reply_markup: Any = None,
        **kwargs: Any,
    ) -> Any:
        raw = await self.client.edit_message_text(
            chat_id,
            message_id,
            text,
            reply_markup=reply_markup,
            **kwargs,
        )
        if isinstance(raw, BaleMessage):
            return MessageWrapper(raw, self)
        return raw

    async def delete_message(self, chat_id: str | int, message_id: int, **kwargs: Any) -> bool:
        return await self.client.delete_message(chat_id, message_id, **kwargs)

    async def send_chat_action(self, chat_id: str | int, action: Any, **kwargs: Any) -> bool:
        return await self.client.send_chat_action(chat_id, action, **kwargs)

    async def answer_callback_query(self, callback_query_id: str, **kwargs: Any) -> bool:
        return await self.client.answer_callback_query(callback_query_id, **kwargs)

    async def send_voice(
        self,
        chat_id: str | int,
        voice: bytes,
        *,
        reply_to_message_id: int | None = None,
        **kwargs: Any,
    ) -> MessageWrapper:
        """ارسال پیام صوتی OGG/Opus (متد ``sendVoice``)."""
        raw = await self.client.send_voice(
            chat_id,
            InputFile(voice, filename="voice.opus", content_type="audio/ogg"),
            reply_to_message_id=reply_to_message_id,
            **kwargs,
        )
        return MessageWrapper(raw, self)

    async def send_audio(
        self,
        chat_id: str | int,
        audio: bytes,
        *,
        reply_to_message_id: int | None = None,
        **kwargs: Any,
    ) -> MessageWrapper:
        """ارسال فایل صوتی MP3 (متد ``sendAudio``)."""
        raw = await self.client.send_audio(
            chat_id,
            InputFile(audio, filename="voice.mp3", content_type="audio/mpeg"),
            reply_to_message_id=reply_to_message_id,
            **kwargs,
        )
        return MessageWrapper(raw, self)

    async def set_message_reaction(
        self,
        chat_id: str | int,
        message_id: int,
        reaction: list[Any],
        **kwargs: Any,
    ) -> bool:
        """واکنش به پیام (متد ``setMessageReaction``).

        ``baleRobot`` این متد را ندارد؛ مستقیم از کلاینت زیرین صدا می‌زنیم.
        هر عضو ``reaction`` می‌تواند رشته‌ی ایموجی یا دیکشنری آماده‌ی
        ``{"type": "emoji", "emoji": ...}`` باشد.

        بله در نسخه‌های مختلف، شکل آرگومان ``reaction`` را متفاوت می‌پذیرد
        (فهرست دیکشنری یا فهرست رشته). هر دو شکل امتحان می‌شود تا واکنش در
        نسخه‌های قدیمی‌تر و جدیدتر ثبت شود؛ خطای آخر به بالا داده می‌شود.
        """
        emojis = [item["emoji"] if isinstance(item, dict) else item for item in reaction]
        shapes: list[Any] = [
            [{"type": "emoji", "emoji": emoji} for emoji in emojis],
            list(emojis),
            # برخی نسخه‌ها فقط یک آبجکت تکی می‌پذیرند.
            {"type": "emoji", "emoji": emojis[0]} if len(emojis) == 1 else None,
        ]
        shapes = [shape for shape in shapes if shape is not None]
        last_error: Exception | None = None
        for items in shapes:
            try:
                result = await self.client._request(
                    "setMessageReaction",
                    chat_id=chat_id,
                    message_id=message_id,
                    reaction=items,
                    **kwargs,
                )
            except Exception as exc:  # شکل رد شد؛ شکل بعدی را امتحان می‌کنیم
                last_error = exc
                continue
            return bool(result)
        if last_error is None:  # pragma: no cover - shapes همیشه پر است
            return False
        raise last_error

    async def aclose(self) -> None:
        await self.client.aclose()


class ChatWrapper:
    """گفتگوی دریافتی با متد ارسال اکشن."""

    def __init__(self, raw: BaleChat, bot: BaleBot) -> None:
        self._raw = raw
        self._bot = bot

    @property
    def id(self) -> int:
        return int(getattr(self._raw, "id", 0) or 0)

    @property
    def type(self) -> str:
        return getattr(self._raw, "type", "") or ""

    async def send_action(self, action: Any) -> bool:
        return await self._bot.send_chat_action(self.id, action)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class MessageWrapper:
    """پیام بله با متدهای ارسال/ویرایش/حذف مورد نیاز هندلرها."""

    def __init__(self, raw: BaleMessage, bot: BaleBot) -> None:
        self._raw = raw
        self._bot = bot

    @property
    def message_id(self) -> int:
        return int(getattr(self._raw, "message_id", 0) or 0)

    @property
    def chat_id(self) -> int | str | None:
        value = getattr(self._raw, "chat_id", None)
        if isinstance(value, (str, int)):
            return value
        chat = getattr(self._raw, "chat", None)
        chat_id = getattr(chat, "id", None) if chat is not None else None
        return chat_id if isinstance(chat_id, (str, int)) else None

    @property
    def chat(self) -> ChatWrapper | None:
        raw_chat = getattr(self._raw, "chat", None)
        return ChatWrapper(raw_chat, self._bot) if raw_chat is not None else None

    @property
    def from_user(self) -> Any:
        return getattr(self._raw, "from_user", None)

    @property
    def text(self) -> str | None:
        return getattr(self._raw, "text", None)

    @property
    def date(self) -> Any:
        return _as_datetime(getattr(self._raw, "date", None))

    @property
    def reply_to_message(self) -> MessageWrapper | None:
        raw = getattr(self._raw, "reply_to_message", None)
        return MessageWrapper(raw, self._bot) if raw is not None else None

    @property
    def is_command(self) -> bool:
        return bool(getattr(self._raw, "is_command", False))

    @property
    def command(self) -> str | None:
        return getattr(self._raw, "command", None)

    @property
    def args(self) -> list[str]:
        return list(getattr(self._raw, "args", []) or [])

    @property
    def content_type(self) -> str | None:
        return getattr(self._raw, "content_type", None)

    async def reply_text(self, text: str, **kwargs: Any) -> MessageWrapper:
        if self.chat_id is None:
            raise ValueError("پیام بدون شناسه‌ی گفتگو است")
        return await self._bot.send_message(
            self.chat_id,
            text,
            reply_to_message_id=self.message_id or None,
            **kwargs,
        )

    async def edit_text(self, text: str, **kwargs: Any) -> Any:
        if self.chat_id is None:
            raise ValueError("پیام بدون شناسه‌ی گفتگو است")
        return await self._bot.edit_message_text(self.chat_id, self.message_id, text, **kwargs)

    async def delete(self) -> bool:
        if self.chat_id is None:
            return False
        return await self._bot.delete_message(self.chat_id, self.message_id)

    async def send_voice(self, voice: bytes, **kwargs: Any) -> MessageWrapper:
        """ارسال ویس در پاسخ به همین پیام."""
        if self.chat_id is None:
            raise ValueError("پیام بدون شناسه‌ی گفتگو است")
        return await self._bot.send_voice(
            self.chat_id,
            voice,
            reply_to_message_id=self.message_id or None,
            **kwargs,
        )

    async def send_audio(self, audio: bytes, **kwargs: Any) -> MessageWrapper:
        """ارسال فایل صوتی در پاسخ به همین پیام."""
        if self.chat_id is None:
            raise ValueError("پیام بدون شناسه‌ی گفتگو است")
        return await self._bot.send_audio(
            self.chat_id,
            audio,
            reply_to_message_id=self.message_id or None,
            **kwargs,
        )

    async def send_action(self, action: Any) -> bool:
        if self.chat_id is None:
            return False
        return await self._bot.send_chat_action(self.chat_id, action)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class CallbackQueryWrapper:
    """کلیک روی دکمه‌ی inline بله."""

    def __init__(self, raw: Any, bot: BaleBot) -> None:
        self._raw = raw
        self._bot = bot

    @property
    def id(self) -> str:
        return str(getattr(self._raw, "id", "") or "")

    @property
    def from_user(self) -> Any:
        return getattr(self._raw, "from_user", None)

    @property
    def data(self) -> str | None:
        return getattr(self._raw, "data", None)

    @property
    def message(self) -> MessageWrapper | None:
        raw = getattr(self._raw, "message", None)
        return MessageWrapper(raw, self._bot) if raw is not None else None

    async def answer(self, **kwargs: Any) -> bool:
        return await self._bot.answer_callback_query(self.id, **kwargs)

    async def edit_message_text(self, text: str, **kwargs: Any) -> Any:
        message = self.message
        if message is None:
            raise ValueError("کلیک به پیامی متصل نیست")
        return await message.edit_text(text, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class UpdateWrapper:
    """آپدیت بله با دسترسی یکنواخت به پیام و کال‌بک."""

    def __init__(self, raw: BaleUpdate, bot: BaleBot) -> None:
        self._raw = raw
        self._bot = bot
        self.update_id = int(getattr(raw, "update_id", 0) or 0)
        message = getattr(raw, "message", None)
        edited = getattr(raw, "edited_message", None)
        callback = getattr(raw, "callback_query", None)
        self.message = MessageWrapper(message, bot) if message is not None else None
        self.edited_message = MessageWrapper(edited, bot) if edited is not None else None
        self.callback_query = CallbackQueryWrapper(callback, bot) if callback is not None else None

    @property
    def effective_message(self) -> MessageWrapper | None:
        return (
            self.message
            or self.edited_message
            or (self.callback_query.message if self.callback_query is not None else None)
        )

    @property
    def effective_user(self) -> Any:
        if self.message is not None and self.message.from_user is not None:
            return self.message.from_user
        if self.edited_message is not None and self.edited_message.from_user is not None:
            return self.edited_message.from_user
        if self.callback_query is not None:
            return self.callback_query.from_user
        return getattr(self._raw, "effective_user", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class BaleContext:
    """-context هندلر؛ ``user_data`` بین آپدیت‌های همان کاربر باقی می‌ماند."""

    def __init__(
        self,
        bot: BaleBot,
        update: UpdateWrapper | None = None,
        user_data: dict[str, Any] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.bot = bot
        self.user_data = user_data if user_data is not None else {}
        self.error = error
        message = update.effective_message if update is not None else None
        self.args = list(message.args) if message is not None else []


class BaleApplication:
    """اجرا و polling بله با lifecycle مشابه برنامه‌ی قبلی ربات.

    ``run_polling`` همگام است تا اسکریپت اجرایی و supervisor موجود بدون تغییر
    بزرگ کار کنند؛ داخل آن یک event loop ناهمگام برای کلاینت بله ساخته می‌شود.
    """

    def __init__(
        self,
        token: str,
        *,
        handler: UpdateHandler,
        error_handler: ErrorHandler | None = None,
        on_startup: StartupHandler | None = None,
        poll_timeout: int = 30,
        poll_limit: int = 100,
    ) -> None:
        self.token = token
        self.handler = handler
        self.error_handler = error_handler
        self.on_startup = on_startup
        self.poll_timeout = poll_timeout
        self.poll_limit = poll_limit
        self.client: AsyncBaleClient | None = None
        self.bot: BaleBot | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._user_data: dict[str, dict[str, Any]] = {}
        self._stop_event: asyncio.Event | None = None
        self._running = False
        # تمایز بین توقف عمدی و پایان غیرمنتظره‌ی polling برای restart خودکار.
        self.stop_requested = False

    def create_task(self, coroutine: Awaitable[Any]) -> asyncio.Task[Any]:
        """یک کار پس‌زمینه در event loop جاری می‌سازد."""
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def stop_running(self) -> None:
        self.stop_requested = True
        self._running = False
        if self._stop_event is not None:
            self._stop_event.set()

    def _user_key(self, update: UpdateWrapper) -> str:
        user = update.effective_user
        if user is not None and getattr(user, "id", None) is not None:
            return f"user:{user.id}"
        message = update.effective_message
        if message is not None and message.chat_id is not None:
            return f"chat:{message.chat_id}"
        return f"update:{update.update_id}"

    async def _dispatch(self, raw_update: BaleUpdate) -> None:
        if self.bot is None:
            return
        update = UpdateWrapper(raw_update, self.bot)
        context = BaleContext(
            self.bot,
            update,
            self._user_data.setdefault(self._user_key(update), {}),
        )
        try:
            await self.handler(update, context)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # خطای هندلر نباید polling را متوقف کند
            log.exception("خطا در هندلر آپدیت بله %s", update.update_id)
            if self.error_handler is not None:
                context.error = exc
                try:
                    await self.error_handler(update, context)
                except Exception:
                    log.exception("خطای هندلر خطا هم ناموفق بود")
            else:
                await self._send_error_fallback(update)

    async def _send_error_fallback(self, update: UpdateWrapper) -> None:
        message = update.effective_message
        if message is None:
            return
        try:
            await message.reply_text("متأسفم، خطایی رخ داد. لطفاً دوباره تلاش کنید.")
        except Exception:
            log.exception("ارسال پاسخ خطا ناموفق بود")

    async def _connect(self) -> None:
        self.client = AsyncBaleClient(self.token)
        self.bot = await BaleBot(self.client).initialize()

    async def _close(self) -> None:
        current = asyncio.current_task()
        tasks = [task for task in self._tasks if task is not current and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        if self.client is not None:
            try:
                await self.client.aclose()
            except Exception:
                log.debug("بستن کلاینت بله با خطا همراه بود", exc_info=True)
        self.client = None
        self.bot = None

    async def _run_polling(self, drop_pending_updates: bool) -> None:
        self.stop_requested = False
        self._stop_event = asyncio.Event()
        self._running = True
        try:
            await self._connect()
            if self.on_startup is not None:
                await self.on_startup(self)

            offset: int | None = None
            if drop_pending_updates and self.client is not None:
                pending = await self.client.get_updates(offset=-1, limit=1, timeout=0)
                if pending:
                    offset = pending[-1].update_id + 1

            while self._running and not self._stop_event.is_set():
                if self.client is None:
                    break
                try:
                    updates = await self.client.get_updates(
                        offset=offset, limit=self.poll_limit, timeout=self.poll_timeout
                    )
                except TooManyRequests as exc:
                    log.warning("سقف نرخ بله؛ %s ثانیه صبر می‌کنیم", exc.retry_after or 3)
                    await asyncio.sleep(exc.retry_after or 3)
                    continue
                except (NetworkError, ServerError) as exc:
                    log.warning("خطای شبکه/سرور بله: %s؛ دوباره تلاش می‌شود", exc)
                    await asyncio.sleep(3)
                    continue
                except BaleError as exc:
                    # مثلاً ۴۰۹ (نمونه‌ی دیگر هنوز polling می‌کند) یا ۴۰۱ موقت؛
                    # حلقه نباید بمیرد، چند ثانیه بعد دوباره تلاش می‌کند.
                    log.warning("خطای API بله در polling: %s؛ ۵ ثانیه بعد دوباره تلاش می‌شود", exc)
                    await asyncio.sleep(5)
                    continue
                except Exception as exc:
                    log.exception("خطای پیش‌بینی‌نشده در polling بله: %s", exc)
                    await asyncio.sleep(5)
                    continue

                for raw_update in updates:
                    offset = raw_update.update_id + 1
                    if not self._running or self._stop_event.is_set():
                        break
                    await self._dispatch(raw_update)
        finally:
            self._running = False
            await self._close()

    async def run_polling_async(self, *, drop_pending_updates: bool = False) -> None:
        """نسخه‌ی ناهمگام polling برای استفاده در برنامه‌های دیگر."""
        await self._run_polling(drop_pending_updates)

    def run_polling(self, *, drop_pending_updates: bool = False) -> None:
        """polling همگام؛ هر تلاش یک client و event loop تازه می‌سازد."""
        asyncio.run(self._run_polling(drop_pending_updates))


# نوع‌های هندلر پس از تعریف کلاس‌ها؛ با future annotations در بدنه‌ی کلاس هم
# قابل مراجعه هستند.
UpdateHandler = Callable[[UpdateWrapper, BaleContext], Awaitable[None]]
ErrorHandler = Callable[[UpdateWrapper | None, BaleContext], Awaitable[None]]
StartupHandler = Callable[[BaleApplication], Awaitable[None]]


__all__ = [
    "BaleApplication",
    "BaleBot",
    "BaleContext",
    "CallbackQueryWrapper",
    "ChatAction",
    "ChatWrapper",
    "InlineKeyboardButton",
    "InlineKeyboardMarkup",
    "KeyboardButton",
    "MessageWrapper",
    "ReplyKeyboardMarkup",
    "UpdateWrapper",
]
