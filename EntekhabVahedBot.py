"""
ربات دستیار انتخاب واحد — دو حالت پاسخ.

۱) حالت سریع legacy (فقط با MODEL_ONLY=0): پاسخ از داده ساخته می‌شود.
۲) حالت پیش‌فرض تحلیل دقیق تر با مدل هوش مصنوعی: کاربر با هر پرسش عادی (یا با /deep)
   از مدل محلی هوش مصنوعی می‌خواهد متن کامل نظرها را بخواند و خودش تحلیل کند.

هیچ API key ای لازم نیست؛ مدل با Ollama روی همان ماشین اجرا می‌شود.

اجرا:
    ollama serve                     # فقط برای حالت مدل
    # مدل محلی را با MODEL_NAME نصب و تنظیم کنید.
    BALE_BOT_TOKEN=... python EntekhabVahedBot.py
"""

import asyncio
import io
import logging
import os
import secrets
import sys
import threading
import time
from pathlib import Path

import api_llm
import deep
import fallback
import llm
import reactions
import voice
from prompts import FALLBACK_MESSAGE, GREETING, build_messages
from retrieval import DataStore

# برای اجرای مستقیم اسکریپت بدون نصب package، src هم در path قرار می‌گیرد.

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from baleRobot import (  # noqa: E402
    BadRequest,
    BaleError,
    ChatAction,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from amoozesh_bot.bale import (  # noqa: E402
    BaleApplication,
    BaleContext,
)
from amoozesh_bot.bale import UpdateWrapper as Update  # noqa: E402

# خروجی UTF-8 بدون از دست رفتن بافر (مهم در ویندوز و لاگ‌های Actions)
try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
except (AttributeError, ValueError):  # pragma: no cover
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)

BALE_BOT_TOKEN = os.getenv("BALE_BOT_TOKEN")
MAX_MESSAGE_LEN = 4000
# چند دقیقه ربات بماند؛ صفر = اجرا تا وقتی متوقف شود (مفید برای اجرای دستی/محلی)
RUN_DURATION_MINUTES = float(os.getenv("RUN_DURATION_MINUTES", "0") or 0)
# آیا جمع‌بندی زبانی مدل خودکار به همه‌ی پاسخ‌ها ضمیمه شود؟
# این تنظیم فقط در مسیر legacy با MODEL_ONLY=0 کاربرد دارد.
# "0" = پاسخ فوری از داده‌های قطعی، بدون صدا زدن مدل.
# "1" = یک جمع‌بندی کوتاه مدل هم اضافه می‌شود (روی CPU کند است).
MODEL_SUMMARY = os.getenv("MODEL_SUMMARY", "0") == "1"
# پیش‌فرض: هر پرسش عادی با مدل هوش مصنوعی تحلیل می‌شود. برای مسیر قدیمیِ
# پاسخ سریع، MODEL_ONLY=0 تنظیم کنید.
MODEL_ONLY = os.getenv("MODEL_ONLY", "1") == "1"
# فعال بودن مسیر تحلیل مدل (در پیش‌فرض برای همه‌ی پرسش‌های عادی استفاده می‌شود)
DEEP_ENABLED = os.getenv("DEEP_MODE", "1") == "1"
# آیا مدل واقعاً در دسترس است؟ (در on_startup بررسی می‌شود)
MODEL_READY = False
# پیام‌هایی که در زمان خاموشی ربات در صف بله مانده‌اند دور ریخته نمی‌شوند
# (drop_pending_updates=False)؛ ربات تازه‌بالاآمده آن‌ها را می‌گیرد و پاسخ می‌دهد.
# فقط پیام خیلی قدیمی (که کاربر دیگر منتظر پاسخش نیست) با متن جایگزین جواب می‌گیرد.
DROP_PENDING = os.getenv("DROP_PENDING_UPDATES", "0") == "1"
REPLACEMENT_TEXT = os.getenv(
    "REPLACEMENT_TEXT",
    "📬 پیامت رسید!\n"
    "🔄 ربات همین لحظه تازه راه‌اندازی شد و پیام‌های صف را تازه می‌گیرد.\n"
    "🔁 لطفاً پرسش را یک بار دیگر بفرست تا همان موقع جواب بدهم.",
)
REPLACEMENT_AFTER_SECONDS = int(os.getenv("REPLACEMENT_AFTER_SECONDS", "600") or 600)
PENDING_BASELINE: int | None = None  # آخرین update_id دیده‌شده پیش از شروع polling
BASELINE_PENDING_THRESHOLD = int(os.getenv("BASELINE_PENDING_THRESHOLD", "20") or 20)

DEEP_BUTTON = "تحلیل دقیق تر با مدل هوش مصنوعی"
UNCENSORED_MENU_BUTTON = DEEP_BUTTON
UNCENSORED_CANCEL_BUTTON = "✖️ لغو"
UNCENSORED_WAIT_KEY = "uncensored_question_started_at"
UNCENSORED_WAIT_TTL = 10 * 60
VOICE_BUTTON = "🔊 پاسخ صوتی"
VOICE_KEY = "voice_reply_enabled"
API_BUTTON = "⚡ تحلیل با API"
PENDING_TTL = 30 * 60  # دکمه‌ی هر پاسخ نیم ساعت معتبر است
PENDING_MAX = 400  # سقف دکمه‌های فعال (جلوگیری از رشد حافظه)
PENDING: dict[str, dict] = {}  # توکن کوتاه ⇒ {query, user, ts}


