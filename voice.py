"""تبدیل متن پاسخ به پیام صوتی فارسی با سرویس رایگان edge-tts.

خروجی edge-tts فایل MP3 است. اگر ffmpeg نصب باشد، به OGG/Opus تبدیل می‌شود
تا در بله به‌صورت «پیام صوتی» (Voice) پخش شود؛ وگرنه همان MP3 به‌صورت فایل
صوتی معمولی فرستاده می‌شود.

متغیرهای محیطی:
    VOICE_ENABLED    کل سرویس صوتی (پیش‌فرض: 1)
    VOICE_NAME       صدای edge-tts              (پیش‌فرض: fa-IR-DilaraNeural)
    VOICE_RATE       سرعت خواندن                (پیش‌فرض: +0%)
    VOICE_MAX_CHARS  سقف کاراکتر خواندنی        (پیش‌فرض: 900)
    VOICE_TIMEOUT    مهلت تولید هر ویس (ثانیه)  (پیش‌فرض: 60)
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import shutil
import subprocess

log = logging.getLogger("amoozeshbot.voice")

VOICE_ENABLED = os.getenv("VOICE_ENABLED", "1") == "1"
VOICE_NAME = os.getenv("VOICE_NAME", "fa-IR-DilaraNeural")
VOICE_RATE = os.getenv("VOICE_RATE", "+0%")
VOICE_MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "900") or 900)
VOICE_TIMEOUT = float(os.getenv("VOICE_TIMEOUT", "60") or 60)

# خط‌های جداکننده، ایموجی‌ها و نشانه‌های مارک‌داون برای خواندن صوتی لازم نیستند.
_SEPARATOR_LINE = re.compile(r"^[\s━─═\-–—_*•]+$")
_EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"
    "\U00002600-\U000027bf"
    "\U00002b00-\U00002bff"
    "\U00002190-\U000021ff"
    "\ufe0e\ufe0f\u200d"
    "]"
)
_URL = re.compile(r"https?://\S+")
_MARKDOWN = re.compile(r"[*_`#>]+")
_SPACES = re.compile(r"[ \t\u00a0]+")


def available() -> bool:
    """آیا سرویس صوتی روی این اجرا قابل استفاده است؟"""
    return VOICE_ENABLED and importlib.util.find_spec("edge_tts") is not None


def clean_for_speech(text: str) -> str:
    """متن پاسخ را برای خواندن صوتی تمیز می‌کند."""
    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or _SEPARATOR_LINE.match(line):
            continue
        line = _URL.sub("", line)
        line = _EMOJI.sub("", line)
        line = _MARKDOWN.sub("", line)
        line = re.sub(r"^[•\-–]\s*", "", line).strip()
        line = _SPACES.sub(" ", line)
        if not line:
            continue
        if line[-1] not in ".!?؟،:؛…":
            line += "."
        lines.append(line)
    spoken = " ".join(lines).strip()
    if len(spoken) > VOICE_MAX_CHARS:
        spoken = spoken[:VOICE_MAX_CHARS].rsplit(" ", 1)[0].rstrip("،, ") + "…"
    return spoken


def _to_ogg_opus(mp3: bytes) -> bytes | None:
    """تبدیل MP3 به OGG/Opus با ffmpeg (اگر نصب باشد)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(  # noqa: S603
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "mp3",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                "32k",
                "-application",
                "voip",
                "-f",
                "ogg",
                "pipe:1",
            ],
            input=mp3,
            capture_output=True,
            timeout=VOICE_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("تبدیل صدا به Opus ناموفق بود: %s", exc)
        return None
    if proc.returncode != 0 or not proc.stdout:
        log.warning("ffmpeg صدا را تبدیل نکرد: %s", proc.stderr.decode("utf-8", "replace")[:200])
        return None
    return proc.stdout


async def _synthesize_mp3(spoken: str) -> bytes:
    import edge_tts

    communicate = edge_tts.Communicate(spoken, VOICE_NAME, rate=VOICE_RATE)
    chunks: list[bytes] = []
    # stream() ایسینک است؛ gathering هم‌زمان ترتیب تکه‌های صدا را به هم می‌زند.
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            chunks.append(chunk["data"])  # noqa: PERF401
    return b"".join(chunks)


async def synthesize(text: str) -> tuple[bytes, str] | tuple[bytes, str, bytes] | None:
    """متن را به صدا تبدیل می‌کند و ``(داده, نوع[, فایل پشتیبان])`` برمی‌گرداند.

    نوع ``"voice"`` یعنی OGG/Opus برای ``sendVoice`` و ``"audio"`` یعنی MP3
    برای ``sendAudio``. در حالت ``"voice"``، MP3 هم به‌عنوان فایل پشتیبان
    برمی‌گردد تا اگر بله پیام صوتی را نپذیرفت، همان صدا به‌صورت فایل صوتی برود.
    اگر متن قابل خواندن نبود یا سرویس خطا داد، ``None``.
    """
    if not available():
        return None
    spoken = clean_for_speech(text)
    if not spoken:
        return None
    try:
        mp3 = await asyncio.wait_for(_synthesize_mp3(spoken), timeout=VOICE_TIMEOUT)
    except Exception as exc:
        log.warning("تولید صدای پاسخ ناموفق بود: %s", exc)
        return None
    if not mp3:
        return None
    ogg = await asyncio.to_thread(_to_ogg_opus, mp3)
    if ogg:
        return ogg, "voice", mp3
    return mp3, "audio"
