"""
تحلیل خودکار با مدل — وقتی مدل واقعاً متن را می‌خواند و خودش نتیجه می‌گیرد.

این ماژول پاسخِ همه‌ی پرسش‌های ربات را می‌سازد؛ انتخاب مدل (سرویس ابری یا Ollama
محلی) بر اساس آمادگی زیرساخت است و هیچ گزینه‌ای در ربات ندارد. quick answer یا
پاسخ داده‌محور به کاربر فرستاده نمی‌شود.

ویژگی‌ها:
    • به مدل **متن کامل** شناسنامه‌ی استادها داده می‌شود، نه زمینه‌ی ۴۰۰۰ کاراکتری.
    • پرامپت از مدل «فهم» می‌خواهد: کنایه، شوخی، جمله‌ی مشترک دو استاد، لحن کلی.
    • خروجی هنوز اعتبارسنجی می‌شود: ساعت/سال/امتیاز ساختگی رد می‌شود.

علاوه بر متن خام، یک «خلاصه‌ی عددی» هم به مدل می‌دهیم؛ هم به فهمش کمک می‌کند و
هم باعث می‌شود اعدادی که در پاسخ می‌نویسد قابل ردیابی باشند.

متغیرهای محیطی:
    DEEP_CONTEXT_CHARS  سقف متن زمینه‌ی حالت مدل            (پیش‌فرض: 14000)
    DEEP_MAX_TOKENS     حداکثر توکن پاسخ مدل                (پیش‌فرض: 500)
    DEEP_NUM_CTX        اندازه‌ی پنجره‌ی زمینه‌ی حالت مدل    (پیش‌فرض: 8192)
    DEEP_TIMEOUT        مهلت هر درخواست به ثانیه             (پیش‌فرض: 900)
"""

from __future__ import annotations

import os
import re
import time

import api_llm
import distilled
import fallback
import llm
from prompts import build_analysis_messages
from retrieval import normalize, prioritize_comments

DEEP_CONTEXT_CHARS = int(os.getenv("DEEP_CONTEXT_CHARS", "14000"))
DEEP_MAX_TOKENS = int(os.getenv("DEEP_MAX_TOKENS", "500"))
DEEP_NUM_CTX = int(os.getenv("DEEP_NUM_CTX", "8192"))
DEEP_TIMEOUT = int(os.getenv("DEEP_TIMEOUT", "900"))
# حالت مدل محلی ضعیف/کند: زمینه‌ی باریک و ساخت‌یافته (خلاصه‌ی تقطیرشده و اعداد
# اول، متن خام فقط چند شاهد کوتاه آخر). مدل کوچک با ۱۴۰۰۰ کاراکتر خام گم می‌شود
# و prefill هم کند است؛ با ~۴۵۰۰ کاراکتر هم سریع‌تر است هم دقیق‌تر. مسیر ابری
# از بودجه‌ی کامل DEEP_CONTEXT_CHARS استفاده می‌کند.
LOCAL_CONTEXT_CHARS = int(os.getenv("LOCAL_CONTEXT_CHARS", "4500"))
LOCAL_MAX_TOKENS = int(os.getenv("LOCAL_MAX_TOKENS", "320"))
LOCAL_NUM_CTX = int(os.getenv("LOCAL_NUM_CTX", "4096"))
SLIM_EVIDENCE_MAX = 3
SLIM_COMMENT_MAX = 3
SLIM_COMMENT_CHARS = 200
# در حالت محلیِ صریح (UNCENSORED_LOCAL_ONLY=1)، درخواست عمیق فقط به مدل محلی می‌رود؛
# اگر مدل حاضر نباشد، بی‌صدا به سرویس ابریِ دارای سیاست‌های متفاوت سوییچ نکن.
UNCENSORED_LOCAL_ONLY = os.getenv("UNCENSORED_LOCAL_ONLY", "1") == "1"
MAX_PROFESSORS = 3
# چند جمله‌ی «شواهد کلیدی» برای هر استاد (خلاصه‌ی ماشینی، پیش از متن خام)
MAX_EVIDENCE = 8
EVIDENCE_CHARS = 260
# لایهٔ ادعاهای مستند (RAG): با جایگزینی knowledge_index.json بدون آموزش مجدد به‌روز می‌شود.
CLAIM_RAG = os.getenv("CLAIM_RAG", "1") == "1"
CLAIM_RAG_CHARS = int(os.getenv("CLAIM_RAG_CHARS", "1600"))