def remember_query(query: str, user_id: int | None = None) -> str:
    """پرسش را برای دکمه‌ی تحلیل مدل نگه می‌دارد و یک توکن کوتاه برمی‌گرداند."""
    now = time.time()
    for token, entry in list(PENDING.items()):
        if now - entry["ts"] > PENDING_TTL:
            PENDING.pop(token, None)
    while len(PENDING) >= PENDING_MAX:
        PENDING.pop(next(iter(PENDING)))
    token = secrets.token_hex(4)
    PENDING[token] = {"query": query, "user": user_id, "ts": now}
    return token


def recall_query(token: str, user_id: int | None = None) -> dict | None:
    """توکن را فقط برای مالک پرسش یک‌بار مصرف می‌کند.

    کلیک‌کننده‌ی دیگری نباید بتواند پرسش مالک را با دکمه‌ی او مصرف کند؛
    تلاش نامعتبر، توکن معتبر مالک را هم نمی‌سوزاند.
    """
    entry = PENDING.get(token)
    if entry is None:
        return None
    if time.time() - entry["ts"] > PENDING_TTL:
        PENDING.pop(token, None)
        return None
    owner_id = entry.get("user")
    if owner_id is not None and owner_id != user_id:
        return None
    return PENDING.pop(token)


logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("amoozeshbot")

STORE = DataStore(".")
for _line in STORE.log:
    log.info(_line)


def _hard_cut(line: str, limit: int) -> tuple[str, str]:
    """برش یک خط بلند روی مرز واژه (فاصله یا نیم‌فاصله) تا کلمه نصف نشود."""
    head = line[:limit]
    cut = max(head.rfind(" "), head.rfind("\u200c"), head.rfind("\u00a0"))
    # اگر مرز خیلی عقب افتاد، برش کاراکتری بهتر از تکه‌ی خیلی کوتاه است.
    if cut < limit // 2:
        return head, line[limit:]
    return line[: cut + 1], line[cut + 1 :]


def split_message(text: str, limit: int = MAX_MESSAGE_LEN) -> list[str]:
    """متن بلند را به تکه‌های مجاز بله می‌شکند (اول روی خط، بعد روی واژه).

    ظرفیت هر تکه کامل استفاده می‌شود؛ پیش‌تر اگر خط بعدی دقیقاً در ادامه‌ی
    تکه‌ی پر جا می‌شد، تکه‌ی تازه باز می‌شد و ظرفیت هدر می‌رفت.
    """
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                # هنوز جا هست: بخشی از خط بلند را کنار خط فعلی بگذار.
                room = limit - len(current)
                if room > limit // 2:
                    piece, line = _hard_cut(line, room)
                    current += piece
                chunks.append(current)
                current = ""
            else:
                piece, line = _hard_cut(line, limit)
                chunks.append(piece)
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = line
        else:
            current += line
    if current.strip():
        chunks.append(current)
    return [c.strip() for c in chunks if c.strip()]


async def send_long(message, text: str, reply_markup=None) -> None:
    """ارسال پاسخ، با شکستن به تکه‌های ۴۰۹۶ کاراکتری (دکمه روی تکه‌ی آخر)."""
    chunks = split_message(text)
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        await message.reply_text(chunk, reply_markup=reply_markup if last else None)


async def _reply_safely(message, text: str, reply_markup=None) -> None:
    """ارسال پاسخ؛ خطای بله نباید هندلر را با استثنای دوم بشکند.

    وقتی متن طولانی/نامعتبر رد می‌شود، بدون یادداشت و دکمه دوباره تلاش
    می‌کنیم و در نهایت یک پیام کوتاه می‌فرستیم تا کاربر بی‌پاسخ نماند.
    """
    try:
        await send_long(message, text, reply_markup=reply_markup)
        return
    except (BadRequest, BaleError) as exc:
        log.warning("ارسال پاسخ ناموفق: %s", exc)

    if reply_markup is not None:
        try:
            await send_long(message, text)
            return
        except (BadRequest, BaleError) as exc:
            log.warning("ارسال بدون دکمه هم ناموفق بود: %s", exc)

    try:
        await message.reply_text(FALLBACK_MESSAGE)
    except BaleError:
        log.exception("ارسال پیام جایگزین هم ناموفق بود.")


async def _react_to_message(message, bot, emoji: str | None) -> None:
    """روی پیام پرسش واکنش می‌زند؛ نبود مجوز/API هرگز پاسخ اصلی را متوقف نمی‌کند."""
    setter = getattr(bot, "set_message_reaction", None)
    message_id = getattr(message, "message_id", None)
    chat_id = getattr(message, "chat_id", None)
    if chat_id is None:
        chat_id = getattr(getattr(message, "chat", None), "id", None)
    if not emoji or not callable(setter) or chat_id is None or message_id is None:
        return
    try:
        await setter(chat_id=chat_id, message_id=message_id, reaction=[emoji])
    except Exception as exc:
        # واکنش جنبه‌ی تزئینی دارد؛ هیچ خطایی نباید پاسخ اصلی را به fallback ببرد.
        log.debug("واکنش بله %s ثبت نشد: %s", emoji, exc)


def is_replacement_update(update, context: BaleContext) -> bool:
    """پیامی که در زمان خاموشی مانده و حالا تازه تحویل شده؟

    Baseline هنگام شروع مشخص می‌شود: هر آپدیتی با شناسه‌ی کمتر از آن، پیش از
    بالا آمدن این نمونه در صف بله منتظر بوده است. اگر پیام بیش از
    REPLACEMENT_AFTER_SECONDS عمر داشته باشد، کاربر دیگر آن را دور پاسخ تازه
    نمی‌بیند؛ به‌جایش متن جایگزین می‌گیرد و خودش دوباره می‌فرستد.
    """
    update_id = getattr(update, "update_id", None)
    if update_id is None:
        return False
    if PENDING_BASELINE is not None and update_id >= PENDING_BASELINE:
        return False
    msg = getattr(update, "message", None)
    date = getattr(msg, "date", None) if msg is not None else None
    if date is None:
        return False
    try:
        age = time.time() - date.timestamp()
    except (AttributeError, OSError, OverflowError, ValueError):
        return False
    return age >= REPLACEMENT_AFTER_SECONDS


