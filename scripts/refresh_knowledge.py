#!/usr/bin/env python3
"""دانلود دانش‌نامه از گوگل درایو و پردازش آن با مدل محلی Gemma 3:4b.

این اسکریپت برای GitHub Actions طراحی شده (ورک‌فلوی knowledge-refresh.yml)
و هر ۶ ساعت اجرا می‌شود:

    ۱. فایل «دانش نامه انتخاب واحد علوم کامپیوتر.txt» را از فولدر AmoeshBot
       در گوگل درایو دانلود می‌کند (فایل پابلیک است؛ بدون کلید).
    ۲. اگر نسبت به نسخه‌ی قبلی تغییری نکرده باشد، بدون فراخوانی مدل خارج می‌شود.
    ۳. در غیر این صورت، متن را به بخش‌هایش تقسیم و هر بخش را با مدل محلی
       (پیش‌فرض gemma3:4b از طریق Ollama) به JSON ساخت‌یافته تبدیل می‌کند.
    ۴. خروجی‌ها را در ریپو می‌نویسد تا ورک‌فلو آن‌ها را کامیت کند:
         knowledge/daneshnameh.txt          نسخه‌ی خام دانلودشده
         knowledge/daneshnameh_index.json   استخراج ساخت‌یافته‌ی مدل
         knowledge/daneshnameh_report.md    گزارش اعتبارسنجی و خلاصه

استفاده‌ی محلی:

    python scripts/refresh_knowledge.py            # دانلود + پردازش کامل
    python scripts/refresh_knowledge.py --dry-run  # فقط دانلود و گزارش تفاوت
    python scripts/refresh_knowledge.py --no-model # فقط دانلود (بدون مدل)

متغیرهای محیطی (مثل llm.py):
    MODEL_NAME   نام مدل در Ollama        (پیش‌فرض: gemma3:4b)
    OLLAMA_HOST  آدرس سرویس Ollama       (پیش‌فرض: http://127.0.0.1:11434)
    DRIVE_FILE_ID  شناسه‌ی فایل در گوگل درایو (پیش‌فرض: شناسه‌ی دانش‌نامه)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from llm import LLMError, generate  # noqa: E402

# شناسه‌ی فایل «دانش نامه انتخاب واحد علوم کامپیوتر.txt» در فولدر AmoeshBot
DRIVE_FILE_ID = os.getenv("DRIVE_FILE_ID", "1emc3aKsmD7aULjotjzctPcCc_z2qZtIj")
DRIVE_URL = f"https://drive.google.com/uc?export=download&id={DRIVE_FILE_ID}"

RAW_PATH = ROOT / "knowledge" / "daneshnameh.txt"
INDEX_PATH = ROOT / "knowledge" / "daneshnameh_index.json"
REPORT_PATH = ROOT / "knowledge" / "daneshnameh_report.md"
CHECKPOINT_PATH = ROOT / "knowledge" / ".daneshnameh_checkpoint.json"

# سقف کاراکتر هر تکه‌ی ارسالی به مدل؛ متن بزرگ‌تر از این به تکه‌های کوچک‌تر شکسته می‌شود.
MAX_CHUNK_CHARS = 6000


# ---------------------------------------------------------------- دانلود


def _download_once(url: str, dest: Path, timeout: int = 120) -> bytes:
    """یک تلاش دانلود؛ توکن تأیید ویروس‌اسکن گوگل را هم مدیریت می‌کند."""
    session = requests.Session()
    resp = session.get(url, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()

    # برای فایل‌های بزرگ گوگل به‌جای بایت، صفحه‌ی HTML هشدار برمی‌گرداند؛
    # در آن صفحه یک فرم با فیلد confirm وجود دارد که باید دوباره ارسال شود.
    if "text/html" in resp.headers.get("Content-Type", ""):
        match = re.search(r'name="confirm" value="([^"]+)"', resp.text)
        if not match:
            raise RuntimeError("پاسخ گوگل درایو HTML بود ولی توکن تأیید پیدا نشد.")
        resp = session.get(
            url,
            params={"export": "download", "id": DRIVE_FILE_ID, "confirm": match.group(1)},
            timeout=timeout,
            allow_redirects=True,
        )
        resp.raise_for_status()
    return resp.content


def download_from_drive(dest: Path, retries: int = 3) -> bytes:
    """دانلود فایل پابلیک از گوگل درایو با تلاش دوباره."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            data = _download_once(DRIVE_URL, dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return data
        except (requests.RequestException, RuntimeError) as exc:  # noqa: PERF203
            last_error = exc
            print(f"    ⚠️ تلاش دانلود #{attempt} ناموفق بود: {exc}")
            if attempt < retries:
                time.sleep(attempt * 2)
    raise RuntimeError(f"دانلود از گوگل درایو پس از {retries} تلاش ناموفق بود: {last_error}")


