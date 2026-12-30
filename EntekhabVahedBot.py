"""
ربات دستیار انتخاب واحد — تحلیل خودکار همه‌ی پرسش‌ها با مدل هوش مصنوعی.

هر پیامی که برسد، خودکار با مدل هوش مصنوعی تحلیل می‌شود و پاسخ نهایی از تحلیل
مدل + دادهٔ قطعی ارزیابی‌ها ساخته می‌شود؛ کاربر هیچ گزینه یا دکمه‌ای برای انتخاب
«تحلیل» نمی‌بیند (نه «تحلیل دقیق تر»، نه «تحلیل با API»، نه /api، نه لغو).
اگر کلید API ابری تنظیم شده باشد از همان سرویس استفاده می‌شود، وگرنه مدل محلی
Ollama روی همین ماشین. اگر هیچ مدلی در دسترس نباشد، پاسخ از داده می‌آید تا
کاربر هرگز بی‌پاسخ نماند.

امکانات جانبی:
    • واکنش ایموجی بله روی پرسش استادها، هم‌راستا با نظرهای آرشیو (reactions.py).
    • پاسخ صوتی (ویس) اختیاری با دکمه‌ی «🔊 پاسخ صوتی» در منوی چت خصوصی یا /voice (voice.py).

اجرا:
    BALE_BOT_TOKEN=... python EntekhabVahedBot.py
"""

import asyncio
import io
import logging
import os
import sys
import threading
import time
from pathlib import Path

# قبل از import ماژول‌ها، .env را بخوان تا تنظیمات محلی اعمال شوند.
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - نصب حداقلی optional است
    pass
else:
    load_dotenv(Path(__file__).resolve().parent / ".env")

import api_llm
import deep
import fallback
import llm
import reactions
import voice
from prompts import FALLBACK_MESSAGE, GREETING
from retrieval import DataStore