async def _maybe_replacement(update, context) -> bool:
    """اگر پیام کهنه‌ی صف است، متن جایگزین بفرست و True برگردان."""
    if not is_replacement_update(update, context):
        return False
    log.info(
        "پیام کهنه‌ی صف (update_id=%s) با متن جایگزین پاسخ داده شد.",
        getattr(update, "update_id", ""),
    )
    await _reply_safely(update.message, REPLACEMENT_TEXT)
    return True


async def on_error(update, context: BaleContext) -> None:
    """هیچ خطای هندلری کاربر را بی‌پاسخ نمی‌گذارد.

    خطا ثبت می‌شود و یک پیام کوتاه جایگزین به همان چت می‌رسد؛ خود هندلر خطا
    هم هرگز استثنا پرتاب نمی‌کند تا polling از کار نیفتد.
    """
    try:
        error = getattr(context, "error", None)
        log.error("خطای پردازش پیام: %s", error, exc_info=error)
        target = None
        if update is not None:
            target = getattr(update, "effective_message", None) or getattr(update, "message", None)
            callback = getattr(update, "callback_query", None)
            if target is None and callback is not None:
                target = getattr(callback, "message", None)
        if target is not None:
            await _reply_safely(target, FALLBACK_MESSAGE)
    except Exception:  # خطای خطایاب نباید ربات را بخوابد
        log.exception("ارسال پاسخ جایگزین هنگام خطا هم ناموفق بود.")


def _looks_useful(text: str) -> bool:
    """جمع‌بندی مدل ارزش نمایش دارد؟ (خالی، خیلی کوتاه یا فقط تکرار سوال نه)"""
    clean = text.strip()
    if len(clean) < 25:
        return False
    if "در اطلاعات موجود نیست" in clean and len(clean) < 70:
        return False
    return True


def is_addressed_to_bot(update: Update, context: BaleContext) -> bool:
    """در گروه فقط وقتی جواب می‌دهیم که ریپلای به ربات یا منشن باشد."""
    msg = update.message
    if msg.chat.type not in ("group", "supergroup"):
        return True
    if msg.reply_to_message and msg.reply_to_message.from_user:
        if msg.reply_to_message.from_user.id == context.bot.id:
            return True
    username = context.bot.username
    return bool(username and f"@{username}" in (msg.text or ""))


async def start_command(update: Update, context: BaleContext) -> None:
    if update.message and await _maybe_replacement(update, context):
        return
    text = GREETING
    keyboard = quick_action_keyboard(getattr(update.message.chat, "type", None))
    if keyboard:
        text += "\n\n✨ از دکمه‌ی پایین چت هم می‌تونی هر سؤال تازه‌ای را مستقیم برای تحلیل بفرستی."
        if voice.available():
            text += "\n🔊 با دکمه‌ی «پاسخ صوتی» می‌تونی جواب‌ها را ویس هم بگیری."
    await _reply_safely(update.message, text, reply_markup=keyboard)


def can_offer_deep() -> bool:
    """دکمه‌ی تحلیل مدل فقط وقتی معنا دارد که مدل واقعاً در دسترس باشد."""
    return DEEP_ENABLED and MODEL_READY and (MODEL_ONLY or not MODEL_SUMMARY)


def can_offer_api() -> bool:
    """دکمه‌ی API فقط وقتی کلید تنظیم شده باشد."""
    return api_llm.enabled()


def quick_action_keyboard(chat_type: str | None = None) -> ReplyKeyboardMarkup | None:
    """منوی ثابت پایین گفت‌وگوی خصوصی؛ فقط وقتی مدل واقعاً آماده است."""
    if (chat_type is not None and chat_type != "private") or not can_offer_deep():
        return None
    rows = [[KeyboardButton(UNCENSORED_MENU_BUTTON)]]
    if voice.available():
        rows.append([KeyboardButton(VOICE_BUTTON)])
    rows.append([KeyboardButton(UNCENSORED_CANCEL_BUTTON)])
    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="سؤال استاد یا درس را بنویس…",
    )


async def _maybe_send_voice(message, context, text: str) -> None:
    """اگر کاربر پاسخ صوتی را روشن کرده باشد، پاسخ را به‌صورت ویس هم می‌فرستد."""
    if message is None or not text:
        return
    user_data = getattr(context, "user_data", None)
    if not isinstance(user_data, dict) or not user_data.get(VOICE_KEY):
        return
    if not voice.available():
        return
    if getattr(message, "send_voice", None) is None and getattr(message, "send_audio", None) is None:
        return
    chat = getattr(message, "chat", None)
    if chat is not None:
        try:
            await chat.send_action(ChatAction.RECORD_VOICE)
        except BaleError as exc:
            log.debug("ارسال اکشن ضبط صدا ناموفق بود: %s", exc)
    try:
        result = await voice.synthesize(text)
    except Exception:
        log.exception("ساخت پاسخ صوتی ناموفق بود.")
        return
    if result is None:
        log.warning("ساخت پاسخ صوتی ناموفق بود.")
        return
    audio, kind = result
    try:
        if kind == "voice" and getattr(message, "send_voice", None) is not None:
            await message.send_voice(audio)
        else:
            await message.send_audio(audio)
    except (BadRequest, BaleError) as exc:
        log.warning("ارسال پاسخ صوتی ناموفق بود: %s", exc)