# ---------------------------------------------------------------- بخش‌بندی


def split_sections(text: str) -> list[dict]:
    """متن را به بخش‌هایش تقسیم می‌کند.

    ساختار فایل: «====» خط جداکننده، عنوان بخش، «====» خط جداکننده، متن بخش.
    متن پیش از نخستین بخش (مقدمه) هم به‌عنوان یک بخش برگردانده می‌شود.
    هر بخش: {"title": عنوان، "body": متن}
    """
    header_re = re.compile(r"\n={5,}\n(.*?)\n={5,}\n", re.DOTALL)
    matches = list(header_re.finditer(text))
    sections: list[dict] = []

    intro = text[: matches[0].start()].strip() if matches else text.strip()
    if intro:
        sections.append({"title": "مقدمه", "body": intro})

    for i, match in enumerate(matches):
        title = match.group(1).strip() or "بدون عنوان"
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        # خط جداکننده‌ی احتمالیِ انتهای بدنه (اگر بخش بعدی سرخط نداشته باشد)
        body = re.sub(r"\n={5,}\s*$", "", body).strip()
        if body:
            sections.append({"title": title, "body": body})
    return sections


def chunk_body(body: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """بدنه‌ی بلند را در مرز خط‌ها به تکه‌های حداکثر max_chars کاراکتری می‌شکند."""
    if len(body) <= max_chars:
        return [body]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in body.splitlines():
        line_len = len(line) + 1
        if current and size + line_len > max_chars:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += line_len
    if current:
        chunks.append("\n".join(current))
    return chunks


# ---------------------------------------------------------------- پردازش با مدل

SYSTEM_PROMPT = """تو استخراج‌کنندهٔ اطلاعات فارسی برای یک ربات دانشگاهی هستی.
متن دانش‌نامهٔ «انتخاب واحد علوم کامپیوتر» را می‌خوانی و اطلاعات ساخت‌یافته استخراج می‌کنی.
قواعد:
- فقط اطلاعاتی که عیناً در متن آمده را استخراج کن؛ هیچ عدد، نام، ساعت یا حکمی نساز.
- خروجی **فقط** JSON معتبر باشد، بدون هیچ متن اضافه‌ای قبل یا بعد.
- قالب خروجی:
{"title": "عنوان بخش", "summary": "خلاصه‌ی ۲ تا ۴ جمله‌ای فارسی از بخش",
 "facts": ["حقیقت کوتاه مستند ۱", "حقیقت کوتاه مستند ۲"],
 "courses": [{"name": "نام درس", "detail": "جزئیات (استاد/ساعت/ورودی مجاز و...)"}],
 "professors": [{"name": "نام استاد", "opinion": "نظر دانشجویان"}],
 "rules": ["قانون یا نکته‌ی مهم"],
 "warnings": ["تناقض یا نکته‌ی مشکوک در متن"]}
- اگر موردی در متن نیست، آرایه‌ی مربوطه را خالی بگذار.
"""


def _extract_json(text: str) -> dict | None:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def process_chunk(title: str, chunk: str, chunk_no: int, total: int) -> dict:
    """یک تکه از یک بخش را با مدل پردازش و JSON برمی‌گرداند."""
    user = (
        f"بخش: {title}\nتکه‌ی {chunk_no} از {total}:\n---\n{chunk}\n---\nJSON استخراج‌شده را برگردان."
    )
    answer = generate(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
        max_tokens=1500,
        temperature=0.1,
        timeout=600,
        num_ctx=8192,
    )
    parsed = _extract_json(answer)
    if parsed is None:
        raise LLMError("خروجی مدل JSON معتبر نبود.")
    parsed.setdefault("title", title)
    return parsed


def _process_chunk_logged(title: str, chunk: str, chunk_no: int, total: int) -> dict | None:
    """process_chunk با ثبت خطای مدل؛ در خطا None برمی‌گرداند تا تکه رد شود."""
    try:
        return process_chunk(title, chunk, chunk_no, total)
    except LLMError as exc:
        print(f"    ⚠️ تکه‌ی {chunk_no} خطا داد ({exc})؛ رد می‌شود.")
        return None


def merge_results(results: list[dict]) -> dict:
    """نتایج تکه‌ها را در یک ساختار واحد ادغام می‌کند."""
    merged: dict = {
        "title": results[0].get("title", "") if results else "",
        "summary": " ".join(r.get("summary", "") for r in results if r.get("summary")),
        "facts": [],
        "courses": [],
        "professors": [],
        "rules": [],
        "warnings": [],
    }
    seen: set[tuple] = set()

    def add_unique(key: str, item) -> None:
        marker = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            merged[key].append(item)

    for result in results:
        for key in ("facts", "rules", "warnings"):
            for item in result.get(key, []) or []:
                add_unique(key, item)
        for key in ("courses", "professors"):
            for item in result.get(key, []) or []:
                if isinstance(item, dict):
                    add_unique(key, item)
    return merged


# ---------------------------------------------------------------- checkpoint


def load_checkpoint() -> dict:
    if CHECKPOINT_PATH.exists():
        try:
            return json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
    return {}


def save_checkpoint(data: dict) -> None:
    tmp = CHECKPOINT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CHECKPOINT_PATH)