# برای اجرای مستقیم اسکریپت بدون نصب package، src هم در path قرار می‌گیرد.

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from baleRobot import (  # noqa: E402
    BadRequest,
    BaleError,
    ChatAction,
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
# تحلیل خودکار با مدل: پیش‌فرض روشن است و هیچ گزینه‌ای در ربات ندارد.
# "0" فقط برای عیب‌یابی است تا پاسخ‌ها صرفاً از داده ساخته شوند.
AI_ANALYSIS = os.getenv("AI_ANALYSIS", "1") == "1"
# آیا مدل محلی (Ollama) واقعاً در دسترس است؟ در on_startup بررسی می‌شود.
MODEL_READY = False
# پیام‌هایی که در زمان خاموشی ربات در صف بله مانده‌اند دور ریخته نمی‌شوند
# (drop_pending_updates=False)؛ ربات تازه‌بالاآمده آن‌ها را می‌گیرد و پاسخ می‌دهد.
# فقط پیام خیلی قدیمی (که کاربر دیگر منتظر پاسخش نیست) با متن جایگزین جواب می‌گیرد.
DROP_PENDING = os.getenv("DROP_PENDING_UPDATES", "0") == "1"
REPLACEMENT_TEXT = os.getenv(
    "REPLACEMENT_TEXT",
    "پیامت رسید 🙏 ربات لحظه‌ای تازه راه‌اندازی شد و پیام‌های صف را تازه می‌گیرد. "
    "لطفاً پرسش را یک بار دیگر بفرست تا همان موقع جواب بدهم.",
)
REPLACEMENT_AFTER_SECONDS = int(os.getenv("REPLACEMENT_AFTER_SECONDS", "600") or 600)
PENDING_BASELINE: int | None = None  # آخرین update_id دیده‌شده پیش از شروع polling
BASELINE_PENDING_THRESHOLD = int(os.getenv("BASELINE_PENDING_THRESHOLD", "20") or 20)

VOICE_BUTTON = "🔊 پاسخ صوتی"
VOICE_KEY = "voice_reply_enabled"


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


async def _react_to_message(message, bot, emoji: str | None) -> bool:
    """روی پیام پرسش واکنش می‌زند؛ نبود مجوز/API هرگز پاسخ اصلی را متوقف نمی‌کند.

    دلیل شکست با سطح WARNING لاگ می‌شود تا در گزارش اجرا معلوم باشد چرا کاربر
    واکنشی نمی‌بیند (مثلاً «REACTION_INVALID» یا نبود دسترسی برای بازو).
    """
    if not emoji:
        return False
    setter = getattr(bot, "set_message_reaction", None)
    message_id = getattr(message, "message_id", None)
    chat_id = getattr(message, "chat_id", None)
    if chat_id is None:
        chat_id = getattr(getattr(message, "chat", None), "id", None)
    if not callable(setter):
        log.warning("واکنش ثبت نشد: متد set_message_reaction روی بازو موجود نیست.")
        return False
    if chat_id is None or message_id is None:
        log.warning(
            "واکنش ثبت نشد: شناسه‌ی چت/پیام خالی است (chat_id=%s، message_id=%s).",
            chat_id,
            message_id,
        )
        return False
    try:
        ok = await setter(chat_id=chat_id, message_id=message_id, reaction=[emoji])
    except Exception as exc:
        # واکنش جنبه‌ی تزئینی دارد؛ هیچ خطایی نباید پاسخ اصلی را به fallback ببرد.
        log.warning("واکنش بله «%s» ثبت نشد: %s", emoji, exc)
        return False
    if ok:
        log.info("واکنش «%s» روی پیام %s ثبت شد.", emoji, message_id)
    else:
        log.warning("بله واکنش «%s» را نپذیرفت (پاسخ خالی).", emoji)
    return bool(ok)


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
        text += (
            "\n\n🔊 با دکمه‌ی «پاسخ صوتی» پایین چت (یا دستور /voice) می‌تونی جواب‌ها را ویس هم بگیری."
        )
    await _reply_safely(update.message, text, reply_markup=keyboard)


async def voice_command(update: Update, context: BaleContext) -> None:
    """/voice — روشن/خاموش کردن پاسخ صوتی (جایگزین دکمه‌ی منو، مثلاً در گروه‌ها)."""
    if not update.message:
        return
    if await _maybe_replacement(update, context):
        return
    await _toggle_voice(update.message, context)


def analysis_provider() -> str | None:
    """موتور تحلیلِ خودکار: سرویس ابری اگر کلید دارد، وگرنه مدل محلی.

    تحلیل روی همه‌ی پیام‌ها انجام می‌شود و کاربر حق انتخابی ندارد؛ پس ترتیب
    اولویت فقط بر اساس آمادگی زیرساخت تعیین می‌شود. ``None`` یعنی هیچ مدلی
    در دسترس نیست و پاسخ باید از داده ساخته شود.
    """
    if not AI_ANALYSIS:
        return None
    if api_llm.enabled():
        return "api"
    try:
        if llm.server_reachable(timeout=2):
            return "local"
    except Exception:  # pragma: no cover - بررسی آمادگی هرگز نباید پیام را بشکند
        log.exception("بررسی آمادگی مدل محلی ناموفق بود.")
    return None


def quick_action_keyboard(chat_type: str | None = None) -> ReplyKeyboardMarkup | None:
    """منوی ثابت پایین گفت‌وگوی خصوصی: کلید روشن/خاموش پاسخ صوتی.

    این کلید همیشه (حتی وقتی edge-tts روی این اجرا نصب نیست) نمایش داده می‌شود؛
    پنهان‌کردنش باعث می‌شد کاربر اصلاً از وجود پاسخ صوتی باخبر نشود.
    """
    if chat_type is not None and chat_type != "private":
        return None
    # فقط فیلدهای پایه‌ی قدیمی بله فرستاده می‌شوند؛ فیلدهای تازه‌تر (is_persistent،
    # input_field_placeholder) ممکن است سرور را رد کنند و کلید برای کاربر نیاید.
    return ReplyKeyboardMarkup([[KeyboardButton(VOICE_BUTTON)]], resize_keyboard=True)


async def _maybe_send_voice(message, context, text: str) -> None:
    """اگر کاربر پاسخ صوتی را روشن کرده باشد، پاسخ را به‌صورت ویس هم می‌فرستد."""
    if message is None or not text:
        return
    user_data = getattr(context, "user_data", None)
    if not isinstance(user_data, dict) or not user_data.get(VOICE_KEY):
        return
    if not voice.available():
        return
    if (
        getattr(message, "send_voice", None) is None
        and getattr(message, "send_audio", None) is None
    ):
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
    audio, kind, *rest = result
    backup = rest[0] if rest else None
    try:
        if kind == "voice" and getattr(message, "send_voice", None) is not None:
            await message.send_voice(audio)
        else:
            await message.send_audio(audio)
    except (BadRequest, BaleError) as exc:
        log.warning("ارسال پیام صوتی ناموفق بود (%s)؛ فایل صوتی جایگزین فرستاده می‌شود.", exc)
        if backup is None:
            return
        try:
            await message.send_audio(backup)
        except (BadRequest, BaleError) as second:
            log.warning("ارسال فایل صوتی جایگزین هم ناموفق بود: %s", second)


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


ANALYSIS_HEADER = "🤖 تحلیل با مدل هوش مصنوعی"


def compose_deep_text(store, query: str, result: dict, user_id=None) -> str:
    """متن نهایی تحلیل خودکار مدل یا توضیح شکست، همراه داده‌ی قطعی."""
    facts = fallback.answer(store, query) or ""
    summary = base_summary(store, query)

    if result.get("ok"):
        # نام فنی مدل و منبعش نمایش داده نمی‌شود؛ کاربر همان یک تحلیل را می‌بیند.
        lines = [ANALYSIS_HEADER, ""]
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
        head = f"⚠️ تحلیل با مدل ممکن نشد ({reason})."
    elif result.get("text"):
        head = f"⚠️ تحلیل با داده هم‌خوان نبود و نمایش داده نشد ({reason})."
    else:
        head = f"⚠️ تحلیل قابل استنادی نداد ({reason})."

    if facts:
        return f"{head}\nهمان پاسخ داده معتبر است:\n\n{facts}"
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
    """تحلیل خودکارِ مدل در یک thread و به‌صورت سریال (سقف تعداد ندارد)."""
    try:
        result = await asyncio.to_thread(_analyze_serialized, store, query, provider)
    except Exception:
        log.exception("تحلیل برای کاربر %s با خطای زیرساخت متوقف شد.", user_id)
        return "⚠️ سرویس تحلیل موقتاً در دسترس نیست. کمی بعد دوباره تلاش کنید."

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


async def _toggle_voice(message, context) -> None:
    """کلید «🔊 پاسخ صوتی» را روشن/خاموش می‌کند و نتیجه را کوتاه می‌گوید."""
    user_data = getattr(context, "user_data", None)
    enabled = False
    if isinstance(user_data, dict):
        enabled = not bool(user_data.get(VOICE_KEY))
        user_data[VOICE_KEY] = enabled
    if enabled and voice.available():
        note = (
            "🔊 پاسخ صوتی روشن شد.\n"
            "از این به بعد پاسخ‌ها را هم به‌صورت ویس می‌فرستم.\n"
            "برای خاموش کردن دوباره همین دکمه یا /voice را بزن."
        )
    elif enabled:
        note = (
            "⚠️ پاسخ صوتی روشن شد، ولی سرویس تبدیل متن به گفتار روی این اجرا "
            "هنوز آماده نیست.\n⏳ چند دقیقه بعد یک بار دیگر امتحان کن."
        )
    else:
        note = "🔇 پاسخ صوتی خاموش شد. پاسخ‌ها فقط متنی می‌آیند."
    await _reply_safely(
        message,
        note,
        reply_markup=quick_action_keyboard(getattr(getattr(message, "chat", None), "type", None)),
    )


async def _deliver(placeholder, message, text: str) -> None:
    """پیام موقت را پاک می‌کند و پاسخ نهایی را با منوی پایین چت می‌فرستد.

    منوی «🔊 پاسخ صوتی» باید همراه یک پیام تازه برود، وگرنه کاربری که /start
    نزده هیچ‌وقت دکمه را نمی‌بیند.
    """
    if placeholder is not None:
        try:
            await placeholder.delete()
        except (BadRequest, BaleError) as exc:
            log.debug("حذف پیام موقت ناموفق بود: %s", exc)
    keyboard = quick_action_keyboard(getattr(getattr(message, "chat", None), "type", None))
    await _reply_safely(message, text, reply_markup=keyboard)


async def _handle_message_inner(update: Update, context: BaleContext) -> None:
    message = update.message
    user_text = message.text.strip()
    # حذف منشن ربات از متن سوال، تا در جست‌وجوی کلیدواژه‌ای نویز نسازد
    if context.bot.username:
        user_text = user_text.replace(f"@{context.bot.username}", " ").strip()
    if not user_text:
        return

    if user_text == VOICE_BUTTON:
        await _toggle_voice(message, context)
        return

    # هر پرسش به‌طور خودکار با مدل تحلیل می‌شود؛ کاربر گزینه‌ای انتخاب نمی‌کند.
    try:
        placeholder = await message.reply_text("⏳ در حال تحلیل با مدل هوش مصنوعی…")
    except (BadRequest, BaleError) as exc:
        # پیام «در حال تحلیل» فقط آرامش‌بخش است؛ اگر بله ردش کرد، متن اصلی
        # را بدون آن می‌فرستیم و هندلر نباید بشکند.
        log.warning("ارسال پیام موقت ناموفق: %s", exc)
        placeholder = None
    try:
        await message.chat.send_action(ChatAction.TYPING)
    except BaleError as exc:
        log.debug("ارسال اکشن typing ناموفق: %s", exc)

    _context_text, stats = STORE.build_context(user_text)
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
        await _react_to_message(message, context.bot, emoji)

    user = getattr(message, "from_user", None)
    user_id = getattr(user, "id", None)
    provider = analysis_provider()
    final = ""
    if provider:
        final = await run_deep(STORE, user_text, provider=provider, user_id=user_id)
    elif facts:
        log.info("هیچ مدلی در دسترس نیست ⇒ پاسخ فقط از داده ساخته شد.")

    analysis_failed = not final or final.startswith("⚠️")
    if analysis_failed:
        if facts:
            final = facts
        elif provider:
            # مدل پاسخی نداد و داده‌ای هم نبود؛ راهنمای شروع از سکوت بهتر است.
            final = GREETING
        else:
            final = FALLBACK_MESSAGE

    await _deliver(placeholder, message, final)
    await _maybe_send_voice(message, context, final)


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
    if not AI_ANALYSIS:
        log.info("AI_ANALYSIS خاموش است ⇒ پاسخ‌ها فقط از داده ساخته می‌شوند؛ نیازی به مدل نیست.")
        return
    if api_llm.enabled():
        log.info(
            "تحلیل خودکار با سرویس ابری «%s» فعال است؛ نیازی به Ollama نیست.", api_llm.model_label()
        )
        return

    if not llm.server_reachable():
        log.info(
            "سرویس Ollama روی %s بالا نیست؛ تحلیل مدل غیرفعال می‌ماند و پاسخ‌ها فقط از داده ساخته می‌شوند.",
            llm.OLLAMA_HOST,
        )
        return
    if not llm.wait_for_server(timeout=120):
        log.error("سرویس Ollama در %s بالا نیامد.", llm.OLLAMA_HOST)
        return
    log.info("سرویس Ollama در دسترس است (%s).", llm.OLLAMA_HOST)
    if not llm.model_is_available():
        log.error("مدل محلی هوش مصنوعی نصب نیست.")
        return
    MODEL_READY = True
    log.info("تحلیل خودکار با مدل محلی فعال شد.")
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
        # ربات هیچ دکمه‌ی انتخابی ندارد؛ دکمه‌های قدیمیِ مانده در چت‌ها فقط بسته می‌شوند.
        await callback.answer()
        return

    # ویرایش پیام، مانند نسخه‌ی قبلی، آپدیت جدید محسوب نمی‌شود.
    message = update.message
    if message is None:
        return
    command = message.command
    if command in ("start", "help"):
        await start_command(update, context)
    elif command == "voice":
        await voice_command(update, context)
    elif command is None and message.text:
        await handle_message(update, context)


def main() -> None:
    if not BALE_BOT_TOKEN:
        log.error("متغیر محیطی BALE_BOT_TOKEN تنظیم نشده است.")
        raise SystemExit(1)

    import resilience

    try:
        with resilience.InstanceLock():
            status = resilience.health_check(
                Path(__file__).resolve().parent,
                token_env="BALE_BOT_TOKEN",  # noqa: S106
                ollama_host=llm.OLLAMA_HOST,
                logger=resilience.StructuredLogger(),
            )
            if not status.ok:
                log.warning("بررسی سلامت با هشدار مواجه شد: %s", status.checks)

            app = BaleApplication(
                BALE_BOT_TOKEN,
                handler=dispatch_update,
                error_handler=on_error,
                on_startup=on_startup,
            )

            # آمادگی سرویس صوتی و مدل تا اجرای on_startup معلوم نیست؛ همان‌جا هم لاگ می‌شود.
            log.info(
                "🚀 ربات فعال شد | تحلیل خودکار با مدل: %s | ویس: %s",
                "فعال" if AI_ANALYSIS else "خاموش (AI_ANALYSIS=0)",
                "فعال" if voice.available() else "غیرفعال (edge-tts نصب نیست)",
            )
            # راه‌اندازی اجباری با تلاش دوباره: خطای لحظه‌ای شبکه نباید ربات را برای ساعت‌ها بخوابد.
            _run_polling_with_retries(app)
    except resilience.AlreadyRunning:
        log.warning("نمونهٔ دیگری از ربات قفل تک‌نمونه‌ای را در اختیار دارد؛ خروج تمیز.")


if __name__ == "__main__":
    main()