def deep_keyboard(query: str, user_id: int | None = None) -> InlineKeyboardMarkup | None:
    """دکمه‌ی «تحلیل دقیق تر با مدل هوش مصنوعی» و دکمه‌ی API ابریِ جدا."""
    if not query.strip():
        return None
    rows: list[list[InlineKeyboardButton]] = []

    if can_offer_deep():
        token = remember_query(query, user_id)
        rows.append([InlineKeyboardButton(DEEP_BUTTON, callback_data=f"deep:{token}")])

    if can_offer_api():
        token = remember_query(query, user_id)
        rows.append([InlineKeyboardButton(API_BUTTON, callback_data=f"api:{token}")])

    return InlineKeyboardMarkup(rows) if rows else None


def base_summary(store, query: str) -> str:
    """یک خط داده‌ی پایه که تحلیل مدل روی آن سوار است (برای شفافیت)."""
    parts: list[str] = []
    for name in deep._names_in_query(store, query):
        profile = fallback.professor_profile(store, name) or {}
        parts.append(
            f"{name}: {fallback._fa(profile.get('positive', 0))} مثبت / "
            f"{fallback._fa(profile.get('negative', 0))} منفی از "
            f"{fallback._fa(profile.get('comments', 0))} پیام"
        )
    if not parts:
        facts = fallback.answer(store, query)
        if facts:
            first = facts.strip().splitlines()[0]
            parts.append(first.lstrip("🎯 ").strip())
    return " · ".join(parts)


def data_verdict(facts: str) -> str:
    """خط «🎯 نتیجه/حکم» پاسخ قطعی، برای نمایش کنار تحلیل مدل."""
    for line in (facts or "").splitlines():
        if line.startswith("🎯"):
            return line.strip().lstrip("🎯").strip()
    return ""


def compose_deep_text(store, query: str, result: dict, user_id=None) -> str:
    """متن نهایی تحلیل مدل یا توضیح شکست، بدون فوتر اضافی."""
    facts = "" if MODEL_ONLY else fallback.answer(store, query) or ""
    summary = "" if MODEL_ONLY else base_summary(store, query)
    provider = result.get("provider", "local")
    icon = "⚡ تحلیل با API" if provider == "api" else DEEP_BUTTON

    if result.get("ok"):
        if provider == "api":
            lines = [
                f"{icon} ({result.get('model', deep.provider_label(provider))})",
                "━━━━━━━━━━━━━━━━━━",
                "",
            ]
        else:
            # نام فنی مدل در پیام کاربر نمایش داده نمی‌شود.
            lines = [icon, "━━━━━━━━━━━━━━━━━━", ""]
        lines.append(result["text"].strip())
        if summary:
            lines.append("")
            lines.append(f"📊 داده‌ی پایه: {summary}")
        verdict = data_verdict(facts)
        if verdict:
            # مدل ممکن است اشتباه قضاوت کند؛ حکم محاسبه‌شده از داده همیشه دیده شود
            lines.append(f"🎯 حکم داده (بدون مدل): {verdict}")
        return "\n".join(lines)

    reason = (result.get("reason") or "دلیل نامشخص").strip().rstrip(".").strip()
    if result.get("model_failed"):
        head = f"⚠️ مدل در دسترس نبود.\n🔍 دلیل: {reason}"
    elif result.get("text"):
        head = f"⚠️ تحلیل مدل با داده هم‌خوان نبود و نمایش داده نشد.\n🔍 دلیل: {reason}"
    else:
        head = f"⚠️ مدل تحلیل قابل استنادی نداد.\n🔍 دلیل: {reason}"

    # در حالت پیش‌فرض مدل‌محور، پاسخ قطعی به‌جای تحلیل مدل جایگزین نمی‌شود.
    # مسیر legacy فقط وقتی MODEL_ONLY=0 باشد، پاسخ داده را هم ضمیمه می‌کند.
    if facts and not MODEL_ONLY:
        return f"{head}\n\n✅ همان پاسخ داده معتبر است:\n{facts}"
    return head


# Ollama روی رانر فقط یک درخواست را هم‌زمان پردازش می‌کند؛ اگر دو نفر دکمه را
# بزنند، درخواست دوم صف می‌شود نه اینکه هر دو کشته شوند یا همدیگر را کند کنند.
DEEP_RUN_LOCK = threading.Lock()

# تحلیل‌های در جریان؛ auto_stop قبل از خاموش کردن نمونه منتظرشان می‌ماند،
# وگرنه پاسخ کاربری که نزدیک پایان زمان اجرا پرسش فرستاده از دست می‌رود.
ACTIVE_ANALYSES = 0
ACTIVE_ANALYSES_LOCK = threading.Lock()
SHUTDOWN_GRACE_SECONDS = float(os.getenv("SHUTDOWN_GRACE_SECONDS", "600") or 600)


def _analyze_serialized(store, query: str, provider: str) -> dict:
    global ACTIVE_ANALYSES
    with ACTIVE_ANALYSES_LOCK:
        ACTIVE_ANALYSES += 1
    try:
        with DEEP_RUN_LOCK:
            return deep.analyze(store, query, provider=provider)
    finally:
        with ACTIVE_ANALYSES_LOCK:
            ACTIVE_ANALYSES -= 1


async def run_deep(store, query: str, provider: str = "local", user_id=None) -> str:
    """اجرای بدون محدودیتِ تحلیل مدل در یک thread و به‌صورت سریال."""
    try:
        result = await asyncio.to_thread(_analyze_serialized, store, query, provider)
    except Exception:
        log.exception("تحلیل برای کاربر %s با خطای زیرساخت متوقف شد.", user_id)
        return "⚠️ سرویس تحلیل موقتاً در دسترس نیست.\n⏳ کمی بعد دوباره تلاش کن."

    log.info(
        "حالت %s: %s | ok=%s | دلیل=%s | %.1f ثانیه | زمینه %s کاراکتر | کاربر %s",
        provider,
        query[:50],
        result.get("ok"),
        result.get("reason"),
        result.get("elapsed", 0),
        result.get("meta", {}).get("chars"),
        user_id,
    )
    return compose_deep_text(store, query, result, user_id=user_id)