# ---------------------------------------------------------------- ساخت زمینه


# اجزای نام که به‌تنهایی نام‌شناس نیستند («صفایی زاده»، «قلی پور»).
NAME_PARTICLES = {"زاده", "پور", "خان", "آقا", "سید", "میر", "مال", "کهنه", "قزل"}


def _token_positions(haystack: list[str]) -> dict[str, list[int]]:
    """واژه → فهرست جایگاه‌ها؛ تطبیق واژه‌به‌واژه، نه زیررشته‌ای."""
    positions: dict[str, list[int]] = {}
    for index, token in enumerate(haystack):
        positions.setdefault(token, []).append(index)
    return positions


def _find_sequence(query_tokens: list[str], needle: list[str], occupied: set[int]) -> int:
    """جایگاه اولین دنباله‌ی کامل و آزاد از واژه‌ها؛ -۱ اگر نبود."""
    if not needle:
        return -1
    width = len(needle)
    for start in range(len(query_tokens) - width + 1):
        if start in occupied:
            continue
        if query_tokens[start : start + width] == needle:
            return start
    return -1


def _names_in_query(store, query: str) -> list[str]:
    """استادهایی که نامشان در پرسش آمده، به همان ترتیبی که پرسیده شده.

    تطبیق واژه‌به‌واژه است تا «پور» داخل «پورکریمی» به «قلی پور» و پسوند
    «زاده» به «صفایی زاده» نچسبد. هر واژه فقط یک‌بار به یک استاد نسبت داده
    می‌شود؛ برای همین در «حسین زاده لطفی» واژه‌های مصرف‌شده از دسترس سایر
    استادها بیرون می‌مانند.
    """
    query_tokens = normalize(query).split()
    if not query_tokens:
        return []

    # تعداد مالکیت هر نام‌خانوادگی؛ برای جدا کردن نام‌شناس از نام مشترک.
    owners: dict[str, int] = {}
    for professor in store.professors:
        tokens = normalize(professor.name).split()
        if tokens:
            owners[tokens[-1]] = owners.get(tokens[-1], 0) + 1

    found: list[tuple[int, str]] = []
    occupied: set[int] = set()
    for professor in store.professors:
        tokens = normalize(professor.name).split()
        if not tokens:
            continue
        surname = tokens[-1]

        position, width = -1, 0
        # ۱) دقیق‌ترین: نام کامل، سپس بخش پایانی یا آغازی چندواژه‌ای. بخش آغازی
        # برای نام‌های چنده‌کلمه‌ای لازم است: «کاملیا دهقانی» باید
        # «کاملیا دهقانی کهنه شهری» را پیدا کند.
        for size in (min(4, len(tokens)), min(3, len(tokens)), 2):
            if size < 2:
                continue
            for candidate in (tokens[-size:], tokens[:size]):
                # دنباله‌ای که فقط از اجزای عمومی ساخته شده نام‌شناس نیست.
                if all(part in NAME_PARTICLES for part in candidate):
                    continue
                position = _find_sequence(query_tokens, candidate, occupied)
                if position >= 0:
                    width = size
                    break
            if position >= 0:
                break
        # ۲) نام‌خانوادگی یکتا، تنها وقتی نام کامل پیدا نشد.
        if position < 0 and len(surname) >= 3 and surname not in NAME_PARTICLES:
            unique = owners.get(surname, 0) == 1
            exact = _find_sequence(query_tokens, [surname], occupied)
            if exact >= 0 and unique:
                position, width = exact, 1
            elif exact < 0 and unique and len(surname) >= 4:
                # تحمل غلط محاوره‌ای: «رحیمه» برای «رحیم» (فقط واژه‌ی کامل).
                alias = _find_sequence(query_tokens, [surname + "ه"], occupied)
                if alias >= 0:
                    position, width = alias, 1

        if position >= 0:
            # واژه‌های نام را مصرف‌شده علامت بزن تا استاد دیگری آن‌ها را نگیرد.
            occupied.update(range(position, min(position + width, len(query_tokens))))
            found.append((position, professor.name))

    found.sort()
    return [name for _, name in found][:MAX_PROFESSORS]