# ---------------------------------------------------------------- گزارش


def build_report(
    *,
    source_hash: str,
    sections: list[dict],
    index: dict,
    model: str,
    elapsed_s: float,
) -> str:
    total_facts = sum(len(s.get("facts", [])) for s in index.values())
    total_courses = sum(len(s.get("courses", [])) for s in index.values())
    total_profs = sum(len(s.get("professors", [])) for s in index.values())
    total_rules = sum(len(s.get("rules", [])) for s in index.values())
    total_warnings = sum(len(s.get("warnings", [])) for s in index.values())

    lines = [
        "# گزارش پردازش دانش‌نامه",
        "",
        "- منبع: گوگل درایو (فایل `دانش نامه انتخاب واحد علوم کامپیوتر.txt`)",
        f"- هش نسخه‌ی پردازش‌شده: `{source_hash[:12]}`",
        f"- مدل: `{model}`",
        f"- زمان پردازش: {round(elapsed_s)} ثانیه",
        f"- تعداد بخش‌ها: {len(sections)}",
        "",
        "## آمار استخراج",
        "",
        f"- حقیقت مستند: {total_facts}",
        f"- درس: {total_courses}",
        f"- استاد: {total_profs}",
        f"- قانون/نکته: {total_rules}",
        f"- هشدار/تناقض: {total_warnings}",
        "",
        "## بخش‌ها",
        "",
    ]
    for section in sections:
        title = section["title"]
        data = index.get(title, {})
        lines.append(f"### {title}")
        lines.append("")
        if data.get("summary"):
            lines.append(data["summary"])
            lines.append("")
        lines.extend(f"- ⚠️ {warning}" for warning in data.get("warnings", []))
        lines.append("")
    lines.append("_این گزارش به‌صورت خودکار هر ۶ ساعت توسط GitHub Actions به‌روز می‌شود._")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- اصلی


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="فقط دانلود و گزارش تفاوت")
    parser.add_argument("--no-model", action="store_true", help="فقط دانلود، بدون فراخوانی مدل")
    parser.add_argument(
        "--fresh", action="store_true", help="نادیده گرفتن checkpoint و پردازش دوباره"
    )
    args = parser.parse_args()

    started = time.time()
    print("[۱] دانلود دانش‌نامه از گوگل درایو…")
    # هش نسخه‌ی قبلی از فایل ذخیره‌شده در ریپو خوانده می‌شود؛ checkpoint در
    # gitignore است و روی runner تازه وجود ندارد.
    previous_hash = hashlib.sha256(RAW_PATH.read_bytes()).hexdigest() if RAW_PATH.exists() else None
    data = download_from_drive(RAW_PATH)
    source_hash = hashlib.sha256(data).hexdigest()
    print(f"    {len(data)} بایت دانلود شد (sha256: {source_hash[:12]}…)")

    checkpoint = load_checkpoint()
    text = data.decode("utf-8", errors="replace")
    sections = split_sections(text)
    previous_index: dict = {}
    if INDEX_PATH.exists():
        try:
            loaded = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            previous_index = loaded if isinstance(loaded, dict) else {}
        except (ValueError, OSError):
            previous_index = {}
    index_complete = bool(sections) and all(s["title"] in previous_index for s in sections)
    if not args.fresh and previous_hash == source_hash and index_complete:
        print("[۲] ✅ دانش‌نامه نسبت به نسخه‌ی قبلی تغییری نکرده؛ پردازش لازم نیست.")
        return 0
    print(f"[۲] متن به {len(sections)} بخش تقسیم شد.")

    if args.dry_run:
        print("[dry-run] بدون پردازش مدل خارج می‌شوم.")
        return 0

    if args.no_model:
        print("[no-model] فقط دانلود انجام شد.")
        save_checkpoint({"source_hash": source_hash, "sections": {}})
        return 0

    from llm import MODEL_NAME, server_reachable, wait_for_server

    print(f"[۳] بررسی سرویس Ollama و مدل {MODEL_NAME}…")
    if not server_reachable():
        if not wait_for_server(timeout=120):
            print("❌ سرویس Ollama در دسترس نیست.", file=sys.stderr)
            return 1

    print("[۴] پردازش بخش‌ها با مدل…")
    done = {} if args.fresh else checkpoint.get("sections", {})
    index: dict = {}
    for section in sections:
        title = section["title"]
        if title in done:
            print(f"    ⏭️  «{title}» از checkpoint خوانده شد.")
            index[title] = done[title]
            continue
        chunks = chunk_body(section["body"])
        print(f"    🔹 «{title}»: {len(chunks)} تکه")
        results: list[dict] = []
        for i, chunk in enumerate(chunks, 1):
            result = _process_chunk_logged(title, chunk, i, len(chunks))
            if result is not None:
                results.append(result)
        if results:
            index[title] = merge_results(results)
            done[title] = index[title]
            save_checkpoint({"source_hash": source_hash, "sections": done})
            print(f"       ✅ ذخیره شد ({len(results)}/{len(chunks)} تکه)")

    print("[۵] نوشتن خروجی‌ها…")
    tmp = INDEX_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(INDEX_PATH)

    report = build_report(
        source_hash=source_hash,
        sections=sections,
        index=index,
        model=MODEL_NAME,
        elapsed_s=time.time() - started,
    )
    tmp = REPORT_PATH.with_suffix(".tmp")
    tmp.write_text(report, encoding="utf-8")
    tmp.replace(REPORT_PATH)

    missing = [s["title"] for s in sections if s["title"] not in index]
    if missing:
        print(f"⚠️ {len(missing)} بخش پردازش نشد؛ اجرای بعدی دوباره تلاش می‌کند: {missing}")
    # هش فقط وقتی ثبت می‌شود که همه‌ی بخش‌ها در ایندکس باشند؛ وگرنه اجرای بعدی
    # (با وجود تغییرنکردن فایل) باز هم پردازش را ادامه می‌دهد.
    save_checkpoint({"source_hash": "" if missing else source_hash, "sections": done})
    print(f"✅ تمام شد؛ کل زمان: {round(time.time() - started)} ثانیه")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