async def _edit_or_split(query, text: str) -> None:
    """ویرایش پیام؛ اگر بلندتر از سقف بله بود، ادامه را جدا می‌فرستد."""
    chunks = split_message(text) or ["متأسفم، پاسخی آماده نشد."]
    try:
        await query.edit_message_text(chunks[0])
    except BadRequest as exc:
        log.warning("ویرایش پیام ناموفق: %s", exc)
        if query.message is not None:
            await query.message.reply_text(chunks[0])
    for chunk in chunks[1:]:
        if query.message is not None:
            await query.message.reply_text(chunk)


PROGRESS_TEXT = {
    "deep": (
        "⏳ در حال تحلیل دقیق تر با مدل هوش مصنوعی…\n"
        "🔎 دارم نظرهای دانشجوها را می‌خوانم و جمع‌بندی می‌کنم.\n"
        "⏱️ ممکن است چند دقیقه طول بکشد؛ لازم نیست کاری کنی، نتیجه همین‌جا جایگزین می‌شود."
    ),
    "api": (
        "⚡ در حال تحلیل با API «{model}»…\n"
        "⏱️ معمولاً کمتر از ۳۰ ثانیه طول می‌کشد."
    ),
}


async def _on_deep_button(update: Update, kind: str) -> None:
    """دکمه‌ی تحلیل مدل یا API برای مسیر legacy."""
    callback = update.callback_query
    if callback is None:
        return
    await callback.answer()

    user_id = getattr(getattr(callback, "from_user", None), "id", None)
    token = (callback.data or "").split(":", 1)[-1]
    entry = recall_query(token, user_id)
    if entry is None:
        await _edit_or_split(
            callback,
            "⌛️ این دکمه منقضی شده یا مال کاربر دیگری است.\n"
            "🔁 لطفاً پرسش را دوباره بفرست تا دکمه‌ی تازه بسازم.",
        )
        return

    await _edit_or_split(callback, PROGRESS_TEXT[kind].format(model=deep.provider_label(kind)))
    text = await run_deep(STORE, entry["query"], provider=kind, user_id=user_id)
    await _edit_or_split(callback, text)


async def deep_callback(update: Update, context: BaleContext) -> None:
    """دکمه‌ی «تحلیل مدل» (Ollama)."""
    await _on_deep_button(update, "deep")


async def api_callback(update: Update, context: BaleContext) -> None:
    """دکمه‌ی «تحلیل با API» (سرویس ابری)."""
    await _on_deep_button(update, "api")


async def _deep_command(update: Update, context: BaleContext, kind: str) -> None:
    if not update.message:
        return
    if not is_addressed_to_bot(update, context):
        return
    if await _maybe_replacement(update, context):
        return
    try:
        await _deep_command_inner(update, context, kind)
    except Exception:
        log.exception("خطای پیش‌بینی‌نشده در دستور تحلیل؛ پیام جایگزین فرستاده شد.")
        try:
            await _reply_safely(update.message, FALLBACK_MESSAGE)
        except Exception:
            log.exception("ارسال پیام جایگزین هم ناموفق بود.")


async def _deep_command_inner(
    update: Update,
    context: BaleContext,
    kind: str,
    question_override: str | None = None,
) -> None:
    command = "/deep" if kind == "deep" else "/api"
    question = question_override or " ".join(context.args or []).strip()
    if not question:
        await update.message.reply_text(
            f"✍️ متن پرسش را بعد از دستور بنویس؛ مثال:\n{command} غلامیان یا تهرانیان؟"
        )
        return

    user_id = getattr(getattr(update.message, "from_user", None), "id", None)

    if kind == "api" and not can_offer_api():
        note = "⚙️ حالت API تنظیم نشده است (کلید API در Secrets نیست)."
        if MODEL_ONLY:
            await _reply_safely(update.message, note)
        else:
            facts = fallback.answer(STORE, question) or ""
            await _reply_safely(
                update.message, note + "\n\n💬 پاسخ فوری از داده:\n\n" + (facts or GREETING)
            )
        return

    if kind == "deep" and not MODEL_READY:
        note = (
            "⚠️ تحلیل دقیق تر با مدل هوش مصنوعی روی این اجرا در دسترس نیست.\n"
            "⏳ کمی بعد دوباره امتحان کن."
        )
        if MODEL_ONLY:
            await _reply_safely(update.message, note)
        else:
            facts = fallback.answer(STORE, question) or ""
            await _reply_safely(
                update.message, note + "\n\n💬 پاسخ فوری از داده:\n\n" + (facts or GREETING)
            )
        return

    facts_for_reaction = fallback.answer(STORE, question)
    emoji = reactions.reaction_for_query(STORE, question, facts_for_reaction)
    await _react_to_message(update.message, getattr(context, "bot", None), emoji)

    try:
        placeholder = await update.message.reply_text(
            PROGRESS_TEXT[kind].format(model=deep.provider_label(kind))
        )
    except (BadRequest, BaleError) as exc:
        log.warning("ارسال پیام پیشرفت ناموفق: %s", exc)
        placeholder = None
    text = await run_deep(STORE, question, provider=kind, user_id=user_id)
    if placeholder is None:
        await _reply_safely(update.message, text)
        await _maybe_send_voice(update.message, context, text)
        return
    chunks = split_message(text) or [FALLBACK_MESSAGE]
    try:
        await placeholder.edit_text(chunks[0])
        for chunk in chunks[1:]:
            await update.message.reply_text(chunk)
    except (BadRequest, BaleError) as exc:
        log.warning("ویرایش پیام ناموفق: %s", exc)
        await _reply_safely(update.message, text)
    await _maybe_send_voice(update.message, context, text)