def _professor_block(store, name: str, slim: bool = False) -> tuple[str, str]:
    """(خلاصه‌ی عددی، متن کامل نظرات) برای یک استاد."""
    professor = next((p for p in store.professors if p.name == name), None)
    if professor is None:
        return "", ""

    profile = fallback.professor_profile(store, name) or {}
    digest = [
        f"«{professor.name}»",
        f"  پیام‌های آرشیو: {profile.get('comments', 0)}",
        f"  نظر مثبت: {profile.get('positive', 0)} · نظر منفی: {profile.get('negative', 0)}",
    ]
    scores = profile.get("scores") or {}
    if scores:
        average = sum(scores.values()) / len(scores)
        digest.append(f"  میانگین فرم استادشناسی: {average:.1f} از 10")
        digest.append("  امتیازهای فرم: " + " · ".join(f"{k} {v}" for k, v in scores.items()))
    if profile.get("strengths"):
        digest.append("  نکات مثبت استخراج‌شده: " + "؛ ".join(profile["strengths"]))
    if profile.get("warnings"):
        digest.append("  هشدارهای استخراج‌شده: " + "؛ ".join(profile["warnings"]))

    comments = prioritize_comments(professor.comments) or [professor.body]
    if slim:
        # مدل ضعیف: فقط چند نظر اولِ اولویت‌دار و کوتاه؛ متن کامل نظرها را
        # خلاصه‌ی تقطیرشده و شواهد قبلاً فشرده کرده‌اند.
        comments = [c[:SLIM_COMMENT_CHARS].rstrip() for c in comments[:SLIM_COMMENT_MAX]]
    body = "\n".join(f"- {c}" for c in comments if c.strip())
    return "\n".join(digest), body


def _evidence(
    store, name: str, max_items: int = MAX_EVIDENCE, max_chars: int = EVIDENCE_CHARS
) -> list[str]:
    """مهم‌ترین جمله‌های یک استاد، پیش از ریختن متن خام جلوی مدل.

    مدل‌های کوچک در متن بلند گم می‌شوند؛ اگر شواهد پررنگ را جدا و اول بدهیم،
    کیفیت قضاوتشان بالا می‌رود و توکن کمتری هم مصرف می‌شود.
    """
    professor = next((p for p in store.professors if p.name == name), None)
    if professor is None:
        return []
    keys = fallback._name_keys(store)
    scored: list[tuple[int, int, str]] = []
    for comment in professor.comments:
        if fallback._is_question(comment):
            continue
        # فقط بخشی از پیام که درباره‌ی همین استاد است حساب می‌شود
        owned = fallback._attributed(comment, keys, name).get(name, 0)
        if not owned:
            continue
        clean = " ".join(comment.split())[:max_chars].rstrip()
        if len(clean) < 12:
            continue
        scored.append((abs(owned), owned, clean))
    scored.sort(key=lambda item: item[0], reverse=True)

    seen: set[str] = set()
    picked: list[str] = []
    for _, score, text in scored:
        key = text[:40]
        if key in seen:
            continue
        seen.add(key)
        sign = "مثبت" if score > 0 else "منفی"
        picked.append(f"- [{sign}] {text}")
        if len(picked) >= max_items:
            break
    return picked