async def deep_command(update: Update, context: BaleContext) -> None:
    """/deep <سوال> — تحلیل با مدل محلی."""
    await _deep_command(update, context, "deep")


async def api_command(update: Update, context: BaleContext) -> None:
    """/api <سوال> — تحلیل با سرویس ابری."""
    await _deep_command(update, context, "api")


async def handle_message(update: Update, context: BaleContext) -> None:
    if not update.message or not update.message.text:
        return
    if not is_addressed_to_bot(update, context):
        return
    if await _maybe_replacement(update, context):
        return
    try:
        await _handle_message_inner(update, context)
    except Exception:
        # هیچ خطای داخل هندلر کاربر را بی‌پاسخ نمی‌گذارد؛ جایگزین قبلی پاک و پیام Fallback می‌رود.
        log.exception("خطای پیش‌بینی‌نشده در پردازش پیام؛ پیام جایگزین فرستاده شد.")
        try:
            await _reply_safely(update.message, FALLBACK_MESSAGE)
        except Exception:
            log.exception("ارسال پیام جایگزین هم ناموفق بود.")


async def _handle_message_inner(update: Update, context: BaleContext) -> None:
    user_text = update.message.text.strip()
    # حذف منشن ربات از متن سوال، تا در جست‌وجوی کلیدواژه‌ای نویز نسازد
    if context.bot.username:
        user_text = user_text.replace(f"@{context.bot.username}", " ").strip()
    if not user_text:
        return

    user_data = getattr(context, "user_data", None)
    waiting_since = user_data.get(UNCENSORED_WAIT_KEY) if isinstance(user_data, dict) else None
    if waiting_since and time.time() - waiting_since > UNCENSORED_WAIT_TTL:
        user_data.pop(UNCENSORED_WAIT_KEY, None)
        waiting_since = None

    if user_text == VOICE_BUTTON:
        enabled = False
        if isinstance(user_data, dict):
            enabled = not bool(user_data.get(VOICE_KEY))
            user_data[VOICE_KEY] = enabled
        if enabled and voice.available():
            note = (
                "🔊 پاسخ صوتی روشن شد.\n"
                "از این به بعد پاسخ‌ها را هم به‌صورت ویس می‌فرستم.\n"
                "برای خاموش کردن دوباره همین دکمه را بزن."
            )
        elif enabled:
            note = (
                "⚠️ سرویس صوتی روی این اجرا در دسترس نیست.\n"
                "⏳ کمی بعد دوباره امتحان کن."
            )
        else:
            note = "🔇 پاسخ صوتی خاموش شد. پاسخ‌ها فقط متنی می‌آیند."
        await _reply_safely(
            update.message,
            note,
            reply_markup=quick_action_keyboard(getattr(update.message.chat, "type", None)),
        )
        return

    if user_text == UNCENSORED_CANCEL_BUTTON:
        if isinstance(user_data, dict):
            user_data.pop(UNCENSORED_WAIT_KEY, None)
        await _reply_safely(
            update.message,
            "👍 باشه، لغو شد. هر وقت خواستی از دکمه‌ی تحلیل استفاده کن.",
        )
        return

    if user_text == UNCENSORED_MENU_BUTTON:
        if not can_offer_deep():
            await _reply_safely(
                update.message,
                "⏳ مدل تحلیل فعلاً آماده نیست؛ لطفاً کمی بعد دوباره تلاش کن.",
            )
            return
        if isinstance(user_data, dict):
            user_data[UNCENSORED_WAIT_KEY] = time.time()
        await _reply_safely(
            update.message,
            "📝 سؤال درباره‌ی استاد یا درس را بفرست تا همان را با «تحلیل دقیق تر با مدل هوش مصنوعی» بررسی کنم.\n"
            "⏳ این درخواست تا ۱۰ دقیقه منتظر می‌ماند.",
            reply_markup=quick_action_keyboard(getattr(update.message.chat, "type", None)),
        )
        return

    if waiting_since:
        user_data.pop(UNCENSORED_WAIT_KEY, None)
        await _deep_command_inner(update, context, "deep", question_override=user_text)
        return

    # پیش‌فرض: هر پرسش عادی مستقیماً به تحلیل مدل می‌رود و پاسخ سریع داده‌محور
    # فقط در مسیر legacy با MODEL_ONLY=0 یا DEEP_MODE=0 استفاده می‌شود.
    if MODEL_ONLY and DEEP_ENABLED:
        await _deep_command_inner(update, context, "deep", question_override=user_text)
        return

    try:
        placeholder = await update.message.reply_text("🔎 در حال بررسی…")
    except (BadRequest, BaleError) as exc:
        # پیام «در حال بررسی» فقط آرامش‌بخش است؛ اگر بله ردش کرد، متن اصلی
        # را بدون آن می‌فرستیم و هندلر نباید بشکند.
        log.warning("ارسال پیام موقت ناموفق: %s", exc)
        placeholder = None
    try:
        await update.message.chat.send_action(ChatAction.TYPING)
    except BaleError as exc:
        log.debug("ارسال اکشن typing ناموفق: %s", exc)

    context_text, stats = STORE.build_context(user_text)
    log.info(
        "سوال: %s | کلیدواژه‌ها: %s | زمینه: %s کاراکتر (~%s توکن) | استادها: %s | درس‌ها: %s",
        user_text[:60],
        stats["keywords"],
        stats["chars"],
        stats["tokens"],
        stats["professors"],
        stats["courses"],
    )

    facts = fallback.answer(STORE, user_text)
    if facts:
        emoji = reactions.reaction_for_query(STORE, user_text, facts)
        await _react_to_message(update.message, context.bot, emoji)

    # این بخش فقط مسیر legacy است (MODEL_ONLY=0 یا DEEP_MODE=0). در حالت
    # پیش‌فرض MODEL_ONLY=1 پرسش‌ها قبل از این بلوک به تحلیل مدل می‌روند.
    answer = ""
    model_failed = False
    if MODEL_SUMMARY:
        try:
            answer = await asyncio.to_thread(llm.generate, build_messages(user_text, context_text))
        except llm.LLMError as exc:
            log.error("خطای مدل: %s", exc)
            model_failed = True
        except Exception:
            log.exception("خطای پیش‌بینی‌نشدهٔ مدل")
            model_failed = True

    answer = (answer or "").strip()
    answer = fallback.sanitize_model_text(answer, allow_verdict=bool(stats.get("verdict")))

    useful = MODEL_SUMMARY and bool(answer) and _looks_useful(answer)
    if useful:
        ok, why = fallback.verify_model_text(answer, context_text)
        if not ok:
            log.warning("جمع‌بندی مدل رد شد (%s) — فقط داده‌ی قطعی ارسال می‌شود.", why)
            useful = False

    if facts:
        if useful:
            final = f"{facts}\n\n🤖 جمع‌بندی مدل:\n{answer}"
        else:
            final = facts + (fallback.OFFLINE_NOTE if model_failed else "")
        log.info(
            "پاسخ قطعی ارسال شد (جمع‌بندی مدل: %s | مدل صدا زده شد: %s).", useful, MODEL_SUMMARY
        )
    elif answer:
        final = answer
    elif not MODEL_SUMMARY:
        log.info("سوال خارج از دیتا و جمع‌بندی مدل خاموش است ⇒ راهنما ارسال شد.")
        final = GREETING
    else:
        log.error("نه مدل پاسخ داد و نه پاسخی از دیتا ساخته شد.")
        final = FALLBACK_MESSAGE
    answer = final
    if placeholder is not None:
        try:
            await placeholder.delete()
        except BaleError:
            pass

    # دکمه‌ی «تحلیل با مدل» فقط زیر پاسخ واقعی داده می‌آید (نه پیام راهنما)
    keyboard = None
    if facts:
        user = getattr(update.message, "from_user", None)
        keyboard = deep_keyboard(user_text, getattr(user, "id", None))

    await _reply_safely(update.message, answer, reply_markup=keyboard)
    await _maybe_send_voice(update.message, context, answer)


async def auto_stop(app, minutes: float) -> None:
    """بعد از مدت مشخص، polling را تمیز می‌بندد (برای چرخش بین runهای Actions).

    اگر تحلیلی در جریان باشد، تا پایانش (با سقف مهلت) صبر می‌کند تا پاسخ کاربر
    از دست نرود.
    """
    await asyncio.sleep(minutes * 60)
    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    while ACTIVE_ANALYSES > 0 and time.monotonic() < deadline:
        log.info("خاموشی به تعویق افتاد: %s تحلیل در جریان است.", ACTIVE_ANALYSES)
        await asyncio.sleep(2)
    if ACTIVE_ANALYSES > 0:
        log.warning(
            "مهلت خاموشی تمام شد و %s تحلیل هنوز در جریان ماند؛ نمونه بسته می‌شود.",
            ACTIVE_ANALYSES,
        )
    log.info("زمان اجرای برنامه‌ریزی‌شده (%.0f دقیقه) تمام شد؛ خاموشی تمیز.", minutes)
    # Application.stop() به‌تنهایی run_polling() را از حلقه‌ی run_forever بیرون
    # نمی‌آورد؛ این کار باعث می‌شد runner تا سقف ۶ ساعت زنده بماند و به‌زور
    # timeout شود. stop_running حلقه را متوقف می‌کند تا run_polling بتواند
    # updater و application را طبق چرخه‌ی خاموشی خودش جمع کند.
    app.stop_running()