def build_deep_context(
    store, query: str, slim: bool = False, max_chars: int | None = None
) -> tuple[str, dict]:
    """زمینه برای مدل: خلاصه‌ی عددی + شواهد + جدول دروس + (در حالت کامل) متن نظرها.

    ``slim=True`` حالت مدل محلی ضعیف است: بودجه‌ی کوچک‌تر، شواهد و متن خامِ
    آخر سرِ هر استاد فقط چند مورد کوتاه. ترتیب بخش‌ها ثابت می‌ماند (حقایق
    ساخت‌یافته اول، خام آخر) تا بریدن بودجه و retry کوتاه دقیقاً همین‌ها را نگه دارد.
    """
    budget = (
        max_chars
        if max_chars is not None
        else (LOCAL_CONTEXT_CHARS if slim else DEEP_CONTEXT_CHARS)
    )
    named = _names_in_query(store, query)
    sections: list[tuple[str, str]] = []
    meta = {"professors": [], "courses": 0, "chars": 0, "slim": slim, "budget": budget}

    if named:
        digests, bodies = [], []
        for name in named:
            digest, body = _professor_block(store, name, slim=slim)
            if digest:
                digests.append(digest)
            if body:
                bodies.append(f"### {name}\n{body}")
        sections.append(("خلاصه‌ی عددی (این اعداد قابل استناد هستند)", "\n".join(digests)))

        meta["professors"] = named

    # جدول دروس همین استادها (یا درس پرسیده‌شده) — پیش از شواهد می‌آید تا با
    # بودجه‌ی کوچک (مدل ضعیف) هرگز زیر برشِ انتهایی حذف نشود: حقایق قطعی اول.
    lines: list[str] = []
    for name in named:
        lines.extend(fallback.courses_for_professor(store, name, limit=6))
    if not lines:
        rows = store.match_courses(store.keywords(query))
        lines = [store.format_course_row(row) for row in rows[:8]]
    if lines:
        sections.append(("ارائه‌های این ترم (از جدول رسمی)", "\n".join(lines)))
        meta["courses"] = len(lines)

    info = store.eligibility_info(query)
    if info:
        verdict = "مجاز است" if info["allowed"] else "مجاز نیست"
        sections.append(
            (
                "حکم قطعی مجاز بودن (از knowledge_base؛ این خط درست است)",
                f"«{info['course']}» برای ورودی {info['year']}: {verdict} — {info['reason']}",
            )
        )

    if named:
        evidence_lines: list[str] = []
        for name in named:
            items = _evidence(
                store,
                name,
                max_items=SLIM_EVIDENCE_MAX if slim else MAX_EVIDENCE,
                max_chars=SLIM_COMMENT_CHARS if slim else EVIDENCE_CHARS,
            )
            if items:
                evidence_lines.append(f"### {name}\n" + "\n".join(items))
        if evidence_lines:
            sections.append(
                (
                    "شواهد کلیدی (خلاصه‌ی ماشینی؛ برای قضاوت سریع از این شروع کن)",
                    "\n\n".join(evidence_lines),
                )
            )

    if not sections:
        # پرسش عمومی: کلیدواژه‌ای نزدیک‌ترین‌ها را می‌آوریم تا مدل دست خالی نماند.
        kws = store.keywords(query)
        for professor, _ in store.match_professors(kws)[:MAX_PROFESSORS]:
            digest, body = _professor_block(store, professor.name, slim=slim)
            if digest:
                sections.append(
                    (f"نزدیک‌ترین شناسنامه: {professor.name}", digest + "\n" + body[:1500])
                )

    distilled_text = distilled.compact_block(named)
    if distilled_text:
        sections.insert(
            0, ("خلاصه‌ی تقطیرشده و قابل استناد (از تحلیل آفلاین نظرات)", distilled_text)
        )

    # ادعاهای مستند با منبع/تاریخ/اطمینان و تعارض‌های آشکار؛ جایگزین دانش ساکن نیست،
    # مکمل آن است تا اطلاعات تازه بدون بازآموزی مدل در دسترس باشند.
    if CLAIM_RAG and named:
        try:
            from knowledge.rag import build_claim_context

            claim_context, claim_stats = build_claim_context(
                query,
                named,
                max_chars=min(CLAIM_RAG_CHARS, max(600, budget // 5 if slim else budget // 4)),
            )
            if claim_context:
                sections.insert(
                    1, ("ادعاهای مستند (منبع، تاریخ، اطمینان؛ تعارض‌ها دوطرفه)", claim_context)
                )
            meta["claim_rag"] = claim_stats
        except ImportError:
            meta["claim_rag"] = {"claims": 0, "conflicts": 0, "sources": []}

    # متن خام آخرین بخش است تا بریدن بودجه، حقایق ساختاریافته را حذف نکند.
    if named and bodies:
        sections.append(("متن کامل نظرات دانشجویان (بدون ویرایش)", "\n\n".join(bodies)))

    context = "\n\n".join(f"## {title}\n{body}" for title, body in sections)
    if len(context) > budget:
        context = context[:budget].rstrip() + "\n… (ادامه‌ی متن بریده شد)"
    meta["chars"] = len(context)
    return context, meta


# ---------------------------------------------------------------- اعتبارسنجی

TIME_RE = re.compile(r"\d{1,2}:\d{2}")
YEAR_RE = re.compile(r"\b(1[34]\d{2})\b")
SCORE_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(?:از|/)\s*10\b")
BIG_NUM_RE = re.compile(r"\b\d{3,}\b")
LATIN_RE = re.compile(r"[A-Za-z]{2,}")


def _ascii(text: str) -> str:
    """ارقام فارسی و عربی را به لاتین برمی‌گرداند تا مقایسه‌ی عددی امن باشد."""
    return re.sub(r"[ \t\u200c]+", " ", text.translate(fallback.TO_ASCII))


def verify_analysis_text(text: str, context: str) -> tuple[bool, str]:
    """آیا تحلیل مدل با داده سازگار است؟

    سخت‌گیری روی چیزهایی است که مدل کوچک زیاد می‌سازد و به تصمیم دانشجو آسیب
    می‌زند: ساعت کلاس، سال ورودی، امتیاز. شمارش‌های کوچک (تعداد نظر) آزادند،
    چون خودمان در «خلاصه‌ی عددی» به مدل داده‌ایم.
    """
    if not text.strip():
        return False, "خالی"
    # اگر داده داریم ولی مدل می‌گوید چیزی نیست ⇒ متناقض
    if "اطلاعات موجود نیست" in text and len(context) > 300:
        return False, "مدل گفت اطلاعاتی نیست، در حالی که داده هست"

    ctx = _ascii(context)
    out = _ascii(text)

    ctx_times = set(TIME_RE.findall(ctx))
    made_up_times = [t for t in TIME_RE.findall(out) if t not in ctx_times]
    if made_up_times:
        return False, f"ساعت ساختگی: {', '.join(made_up_times[:3])}"

    ctx_years = set(YEAR_RE.findall(ctx))
    made_up_years = [y for y in YEAR_RE.findall(out) if y not in ctx_years]
    if made_up_years:
        return False, f"سال ساختگی: {', '.join(made_up_years[:3])}"

    # امتیاز باید عیناً در داده باشد؛ «۴ از ۱۰» وقتی داده «۹.۶» دارد ساختگی است.
    for score in SCORE_RE.findall(out):
        variants = {score}
        if "." in score:
            variants.add(score.rstrip("0").rstrip("."))
        if not any(re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", ctx) for v in variants):
            return False, f"امتیاز ساختگی: {score}"

    # خروجی مدل باید فارسی باشد؛ حروف لاتین نشانه‌ی متن مخدوش است
    # (در اجرای واقعی «آذرaboالقاسمی» تولید شد).
    latin = LATIN_RE.findall(text)
    if latin:
        return False, f"خروجی غیرفارسی/مخدوش: {', '.join(latin[:3])}"

    fake_big = [n for n in BIG_NUM_RE.findall(out) if n not in ctx]
    if fake_big:
        return False, f"عدد بزرگ ناموجود در داده: {', '.join(fake_big[:3])}"

    if len(text.strip()) < 25:
        return False, "خیلی کوتاه"
    return True, "ok"


def _foreign_professor(
    store, text: str, context: str, allowed_names: list[str] | None = None
) -> str | None:
    """استادی که مدل نام برده ولی در پرسش/زمینه‌ی مجاز نیست (توهم هویتی).

    مدل‌های کوچک گاهی استادِ سؤال دیگری را وارد پاسخ می‌کنند؛ نام خانوادگی
    باید در همان زمینه‌ای باشد که جلوی مدل گذاشته‌ایم، وگرنه پاسخ رد است.
    اگر پرسش نام استاد(های) مشخصی را آورده باشد، نام استادهای دیگر هم بیگانه
    است؛ مثلاً پاسخ درباره‌ی «کاملیا دهقانی» نباید «دهقان چناری» را بیاورد،
    حتی اگر آن نام در متن خام زمینه باشد.
    """
    ntext = normalize(text)
    ncontext = normalize(context)
    allowed = set(allowed_names or [])
    for professor in store.professors:
        surname = normalize(professor.name).split()[-1:]  # آخرین توکن نام
        if not surname:
            continue
        surname = surname[0]
        if len(surname) < 4:
            continue
        # تطبیق واژه‌ی کامل تا «شهری» داخل «شهریه» خطا نشود.
        if not re.search(rf"(?<!\w){re.escape(surname)}(?!\w)", ntext):
            continue
        if allowed and professor.name not in allowed:
            return professor.name
        if surname not in ncontext:
            return professor.name
    return None


def _assess(
    text: str, context: str, store, allowed_names: list[str] | None = None
) -> tuple[bool, str]:
    """اعتبارسنجی کامل: عددسازی/زبان (verify) + نام استاد بیگانه."""
    ok, why = verify_analysis_text(text, context)
    if not ok:
        return ok, why
    foreign = _foreign_professor(store, text, context, allowed_names)
    if foreign:
        return False, f"نام استاد خارج از داده: {foreign}"
    return True, "ok"


# ---------------------------------------------------------------- اجرا


def _local_ready() -> bool:
    """آیا Ollama محلی در دسترس است و مدل تنظیم‌شده را دارد؟"""
    return llm.server_reachable(timeout=2) and llm.model_is_available(timeout=2)


def _uses_cloud(provider: str) -> bool:
    """آیا این درخواست از API (Dahl) می‌رود؟

    در حالت صریحِ محلی (UNCENSORED_LOCAL_ONLY=1) درخواست deep/local فقط محلی است؛ در حالت‌های
    قدیمی، اگر مدل محلی در دسترس نباشد و کلید API تنظیم شده باشد، از API استفاده می‌کند.
    """
    if provider == "api":
        return True
    if provider in ("deep", "local"):
        return not UNCENSORED_LOCAL_ONLY and api_llm.enabled() and not _local_ready()
    return False


def provider_label(provider: str) -> str:
    """برچسب عمومی برای نمایش؛ نام فنی مدل محلی در پیام کاربر نمی‌آید."""
    return api_llm.model_label() if _uses_cloud(provider) else "مدل هوش مصنوعی"


def _generate(provider: str, messages: list[dict]) -> str:
    """درخواست را به مدل محلی یا سرویس ابری می‌فرستد (یکسان‌سازی‌شده)."""
    if _uses_cloud(provider):
        return api_llm.generate(
            messages,
            max_tokens=api_llm.API_MAX_TOKENS,
            temperature=0.2,
            timeout=api_llm.API_TIMEOUT,
        )
    # مدل محلی ضعیف: پاسخ کوتاه‌تر و دمای پایین‌تر = سریع‌تر و وفادارتر به داده.
    # (این شاخه همان _generate قبلی است؛ امضا دست‌نخورده ماند تا صدا زننده‌ها
    # و تست‌هایشان نشکنند.)
    return llm.generate(
        messages,
        max_tokens=min(DEEP_MAX_TOKENS, LOCAL_MAX_TOKENS),
        num_ctx=min(DEEP_NUM_CTX, LOCAL_NUM_CTX),
        timeout=DEEP_TIMEOUT,
        temperature=0.1,
    )


def analyze(store, query: str, provider: str = "local") -> dict:
    """تحلیل کامل با مدل. خروجی همیشه یک dict است؛ خطا استثنا نمی‌دهد.

    provider: "local" = Ollama روی همان ماشین، "api" = سرویس سازگار با OpenAI.
    """
    # مسیر ابری زمینه‌ی کامل می‌گیرد؛ مدل محلی (معمولاً ضعیف/کند) زمینه‌ی باریک.
    slim = not _uses_cloud(provider)
    context, meta = build_deep_context(store, query, slim=slim)
    meta["provider"] = provider
    started = time.time()

    if not context.strip():
        return {
            "ok": False,
            "text": "",
            "reason": "برای این پرسش داده‌ای پیدا نشد",
            "model_failed": False,
            "elapsed": 0.0,
            "meta": meta,
            "raw": "",
            "provider": provider,
        }

    try:
        raw = _generate(provider, build_analysis_messages(query, context))
    except (llm.LLMError, api_llm.APIError) as exc:
        return {
            "ok": False,
            "text": "",
            "reason": str(exc),
            "model_failed": True,
            "elapsed": round(time.time() - started, 1),
            "meta": meta,
            "raw": "",
            "provider": provider,
        }
    except Exception as exc:
        return {
            "ok": False,
            "text": "",
            "reason": f"خطای پیش‌بینی‌نشده: {exc}",
            "model_failed": True,
            "elapsed": round(time.time() - started, 1),
            "meta": meta,
            "raw": "",
            "provider": provider,
        }

    text = fallback.sanitize_model_text(raw, allow_verdict=True, limit=2500)
    allowed_names = list(meta.get("professors") or []) or None
    ok, why = _assess(text, context, store, allowed_names)
    # آستانه‌ی retry برای زمینه‌ی باریک پایین‌تر است: اول زمینه حقایق ساخت‌یافته
    # (تقطیرشده/ادعا/عددی) است، پس بریدن سرِ زمینه دقیقاً آن‌ها را نگه می‌دارد.
    retry_threshold = 1800 if slim else 3000
    if not ok and len(context) > retry_threshold:
        # مدل کوچک گاهی در زمینهٔ بلند گم می‌شود؛ بدون تضعیف اعتبارسنجی،
        # یک بار با زمینهٔ کوتاه‌تر (حقایق ساختاریافته و ادعاهای مستند حفظ می‌شوند) تلاش می‌کنیم.
        try:
            short = context[:2000].rstrip() if slim else context[: len(context) // 2].rstrip()
            raw2 = _generate(provider, build_analysis_messages(query, short))
            text2 = fallback.sanitize_model_text(raw2, allow_verdict=True, limit=2500)
            ok2, why2 = _assess(text2, short, store, allowed_names)
            if ok2:
                raw, text, ok, why, context = raw2, text2, ok2, why2, short
        except (llm.LLMError, api_llm.APIError):
            pass
    result = {
        "ok": ok,
        "text": text if ok else "",
        "reason": why,
        "model_failed": False,
        "elapsed": round(time.time() - started, 1),
        "meta": meta,
        "raw": raw,
        "model": provider_label(provider),
        "provider": provider,
        "stats": dict(api_llm.LAST_STATS if _uses_cloud(provider) else llm.LAST_STATS),
    }
    return result