async def on_startup(app) -> None:
    global PENDING_BASELINE
    # خط مبنای صف بله پیش از polling: آپدیت‌های با شناسه‌ی پایین‌تر از این،
    # در زمان خاموشی مانده‌اند. در بله offset منفی تمام صف قبلی را فراموش می‌کند،
    # پس برای خواندن خط مبنا از offset استفاده نمی‌کنیم و همان پیام‌ها بعداً
    # پردازش می‌شوند. اگر خواندن خطا داد، baseline خالی می‌ماند (پاسخ بده تا سکوت).
    PENDING_BASELINE = None
    try:
        latest = await app.bot.get_updates(limit=BASELINE_PENDING_THRESHOLD, timeout=0)
        if latest:
            PENDING_BASELINE = latest[-1].update_id + 1
            if len(latest) >= BASELINE_PENDING_THRESHOLD:
                log.info("در صف بله %s پیام منتظر هست.", len(latest))
            log.info("خط مبنای صف پیام‌ها ثبت شد (update_id=%s).", PENDING_BASELINE)
    except Exception as exc:
        log.warning("ثبت خط مبنای صف پیام‌ها ناموفق بود؛ همه پیام‌ها عادی پردازش می‌شوند: %s", exc)
    if RUN_DURATION_MINUTES > 0:
        app.create_task(auto_stop(app, RUN_DURATION_MINUTES))
        log.info(
            "این نمونه %.0f دقیقه اجرا می‌شود، سپس جایش را به run بعدی می‌دهد.", RUN_DURATION_MINUTES
        )
    global MODEL_READY
    if not (MODEL_SUMMARY or DEEP_ENABLED):
        log.info(
            "هم MODEL_SUMMARY و هم DEEP_MODE خاموش‌اند ⇒ پاسخ‌ها فقط از داده "
            "ساخته می‌شوند؛ نیازی به Ollama نیست."
        )
        return

    def enable_api_fallback() -> bool:
        """اگر مدل محلی نبود و حالت محلیِ تحلیل دقیق‌تر خاموش است، API جایگزین شود."""
        if (
            DEEP_ENABLED
            and api_llm.enabled()
            and not MODEL_SUMMARY
            and not deep.UNCENSORED_LOCAL_ONLY
        ):
            global MODEL_READY
            MODEL_READY = True
            log.info(
                "حالت «تحلیل با مدل» از طریق API «%s» فعال شد (دکمه‌ی زیر پاسخ + /deep).",
                api_llm.model_label(),
            )
            return True
        return False

    if not llm.server_reachable():
        # رانر مهمان Ollama ندارد؛ انتظار طولانی فقط راه‌اندازی ربات را
        # عقب می‌اندازد و کاربر هم تا آن موقع بی‌پاسخ می‌ماند.
        log.info(
            "سرویس Ollama روی %s بالا نیست.",
            llm.OLLAMA_HOST,
        )
        if not enable_api_fallback():
            log.info("حالت مدل غیرفعال می‌ماند؛ polling بدون توقف ادامه می‌یابد.")
        return
    if not llm.wait_for_server(timeout=120):
        log.error("سرویس Ollama در %s بالا نیامد.", llm.OLLAMA_HOST)
        if not enable_api_fallback():
            log.error("حالت مدل غیرفعال می‌ماند.")
        return
    log.info("سرویس Ollama در دسترس است (%s).", llm.OLLAMA_HOST)
    if not llm.model_is_available():
        log.error("مدل محلی هوش مصنوعی نصب نیست.")
        if not enable_api_fallback():
            log.error("حالت مدل غیرفعال می‌ماند.")
        return
    MODEL_READY = True
    log.info("تحلیل با مدل هوش مصنوعی برای همه‌ی پرسش‌ها فعال شد.")
    # بارگذاری مدل در حافظه پس‌زمینه انجام می‌شود تا شروع ربات منتظر آن نماند.
    log.info("مدل محلی هوش مصنوعی در پس‌زمینه در حال بارگذاری در حافظه است.")
    app.create_task(asyncio.to_thread(llm.preload))


POLL_RETRY_DELAYS = (5, 15, 30, 60, 120, 300)


def _run_polling_with_retries(app, attempts: int = 0) -> None:
    """polling با retry پس از خطای شبکه/بله؛ بی‌نهایت تا قطع دستی.

    `attempts=0` یعنی تا وقتی کاربر خودش متوقفش نکند.
    """
    attempts_done = 0
    while attempts == 0 or attempts_done < attempts:
        attempts_done += 1
        try:
            # پیام‌های زمان خاموشی دور ریخته نمی‌شوند (پیش‌فرض DROP_PENDING خاموش).
            app.run_polling(drop_pending_updates=DROP_PENDING)
            if getattr(app, "stop_requested", True):
                log.info("ربات تمیز متوقف شد.")
                return
            log.warning("polling بدون درخواست توقف تمام شد؛ دوباره راه‌اندازی می‌شود.")
            time.sleep(2)
            continue
        except KeyboardInterrupt:
            log.info("ربات با کلید میانبر متوقف شد.")
            raise
        except Exception:
            if getattr(app, "stop_requested", False):
                log.info("ربات تمیز متوقف شد.")
                return
            if attempts_done >= len(POLL_RETRY_DELAYS):
                delay = POLL_RETRY_DELAYS[-1]
            else:
                delay = POLL_RETRY_DELAYS[min(attempts_done - 1, len(POLL_RETRY_DELAYS) - 1)]
            log.exception("polling با خطا قطع شد؛ %s ثانیه دیگر دوباره تلاش می‌کند.", delay)
            time.sleep(delay)


async def dispatch_update(update: Update, context: BaleContext) -> None:
    """مسیر آپدیت‌های بله به هندلرهای همان منطق قبلی ربات."""
    callback = update.callback_query
    if callback is not None:
        data = callback.data or ""
        if data.startswith("deep:"):
            await deep_callback(update, context)
        elif data.startswith("api:"):
            await api_callback(update, context)
        else:
            await callback.answer()
        return

    # ویرایش پیام، مانند نسخه‌ی قبلی، آپدیت جدید محسوب نمی‌شود.
    message = update.message
    if message is None:
        return
    command = message.command
    if command in ("start", "help"):
        await start_command(update, context)
    elif command == "deep":
        await deep_command(update, context)
    elif command == "api":
        await api_command(update, context)
    elif command is None and message.text:
        await handle_message(update, context)


def main() -> None:
    if not BALE_BOT_TOKEN:
        log.error("متغیر محیطی BALE_BOT_TOKEN تنظیم نشده است.")
        raise SystemExit(1)

    app = BaleApplication(
        BALE_BOT_TOKEN,
        handler=dispatch_update,
        error_handler=on_error,
        on_startup=on_startup,
    )

    # آمادگی مدل محلی تا اجرای on_startup معلوم نیست؛ آن وضعیت همان‌جا لاگ می‌شود.
    log.info(
        "🚀 ربات فعال شد | حالت پیش‌فرض: تحلیل با مدل هوش مصنوعی | API «%s»: %s",
        api_llm.model_label(),
        "فعال" if can_offer_api() else "غیرفعال (کلید نیست)",
    )
    # راه‌اندازی اجباری با تلاش دوباره: خطای لحظه‌ای شبکه نباید ربات را برای ساعت‌ها بخوابد.
    _run_polling_with_retries(app)


if __name__ == "__main__":
    main()
