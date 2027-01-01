"""
تست آفلاین: بدون نیاز به مدل و بدون بله.

1) اندازه‌ی زمینه و انتخاب بخش‌های مرتبط را بررسی می‌کند.
2) با یک سرور جعلی Ollama، مسیر کامل «درخواست → پاسخ» و مدیریت خطا را تست می‌کند.

اجرا:
    python tests/test_offline.py
"""

import json
import os
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    import pytest
except ImportError:  # pragma: no cover - the bot runner installs runtime deps only
    pytest = None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILS = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


if pytest is not None:

    @pytest.fixture(autouse=True)
    def custom_contract_checks_must_pass():
        """Bridge the legacy check() harness into pytest's failure reporting."""
        start = len(FAILS)
        yield
        failures = FAILS[start:]
        assert not failures, "Offline contract checks failed: " + ", ".join(failures)


# ---------------------------------------------------------------- 1) retrieval


def test_retrieval():
    print("\n[۱] لایه‌ی بازیابی (retrieval)")
    from retrieval import DataStore, estimate_tokens, keywords, normalize, prioritize_comments

    store = DataStore(".")
    check("جدول دروس بارگذاری شد", store.courses is not None and len(store.courses) > 50)
    check(
        "شناسنامه‌های استاد جدا شدند (حداقل ۳۵ مورد)",
        len(store.professors) >= 35,
        f"شد {len(store.professors)}",
    )
    check("نرمال‌سازی ی/ك", normalize("علي كريمي") == "علی کریمی")
    check("اعداد فارسی", "1403" in normalize("ورودی ۱۴۰۳"))
    check("حذف کلمات پوچ", "استاد" not in keywords("استاد ایزدیخواه چطوره"))

    cases = [
        ("بهینه سازی خطی برای ورودی ۱۴۰۳ مجازه؟", "بهینه سازی خطی", False),
        ("استاد ایزدیخواه چطوره؟", "ایزدیخواه", True),
        ("ساختمان داده و الگوریتم ها با همامی", "همامی", True),
        ("سلام", "", False),
    ]
    for query, expect, want_prof in cases:
        ctx, st = store.build_context(query)
        short_q = query[:38]
        check(f"زمینه زیر بودجه ({short_q})", st["chars"] <= 9000, f"{st['chars']} کاراکتر")
        check(f"زمینه معنادار است ({short_q})", st["tokens"] > 200, f"~{st['tokens']} توکن")
        check(f"توکن برآوردی منطقی ({short_q})", estimate_tokens(ctx) == st["tokens"])
        if expect:
            check(f"بخش مرتبط پیدا شد: {expect}", expect in ctx)
        if want_prof:
            check(f"شناسنامه‌ی {expect} آورده شد", expect in ctx and "نظرات دانشجویان" in ctx)
        else:
            check(f"شناسنامه‌ی بی‌ربط حذف شد ({short_q})", "نظرات دانشجویان" not in ctx)
    print("\n  [تمیزکاری نظرات (رگرسیون: استاد آذر ابوالقاسمی)]")
    prof = next((p for p in store.professors if "ابوالقاسمی" in p.norm_name), None)
    check("شناسنامه‌ی آذر ابوالقاسمی پیدا شد", prof is not None)
    if prof:
        check("پیام‌های لینکی حذف شدند", prof.dropped_comments >= 1, f"{prof.dropped_comments}")
        check("نظر مفید ثبت شده", len(prof.comments) >= 5, f"{len(prof.comments)}")
        joined = " ".join(prof.comments)
        check(
            "تبلیغ ربات/کانال حذف شد", "tahqiqat_bot" not in joined and "@unni_news" not in joined
        )
        check("لینک‌های t.me حذف شدند", "t.me/" not in joined)
        top = " ".join(prioritize_comments(prof.comments)[:3])
        check(
            "ارزیابی واقعی در صدر نظرات است",
            any(w in top for w in ("نمره", "ارفاق", "استاد خوبی", "اره", "اکی", "حضور")),
            top[:80],
        )

    q_prof = "استاد آذر ابوالقاسمی چطور استادی هستن"
    ctx, st = store.build_context(q_prof)
    check("برای سوال استادشناسی، قوانین ورودی‌ها حذف شد", "قوانین ورودی‌ها" not in ctx)
    check("دروس خود استاد آورده شد", "مبانی کارآفرینی" in ctx)
    check("ارزیابی واقعی به مدل می‌رسد", "ارفاق" in ctx or "استاد خوبی" in ctx)
    check("پرامپت کل کوچک است", st["tokens"] < 900, f"~{st['tokens']} توکن")
    check(
        "کلیدواژه‌های پوچ حذف شدند", "استادی" not in st["keywords"] and "هستن" not in st["keywords"]
    )

    q_course = "بهینه سازی خطی برای ورودی ۱۴۰۳ مجازه؟"
    ctx2, _ = store.build_context(q_course)
    check("برای سوال مجاز بودن، قوانین ورودی‌ها حاضر است", "قوانین ورودی‌ها" in ctx2)

    print("\n  [بررسی قطعی مجاز بودن درس]")
    truth = [
        ("آیا بهینه سازی خطی برای ورودی ۱۴۰۲ مجازه؟", "مجاز نیست"),
        ("بهینه سازی خطی برای ورودی ۱۴۰۳ مجازه؟", "مجاز است"),
        ("بهینه سازی خطی برای ورودی ۱۴۰۴ مجازه؟", "مجاز نیست"),
        ("ساختمان داده و الگوریتم ها برای ورودی ۱۴۰۴ مجازه؟", "مجاز است"),
        ("ساختمان داده و الگوریتم ها برای ورودی ۱۴۰۳ مجازه؟", "مجاز نیست"),
        ("مقدمه ای بر داده کاوی برای ورودی ۱۴۰۱ مجازه؟", "مجاز است"),
        ("استاد ایزدیخواه چطوره؟", ""),
    ]
    for q, want in truth:
        got = store.check_eligibility(q)
        check(
            f"{q[:45]} → {want or 'بدون حکم'}", (want in got) if want else got == "", got or "خالی"
        )
        if want:
            ctx, st = store.build_context(q)
            check(
                "حکم قطعی اول زمینه است", ctx.startswith("### پاسخ قطعی") and st["verdict"] == got
            )

    print("\n  [رگرسیون: نام درس در دانش‌نامه با جدول دروس یکی نیست]")
    for year, want in (("۱۴۰۳", "مجاز نیست"), ("۱۴۰۴", "مجاز است")):
        got_table = store.check_eligibility(
            f"ساختمان داده ها و الگوریتم ها برای ورودی {year} مجازه؟"
        )
        got_kb = store.check_eligibility(f"ساختمان داده و الگوریتم ها برای ورودی {year} مجازه؟")
        check(f"املای جدول دروس ({year}) → {want}", want in got_table, got_table)
        check(
            f"هر دو املا یک حکم می‌دهند ({year})",
            (want in got_table) == (want in got_kb),
            got_kb,
        )

    # بدون قانون سراسری درس، سال محدودیت باید از خودِ ارائه‌های بسته خوانده شود
    probe = DataStore(".")
    probe.entry_rules.pop("ساختمان داده ها و الگوریتم ها", None)
    probe_info = probe.eligibility_info("ساختمان داده ها و الگوریتم ها برای ورودی ۱۴۰۲ مجازه؟")
    probe_reason = (probe_info or {}).get("reason", "")
    check("دلیل محدودیت ردیفی سال دارد", "۱۴۰۴" in probe_reason, probe_reason or "خالی")

    print("  ℹ️  میانگین اندازه‌ی زمینه:", end=" ")
    sizes = [store.build_context(q)[1]["tokens"] for q, _, _ in cases]
    print(f"~{sum(sizes) // len(sizes)} توکن (سقف پنجره ۸۱۹۲)")


# ---------------------------------------------------------------- 2) ollama


class FakeOllama(BaseHTTPRequestHandler):
    mode = "ok"

    def log_message(self, *args):  # ساکت
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": "gemma3:4b"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/generate":
            return self._send(200, {"response": "ok", "done_reason": "stop"})
        if FakeOllama.mode == "500":
            return self._send(500, {"error": "boom"})
        assert body.get("model"), "مدل در payload نیست"
        return self._send(
            200,
            {
                "message": {"role": "assistant", "content": "نتیجه: مجاز است."},
                "done_reason": "stop",
            },
        )


def test_llm_client():
    print("\n[۲] کلاینت مدل (با سرور جعلی Ollama)")
    server = HTTPServer(("127.0.0.1", 0), FakeOllama)
    port = server.server_thread_port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    os.environ["OLLAMA_HOST"] = f"http://127.0.0.1:{port}"
    os.environ["MODEL_NAME"] = "gemma3:4b"
    import importlib

    import llm

    importlib.reload(llm)

    check("wait_for_server", llm.wait_for_server(timeout=5))
    check("model_is_available", llm.model_is_available())
    check("preload", llm.preload())

    out = llm.generate([{"role": "user", "content": "سلام"}])
    check("پاسخ مدل دریافت شد", out == "نتیجه: مجاز است.", out)

    FakeOllama.mode = "500"
    try:
        llm.generate([{"role": "user", "content": "سلام"}])
        check("خطای HTTP به LLMError تبدیل شد", False)
    except llm.LLMError as exc:
        check("خطای HTTP به LLMError تبدیل شد", "500" in str(exc), str(exc))
    FakeOllama.mode = "ok"

    os.environ["MODEL_NAME"] = "gemma3:1b-missing"
    importlib.reload(llm)
    check("مدل نصب‌نشده تشخیص داده شد", not llm.model_is_available())
    server.shutdown()


# ---------------------------------------------------------------- 3) prompts


def test_prompts():
    print("\n[۳] پرامپت و شکستن پیام")
    from prompts import SYSTEM_PROMPT, build_messages

    msgs = build_messages("سوال تست", "زمینه تست")
    check("نقش system و user درست است", [m["role"] for m in msgs] == ["system", "user"])
    check("زمینه در system جای‌گذاری شد", "زمینه تست" in msgs[0]["content"])
    check("قاعده‌ی ضدتوهم در پرامپت هست", "از خودت نساز" in SYSTEM_PROMPT)
    check("محدودیت طول در پرامپت هست", "حداکثر ۳ خط" in SYSTEM_PROMPT)
    check("طول پرامپت پایه < ۱۵۰۰ کاراکتر", len(SYSTEM_PROMPT) < 1500)

    import llm as _llm

    old_model, old_think = _llm.MODEL_NAME, _llm.THINK
    try:
        _llm.MODEL_NAME, _llm.THINK = "qwen3:4b", False
        check(
            "برای Qwen3، no_think تزریق می‌شود",
            build_messages("سوال", "زمینه")[1]["content"].endswith("/no_think"),
        )
        _llm.MODEL_NAME = "qwen2.5:7b"
        check(
            "برای Qwen2.5، no_think تزریق نمی‌شود",
            "/no_think" not in build_messages("سوال", "زمینه")[1]["content"],
        )
    finally:
        _llm.MODEL_NAME, _llm.THINK = old_model, old_think

    sys.argv = ["x"]
    import EntekhabVahedBot as bot

    parts = bot.split_message("خط\n" * 3000)
    check("متن بلند شکسته شد", len(parts) > 1, str(len(parts)))
    check("هر تکه ≤ ۴۰۰۰", all(len(p) <= 4000 for p in parts))
    check("بازسازی متن", "".join(parts).replace("\n", "") == ("خط" * 3000))
    check("متن کوتاه دست‌نخورده", bot.split_message("سلام") == ["سلام"])
    check("متن خالی", bot.split_message("") == [])


# ---------------------------------------------------------------- 3.5) fallback


def test_fallback():
    print("\n[۳.۵] پاسخ قطعی بدون مدل (fallback)")
    import fallback
    from retrieval import DataStore

    store = DataStore(".")

    verdict = fallback.answer(store, "بهینه سازی خطی برای ورودی ۱۴۰۴ مجازه؟")
    check("حکم مجاز بودن بدون مدل", verdict and "مجاز نیست" in verdict, str(verdict))

    card = fallback.answer(store, "استاد آذر ابوالقاسمی چطور استادی هستن")
    check("کارت استاد ساخته شد", card and "آذر ابوالقاسمی" in card)
    check(
        "پرسش ارزشیِ محاوره‌ای به‌عنوان سوال شناخته می‌شود",
        fallback._is_question("ارزش داره رحیمه نجات حذف کنم معادلات دیفرانسیل بردارم؟"),
    )
    casual = fallback.answer(
        store, "ارزش داره رحیمه نجات حذف کنم معادلات دیفرانسیل بردارم چون عاصیمان دیگه نیست؟"
    )
    check(
        "نام محاوره‌ای «رحیمه» به استاد رحیم می‌رسد",
        casual and "محمد رحیم" in casual,
        str(casual)[:160],
    )
    check("نمره‌دهی از فرم استخراج شد", "ارفاق" in card, card[:80])
    check("امتیازهای فرم استخراج شد", "۹.۶ از ۱۰" in card, card[:200])
    check(
        "نظر واقعی پیش از جمع‌بندی دیده می‌شود",
        card.startswith("👤") and card.index("💬 نظرهای واقعی") < card.index("🎯 جمع‌بندی آماری"),
    )
    # چند نظر واقعی باید عیناً نمایش داده شود، اما پرسش/اطلاعات شخصی نباید.
    prof = next(x for x in store.professors if "ابوالقاسمی" in x.norm_name)
    opinion = fallback._sample_opinions(prof.comments, professor_name=prof.name, store=store)
    check(
        "نظر واقعی از آرشیو نمایش داده شد",
        bool(opinion) and all(item in card for item in opinion),
        str(opinion),
    )
    check(
        "پرسش‌های آرشیو به‌عنوان نظر نمایش داده نشد",
        not any(c[:50] in card for c in prof.comments if fallback._is_question(c)),
    )
    check(
        "پیام‌های اطلاع‌رسانی/ثبت‌نام نقل‌قول نشده‌اند",
        "کد ارائه" not in card and "ترم تحصیلی" not in card and "#لینک" not in card,
    )
    check("لینک یا شناسه در کارت نظرها نیست", "t.me/" not in card and "@" not in card)
    check("درس این ترم اضافه شد", "مبانی کارآفرینی" in card)

    course = fallback.answer(store, "ساختمان داده و الگوریتم ها")
    check("فهرست دروس بدون مدل", course and "ساختمان داده" in course)

    check("سوال بی‌ربط ⇒ None", fallback.answer(store, "سلام") is None)

    # سنجش پاسخ سریع روی همان پرسش‌های مجموعه‌ی طلایی مدل.
    from retrieval import normalize

    with open("eval/golden.json", encoding="utf-8") as handle:
        golden = json.load(handle)["items"]
    fast_results = [(case, fallback.answer(store, case["query"]) or "") for case in golden]
    uncovered = [
        case["id"]
        for case, text in fast_results
        if not text or any(normalize(entity) not in normalize(text) for entity in case["entities"])
    ]
    check("حالت سریع برای پرسش‌های طلایی پاسخ مرتبط دارد", not uncovered, str(uncovered))
    check(
        "حالت سریع هر ۱۰ سناریوی مقایسه/استاد/درس را پوشش می‌دهد",
        len(fast_results) == len(golden) and all(text for _, text in fast_results),
        f"{sum(bool(text) for _, text in fast_results)}/{len(golden)}",
    )
    experience = fallback.answer(store, "کسی تجربه‌ای از منصف داره؟") or ""
    check(
        "«تجربه‌ای از منصف» با استادهای تصادفی مقایسه نمی‌شود",
        experience.startswith("👤 مرجان منصف") and "⚖️ مقایسه" not in experience,
    )
    schedule = fallback.answer(store, "ساختمان داده با همامی چه ساعتیه؟") or ""
    check(
        "سوال ساعت کلاس، فقط فهرست ارائه‌ها را می‌دهد",
        schedule.startswith("📚") and "💬 نظرهای واقعی" not in schedule,
    )
    class_list = fallback.answer(store, "کلاسهای غلامیان این ترم کدوماست؟") or ""
    check(
        "درخواست فهرست کلاس استاد، پاسخ را به کلاس‌ها محدود می‌کند",
        class_list.startswith("📚") and "💬 نظرهای واقعی" not in class_list,
    )
    professor_misses = []
    for teacher in store.professors:
        query = f"استاد {teacher.name.split()[-1]} چطوره؟"
        answer_text = fallback.answer(store, query) or ""
        if normalize(teacher.name) not in normalize(answer_text):
            professor_misses.append(teacher.name)
    check("آزمون پرسش استاد برای هر ۳۵ شناسنامه", not professor_misses, str(professor_misses[:5]))
    course_misses = []
    for course_name in dict.fromkeys(
        str(x).strip() for x in store.courses["نام درس"] if str(x).strip()
    ):
        answer_text = fallback.answer(store, f"{course_name} چه زمانی ارائه شده؟") or ""
        if normalize(course_name) not in normalize(answer_text):
            course_misses.append(course_name)
    check("آزمون زمان‌بندی برای هر ۴۰ نام درس", not course_misses, str(course_misses[:5]))

    # --- استاد + درس: فقط ارائه‌های همان درس
    both = fallback.answer(store, "ساختمان داده و الگوریتم ها با همامی چه زمانی ارائه شده؟")
    check(
        "پرسش استاد+درس فقط همان درس را می‌آورد",
        both and "ساختمان داده" in both and "اصول سیستم" not in both,
        str(both)[:120],
    )
    check(
        "سوال زمان‌بندی پاسخ کوتاه و ویژه‌ی کلاس می‌گیرد",
        both and both.startswith("📚") and "ساختمان داده" in both,
    )
    check("سوال صرفاً زمان‌بندی نقل‌قول‌های استادشناسی نمی‌آورد", both and "💬 نظرهای واقعی" not in both)

    # --- نام کوتاه/متفاوت درس در پرسش مجاز بودن
    alias = fallback.answer(store, "داده کاوی برای ورودی ۱۴۰۱")
    check(
        "نام کوتاه درس با قوانین تطبیق خورد",
        alias and "مقدمه ای بر داده کاوی" in alias and "مجاز است" in alias,
        str(alias)[:120],
    )

    # --- پرسش کاملاً بی‌ربط: پاسخ صریح، نه سکوت و نه درس اشتباه
    miss = fallback.answer(store, "تحقیق در عملیات ۱۴۰۴")
    check(
        "درس ناموجود ⇒ پاسخ «پیدا نکردم»",
        miss and "پیدا نکردم" in miss and "روش تحقیق" not in miss,
        str(miss)[:120],
    )
    check("ارقام پرسش در پاسخ فارسی شد", miss and "۱۴۰۴" in miss, str(miss)[:80])

    # --- مقایسه‌ی دو استاد (پرسش «فلانی یا فلانی؟»)
    cmp = fallback.answer(store, "غلامیان یا تهرانیان؟")
    check("پرسش مقایسه ⇒ پاسخ مقایسه‌ای", cmp and cmp.startswith("⚖️"), str(cmp)[:80])
    check("مقایسه به نتیجه می‌رسد", cmp and "🎯 نتیجه:" in cmp and "غلامیان" in cmp)
    check(
        "ترتیب پرسش در مقایسه حفظ شد",
        cmp and cmp.index("محمد غلامیان") < cmp.index("ابوالفضل تهرانیان"),
        str(cmp)[:120],
    )
    check(
        "مقایسه رأی مستقیم آرشیو را نشان می‌دهد", cmp and "مقایسه‌های مستقیم" in cmp, str(cmp)[:200]
    )
    # مقایسه هم باید نظر واقعیِ پالایش‌شده‌ی هر استاد را به‌عنوان شاهد نشان دهد.
    check(
        "مقایسه نقل‌قول واقعی را به‌عنوان شاهد می‌آورد",
        "💬 “" in cmp and "عین متن" not in cmp,
        str(cmp)[-500:],
    )
    check(
        "مقایسه نقل‌قول را کوتاه نگه می‌دارد",
        all(len(line) <= 240 for line in cmp.splitlines() if "💬 “" in line),
    )

    # --- وقتی فقط یکی از دو استاد داده دارد، صریح گفته می‌شود
    uneven = fallback.answer(store, "همامی یا رحیم")
    check(
        "مقایسه با داده‌های تازه صادق است",
        uneven and "محمد همامی" in uneven and "محمد رحیم" in uneven,
        str(uneven)[:160],
    )

    # --- نسبت‌دادن هر بند پیام به استاد خودش (نه به صاحب شناسنامه)
    keys = fallback._name_keys(store)
    mixed = fallback._attributed(
        "غلامیان درست تر نمره میده ولی تهرانیان تاس میندازه",
        keys,
        "سهیلا دهقان چناری",
    )
    check(
        "بند مثبت به غلامیان و بند منفی به تهرانیان رسید",
        mixed.get("محمد غلامیان", 0) > 0 and mixed.get("ابوالفضل تهرانیان", 0) < 0,
        str(mixed),
    )

    # --- نگهبان ضدتوهم با خروجی واقعی مدل محلی (تست رگرسیون)
    ctx_time, _ = store.build_context(
        "ساختمان داده و الگوریتم ها برای ورودی ۱۴۰۴ با همامی چه زمانی ارائه شده؟"
    )
    ok, why = fallback.verify_model_text("همامی: یکشنبه ۱۷:۴۰ تا ۱۹:۲۰", ctx_time)
    check("ساعت ساختگی گرفته شد", not ok and "17:40" in why, why)
    ok, why = fallback.verify_model_text("سه شنبه ۱۰:۳۰ تا ۱۲:۱۵", ctx_time)
    check("ساعت ناموجود گرفته شد", not ok and "12:15" in why, why)
    ok, _ = fallback.verify_model_text("یکشنبه از 14:20 تا 17:40", ctx_time)
    check("ساعت درست رد نشد", ok)

    ctx_prof, _ = store.build_context("استاد آذر ابوالقاسمی چطور استادی هستن")
    ok, why = fallback.verify_model_text("این مورد در اطلاعات موجود نیست.", ctx_prof)
    check("ادعای «اطلاعاتی نیست» رد شد", not ok, why)
    ok, why = fallback.verify_model_text("ظرفیت کلاس ۱۲۰ نفر است.", ctx_prof)
    check("عدد ساختگی گرفته شد", not ok and "120" in why, why)
    ok, _ = fallback.verify_model_text(
        "استاد خوبی است؛ نمره‌دهی با ارفاق و حضور و غیاب مهم است.", ctx_prof
    )
    check("خلاصه‌ی درست رد نشد", ok)

    # پاکسازی خروجی مدل
    check("حکم بی‌ربط مدل حذف شد", "نتیجه" not in fallback.sanitize_model_text("نتیجه: مجاز است"))
    check(
        "حکم مرتبط مدل حفظ شد",
        "نتیجه" in fallback.sanitize_model_text("نتیجه: مجاز است", allow_verdict=True),
    )


# ---------------------------------------------------------------- 4) end-to-end


class FakeChat:
    type = "private"

    def __init__(self):
        self.actions = []

    async def send_action(self, action):
        self.actions.append(action)


class FakePlaceholder:
    """همان چیزی که بله از reply_text برمی‌گرداند (پیام جدا و قابل حذف)."""

    def __init__(self, text):
        self.text = text
        self.deleted = 0

    async def delete(self):
        self.deleted += 1

    async def edit_text(self, text, *a, **kw):
        self.text = text
        self.edited = True
        return self


class FakeMessage:
    def __init__(self, text, chat=None):
        self.text = text
        self.chat = chat or FakeChat()
        self.reply_to_message = None
        self.from_user = types.SimpleNamespace(id=7)
        self.message_id = 500
        self.chat_id = 100
        self.sent = []
        self.placeholders = []
        self.markups = []

    async def reply_text(self, text, *a, **kw):
        ph = FakePlaceholder(text)
        self.placeholders.append(ph)
        self.sent.append(text)
        self.markups.append(kw.get("reply_markup"))
        return ph

    @property
    def answers(self):
        return [p.text for p in self.placeholders[1:]]

    async def delete(self):
        self.deleted += 1


def test_end_to_end():
    print("\n[۴] مسیر کامل هندلر بله (تحلیل خودکار، مدل جعلی)")
    import asyncio
    import types

    import EntekhabVahedBot as bot

    old_provider = bot.analysis_provider
    old_run_deep = bot.run_deep
    ctx = types.SimpleNamespace(bot=types.SimpleNamespace(id=1, username="amoozeshbot"))
    try:
        # ۱) هیچ مدلی در دسترس نیست ⇒ پاسخ قطعیِ داده‌محور بدون مدل فرستاده می‌شود
        bot.analysis_provider = lambda: None

        def run_deep_must_not_run(*_a, **_kw):
            raise AssertionError("بدون مدل نباید تحلیل اجرا شود")

        bot.run_deep = run_deep_must_not_run
        msg_fast = FakeMessage("استاد آذر ابوالقاسمی چطور استادی هستن")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg_fast), ctx))
        check(
            "بدون مدل، پاسخ قطعی آرشیو فرستاده شد",
            "ابوالقاسمی" in msg_fast.sent[-1]
            and msg_fast.sent[-1] != bot.MODEL_UNAVAILABLE_MESSAGE,
            str(msg_fast.sent),
        )
        check(
            "پیام «در حال تحلیل» ساخته نشد",
            all(not ph.text.startswith("⏳") for ph in msg_fast.placeholders),
            str([ph.text[:30] for ph in msg_fast.placeholders]),
        )
        check(
            "هیچ دکمه‌ی inline (تحلیل/API/لغو) زیر پاسخ نیست",
            all(not hasattr(m, "inline_keyboard") for m in msg_fast.markups if m is not None),
            str(msg_fast.markups),
        )

        # ۲) تحلیل خودکار: هر پیام بدون هیچ انتخابی تحلیل می‌شود
        bot.analysis_provider = lambda: "api"
        queries = []

        async def fake_run_deep(store, query, provider="api", user_id=None):
            queries.append((query, provider))
            return bot.compose_deep_text(
                {
                    "ok": True,
                    "text": (
                        "نتیجه: بین این دو، غلامیان انتخاب کم‌ریسک‌تری است.\n"
                        "• چند نفر می‌گویند درست‌تر نمره می‌دهد.\n"
                        "• تهرانیان به شانسی‌بودن سوال‌ها متهم شده."
                    ),
                    "provider": provider,
                    "model": "test/model-1",
                },
            )

        bot.run_deep = fake_run_deep
        msg = FakeMessage("برای ترم بعد چه انتظاری می‌تونم از انتخاب واحد داشته باشم؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg), ctx))
        reply = msg.answers[-1]
        check(
            "تحلیل خودکار اجرا شد",
            queries == [("برای ترم بعد چه انتظاری می‌تونم از انتخاب واحد داشته باشم؟", "api")],
            str(queries),
        )
        check(
            "پاسخ با عنوان تحلیل شروع می‌شود",
            reply.startswith("🤖 تحلیل با مدل هوش مصنوعی"),
            reply[:60],
        )
        check("تحلیل مدل در پاسخ هست", "کم‌ریسک‌تری" in reply)
        check("quick answer ضمیمه نشد", "📊 داده‌ی پایه" not in reply and "🎯 حکم داده" not in reply)
        check("نام فنی مدل به کاربر نشان داده نمی‌شود", "test/model-1" not in reply)
        check(
            "منوی پایین چت (کلید ویس) همراه پاسخ است",
            msg.markups[-1] is not None and not hasattr(msg.markups[-1], "inline_keyboard"),
        )

        # ۳) مدل خطا داد ⇒ پاسخ معتبر داده بدون سروصدا رد نمی‌شود
        async def failing_run_deep(store, query, provider="api", user_id=None):
            return bot.compose_deep_text(
                {"ok": False, "text": "", "reason": "کلید نامعتبر", "model_failed": True}
            )

        bot.run_deep = failing_run_deep
        msg_err = FakeMessage("استاد محمدی چطوره؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg_err), ctx))
        check(
            "خطای مدل ⇒ quick answer فرستاده نشد و پیام خطا رسید",
            msg_err.answers[-1].startswith("⚠️") and "محمدی" not in msg_err.answers[-1],
            msg_err.answers[-1][:80],
        )

        # ۴) مدل چیزی نداد ⇒ پیام خطای صریح، نه سکوت و نه quick answer
        async def empty_run_deep(*_a, **_kw):
            return "⚠️ تحلیل با مدل ممکن نشد (پاسخ خالی)."

        bot.run_deep = empty_run_deep
        msg5 = FakeMessage("سیب زمینی چند؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg5), ctx))
        check(
            "پرسش بی‌داده پیام خطا گرفت",
            "⚠️" in msg5.answers[-1] and "🎯" not in msg5.answers[-1],
            str(msg5.answers),
        )

        # تحلیل خودکار دوباره وصل می‌شود تا مسیر گروه هم همان را ببیند.
        bot.run_deep = fake_run_deep

        # ۵) در گروه بدون منشن و بدون ریپلای ساکت است
        msg3 = FakeMessage("سلام بچه‌ها")
        msg3.chat.type = "group"
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg3), ctx))
        check("در گروه بدون منشن ساکت است", msg3.sent == [] and msg3.placeholders == [])

        # ۶) با منشن تحلیل می‌کند
        queries.clear()
        msg4 = FakeMessage("@amoozeshbot سلام")
        msg4.chat.type = "supergroup"
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg4), ctx))
        check("در گروه با منشن جواب می‌دهد", bool(msg4.answers), str(msg4.sent))
        check("منشن از متن پرسش حذف شد", queries and queries[0][0] == "سلام", str(queries))
    finally:
        bot.analysis_provider = old_provider
        bot.run_deep = old_run_deep


# ---------------------------------------------------------------- 3.7) حالت مدل


class FakeCallbackQuery:
    """همان چیزی که بله هنگام کلیک دکمه می‌دهد."""

    def __init__(self, data, message=None):
        self.data = data
        self.message = message or FakeMessage("پاسخ قبلی")
        self.answered = 0
        self.edits = []

    async def answer(self, *a, **kw):
        self.answered += 1

    async def edit_message_text(self, text, *a, **kw):
        self.edits.append(text)
        return FakePlaceholder(text)


def test_deep_mode():
    print("\n[۳.۷] حالت تحلیل با مدل (deep)")

    import deep
    import llm
    from retrieval import DataStore

    store = DataStore(".")

    # --- زمینه: متن کامل، نه زمینه‌ی بریده‌ی ۴۰۰۰ کاراکتری
    # این تست قرارداد «حالت کامل» را می‌سنجد؛ بودجه‌ی محیط اجرا (مثلاً
    # DEEP_CONTEXT_CHARS=7000 در workflow ربات) نباید انتظارش را عوض کند.
    ctx, meta = deep.build_deep_context(store, "غلامیان یا تهرانیان؟", max_chars=14000)
    check(
        "زمینه‌ی حالت مدل هر دو استاد را دارد",
        "محمد غلامیان" in ctx and "ابوالفضل تهرانیان" in ctx,
        str(meta),
    )
    check("خلاصه‌ی عددی قابل استناد هست", "نظر مثبت:" in ctx and "نظر منفی:" in ctx)
    gholamian = next(x for x in store.professors if "غلامیان" in x.norm_name)
    longest = max(gholamian.comments, key=len)
    check("متن کامل نظرها (بدون بریدن ۹۰۰ کاراکتری) رسیده", longest[:80] in ctx, longest[:60])
    check("ردیف‌های درس این ترم هم هست", "مبانی آنالیز عددی" in ctx)

    # --- اعتبارسنجی تحلیل
    good = (
        "نتیجه: بین این دو، غلامیان انتخاب کم‌ریسک‌تری است.\n"
        "• چند نفر می‌گویند درست‌تر نمره می‌دهد.\n"
        "• تهرانیان به شانسی‌بودن سوال‌ها متهم شده.\n"
        "• هر دو نقد جدی گرفته‌اند؛ برای تصمیم نهایی ساعت کلاس را ببین."
    )
    ok, why = deep.verify_analysis_text(good, ctx)
    check("تحلیل معتبر پذیرفته شد", ok, why)

    bad_time, why = deep.verify_analysis_text("کلاس او شنبه ۲۱:۴۵ است.", ctx)
    check("ساعت ساختگی در تحلیل رد شد", not bad_time and "21:45" in why, why)

    bad_score, why = deep.verify_analysis_text("امتیاز او ۴.۴ از 10 است.", ctx)
    check("امتیاز ساختگی رد شد", not bad_score and "4.4" in why, why)

    bad_year, why = deep.verify_analysis_text("این درس برای ورودی ۱۳۹۹ است.", ctx)
    check("سال ساختگی رد شد", not bad_year and "1399" in why, why)

    check("تحلیل خالی رد شد", deep.verify_analysis_text("  ", ctx)[0] is False)

    # در اجرای واقعی مدل «آذرaboالقاسمی» تولید کرد ⇒ خروجی مخدوش پذیرفته نشود
    mixed_script, why = deep.verify_analysis_text(
        "استاد آذرaboالقاسمی خوب استادی هست و نمره‌دهی دست بازی دارد.", ctx
    )
    check("خروجی مخدوش (لاتین وسط فارسی) رد شد", not mixed_script and "abo" in why, why)

    # --- اجرا با مدل جعلی
    original = llm.generate
    try:
        llm.generate = lambda messages, **kw: good
        result = deep.analyze(store, "غلامیان یا تهرانیان؟")
        check("تحلیل مدل با موفقیت ساخته شد", result["ok"], result["reason"])
        check(
            "زمینه‌ی کامل به مدل داده شد (num_ctx بزرگ‌تر)",
            result["meta"]["chars"] > 2000,
            str(result["meta"]),
        )

        llm.generate = lambda messages, **kw: "کلاس او شنبه ۲۱:۴۵ است."
        result = deep.analyze(store, "استاد غلامیان")
        check("تحلیل ساختگی قبول نشد", not result["ok"], result["reason"])

        def boom(*a, **kw):
            raise llm.LLMError("Ollama قطع است")

        llm.generate = boom
        result = deep.analyze(store, "استاد غلامیان")
        check(
            "خطای مدل در تحلیل مدیریت شد",
            not result["ok"] and result["model_failed"],
            str(result["reason"]),
        )

        llm.generate = lambda messages, **kw: "نتیجه"
        result = deep.analyze(store, "سیب زمینی چند؟")
        check(
            "پرسش بی‌داده بدون صدا زدن مدل رد شد",
            not result["ok"] and not result["model_failed"],
            result["reason"],
        )
    finally:
        llm.generate = original


# ---------------------------------------------------------------- 4.1) تحلیل خودکار ابری


def test_api_analysis_end_to_end():
    print("\n[۴.۱] تحلیل خودکار با سرویس ابری (بدون دکمه و بدون دستور)")
    import asyncio
    import threading
    import types

    import api_llm
    import EntekhabVahedBot as bot

    server = HTTPServer(("127.0.0.1", 0), FakeOpenAI)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    old = (
        api_llm.API_BASE_URL,
        api_llm.API_KEY,
        api_llm.API_MODEL,
        api_llm.CLOUD_API_ENABLED,
    )
    old_analysis = bot.AI_ANALYSIS
    FakeOpenAI.mode = "ok"
    api_llm.API_BASE_URL = f"http://127.0.0.1:{port}"
    api_llm.API_KEY = "test-key"
    api_llm.API_MODEL = "test/model-1"
    api_llm.CLOUD_API_ENABLED = True
    bot.AI_ANALYSIS = True
    try:
        ctx = types.SimpleNamespace(bot=types.SimpleNamespace(id=1, username="b"))

        # ۱) یک پرسش آزاد ⇒ یک تحلیل کامل با مدل، بدون کلیک روی دکمه
        msg = FakeMessage("به نظرت برای مبانی آنالیز ریاضی چه استادی بهتر است؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg), ctx))
        reply = msg.answers[-1]
        check("پیام معمولی خودکار تحلیل شد", "🤖 تحلیل با مدل هوش مصنوعی" in reply, reply[:60])
        check("خروجی، تحلیل مدل است", "کم‌ریسک‌تری" in reply)
        check("quick answer ضمیمه نشد", "📊 داده‌ی پایه" not in reply and "🎯 حکم داده" not in reply)
        check("نام فنی مدل نمایش داده نمی‌شود", "test/model-1" not in reply)
        check(
            "هیچ دکمه‌ی inline ساخته نشد",
            all(not hasattr(m, "inline_keyboard") for m in msg.markups if m is not None),
        )

        # ۲) خطای سرویس ⇒ پیام خطا، نه quick answer
        FakeOpenAI.mode = "401"
        msg_err = FakeMessage("به نظرت برای مبانی آنالیز ریاضی چه استادی بهتر است؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg_err), ctx))
        err_reply = msg_err.answers[-1]
        check("خطای سرویس پیام خطا داد", err_reply.startswith("⚠️"), err_reply[:80])
        check(
            "پیام خطای خام سرویس به کاربر نشان داده نمی‌شود",
            "401" not in err_reply and "کلید نامعتبر" not in err_reply,
            err_reply[:120],
        )
        FakeOpenAI.mode = "ok"

        # ۳) بدون کلید (و بدون Ollama) ⇒ پیام در دسترس نبودن مدل، نه quick answer
        api_llm.API_KEY = ""
        msg_nb = FakeMessage("استاد ابوالقاسمی")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg_nb), ctx))
        nb_reply = msg_nb.answers[-1]
        check("بدون کلید quick answer فرستاده نشد", "ابوالقاسمی" not in nb_reply, nb_reply[:80])
        check("بدون کلید پیام در دسترس نبودن مدل آمد", nb_reply == bot.MODEL_UNAVAILABLE_MESSAGE)
    finally:
        (
            api_llm.API_BASE_URL,
            api_llm.API_KEY,
            api_llm.API_MODEL,
            api_llm.CLOUD_API_ENABLED,
        ) = old
        bot.AI_ANALYSIS = old_analysis
        server.shutdown()


# ---------------------------------------------------------------- 5) گردش‌کارها


def test_workflows():
    print("\n[۵] گردش‌کارهای Actions (تحلیل مدل‌محور و polling مداوم)")
    import pathlib

    yml = pathlib.Path(".github/workflows/bot.yml").read_text(encoding="utf-8")
    check("ربات روی runner مهمان GitHub اجرا می‌شود", "runs-on: ubuntu-latest" in yml)
    check(
        "اجرای ربات به runner شخصی گره نخورده است",
        "runs-on: [self-hosted, amoozesh-bot]" not in yml,
    )
    check(
        "مدل محلی پیش‌فرض qwen3:4b و قابل انتخاب از اجرای دستی (fallback: gemma3:4b)",
        "MODEL_NAME: ${{ inputs.model || 'qwen3:4b' }}" in yml
        and "default: qwen3:4b" in yml
        and "gemma3:4b" in yml
        and "ollama-${{ inputs.model || 'qwen3:4b' }}" in yml,
    )
    check(
        "تحلیل خودکار با مدل روشن است و هیچ حالت انتخابی نمانده",
        'AI_ANALYSIS: "1"' in yml
        and "MODEL_ONLY" not in yml
        and "DEEP_MODE" not in yml
        and "MODEL_SUMMARY" not in yml,
    )
    check(
        "ذخیره‌سازی state و مجوز نوشتن از workflow حذف شده است",
        "bot-state" not in yml and "contents: write" not in yml,
    )
    check(
        "هیچ کلید API ابری به ربات داده نمی‌شود",
        "OPENROUTER_API_KEY" not in yml
        and "DAHL_API_KEY" not in yml
        and "ENABLE_CLOUD_API" not in yml,
    )
    check("مدل محلی برای اجراهای بعدی cache می‌شود", "actions/cache@v4" in yml)
    check("تست آفلاین مسیر را نمی‌بندد (ربات همیشه بالا می‌آید)", "continue-on-error: true" in yml)
    check(
        "اجرای مکرر زمان‌بندی‌شده تا وقتی یکی در حال اجراست، بعدی در صف بماند",
        "'*/15 * * * *'" in yml,
    )
    check(
        "هر اجرا اجرای بعدی را صف می‌کند تا ربات بدون وابستگی به cron پیوسته بماند",
        "gh workflow run bot.yml --ref main" in yml and "actions: write" in yml,
    )
    check(
        "مهلت از ابتدای job حساب می‌شود و با حاشیه از سقف ۶ ساعته کمتر است",
        "JOB_STARTED_AT=$(date +%s)" in yml
        and 'BOT_RUN_MINUTES: "325"' in yml
        and 'BOT_JOB_MINUTES: "345"' in yml
        and "timeout-minutes: 355" in yml,
    )
    check(
        "push روی main نمونه‌ی قدیمی را فوراً جایگزین می‌کند و cron آن را قطع نمی‌کند",
        "branches: [main]" in yml
        and "cancel-in-progress: ${{ github.event_name == 'push' }}" in yml,
    )
    check(
        "آماده‌سازی مدل از اسکریپت دائمی runner استفاده می‌کند",
        "bash scripts/ensure_ollama_model.sh" in yml,
    )
    check(
        "مدل محلی پیش از اجرای ربات آماده می‌شود",
        "Ensure local AI model is available" in yml
        and "bash scripts/ensure_ollama_model.sh" in yml,
    )

    helper = pathlib.Path("scripts/ensure_ollama_model.sh").read_text(encoding="utf-8")
    check("پیش از دانلود، وجود مدل بررسی می‌شود", 'ollama show "$MODEL_NAME"' in helper)
    check(
        "حافظه و دیسک runner بررسی می‌شوند", "MIN_MEMORY_GIB" in helper and "MIN_DISK_GIB" in helper
    )
    check("مدل فقط یک‌بار دانلود می‌شود", 'ollama pull "$MODEL_NAME"' in helper)

    for name in ("model-check.yml", "deep-check.yml"):
        text = pathlib.Path(f".github/workflows/{name}").read_text(encoding="utf-8")
        check(
            f"{name}: مدل محلی روی runner اجرا می‌شود",
            "runs-on: [self-hosted, amoozesh-bot]" in text
            and "bash scripts/ensure_ollama_model.sh" in text,
        )


# ---------------------------------------------------------------- 3.8) API


class FakeOpenAI(BaseHTTPRequestHandler):
    """سرور جعلی سازگار با OpenAI (همان چیزی که OpenRouter برمی‌گرداند)."""

    mode = "ok"
    last_body = None
    last_auth = None

    def log_message(self, *args):  # ساکت
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        FakeOpenAI.last_body = body
        FakeOpenAI.last_auth = self.headers.get("Authorization")
        if FakeOpenAI.mode == "401":
            return self._send(401, {"error": {"message": "invalid key"}})
        if FakeOpenAI.mode == "empty":
            return self._send(200, {"choices": []})
        return self._send(
            200,
            {
                "model": body.get("model"),
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "نتیجه: غلامیان انتخاب کم‌ریسک‌تری است برای این درس.",
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )


def test_api_provider():
    print("\n[۳.۸] ارائه‌دهنده‌ی API (سرور جعلی سازگار با OpenAI)")
    import api_llm
    import deep

    old_local_only = deep.UNCENSORED_LOCAL_ONLY
    deep.UNCENSORED_LOCAL_ONLY = False  # این تست مسیر قدیمیِ fallback ابری را پوشش می‌دهد.
    server = HTTPServer(("127.0.0.1", 0), FakeOpenAI)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    old = (
        api_llm.API_BASE_URL,
        api_llm.API_KEY,
        api_llm.API_MODEL,
        api_llm.CLOUD_API_ENABLED,
    )
    api_llm.API_BASE_URL = f"http://127.0.0.1:{port}"
    api_llm.API_KEY = "test-key"
    api_llm.API_MODEL = "test/model-1"
    try:
        check("شناسه‌ی پیش‌فرض Dahl معتبر است", "DeepSeek-V4-Flash" in old[2])
        check("پیش‌فرض محلی: کلید به‌تنهایی API را فعال نمی‌کند", not api_llm.enabled())
        api_llm.CLOUD_API_ENABLED = True
        check("با فعال‌سازی صریح و کلید، API برای تست فعال است", api_llm.enabled())

        text = api_llm.generate([{"role": "user", "content": "سلام"}])
        check("پاسخ API دریافت شد", "غلامیان" in text, text[:60])
        check(
            "کلید در هدر Authorization رفت",
            FakeOpenAI.last_auth == "Bearer test-key",
            str(FakeOpenAI.last_auth),
        )
        check(
            "مدل در درخواست ارسال شد", (FakeOpenAI.last_body or {}).get("model") == "test/model-1"
        )
        check(
            "آمار مصرف ثبت شد",
            api_llm.LAST_STATS.get("provider") == "api"
            and api_llm.LAST_STATS.get("eval_count") == 30,
            str(api_llm.LAST_STATS),
        )

        FakeOpenAI.mode = "401"
        try:
            api_llm.generate([{"role": "user", "content": "x"}])
            check("کلید نامعتبر خطا داد", False)
        except api_llm.APIError as exc:
            check("کلید نامعتبر خطا داد", "کلید" in str(exc), str(exc))

        FakeOpenAI.mode = "empty"
        try:
            api_llm.generate([{"role": "user", "content": "x"}])
            check("پاسخ خالی خطا داد", False)
        except api_llm.APIError as exc:
            check("پاسخ خالی خطا داد", "خالی" in str(exc), str(exc))
        FakeOpenAI.mode = "ok"

        api_llm.API_KEY = ""
        check("بدون کلید، API غیرفعال است", not api_llm.enabled())
        try:
            api_llm.generate([{"role": "user", "content": "x"}])
            check("بدون کلید درخواستی نمی‌رود", False)
        except api_llm.APIError as exc:
            check("بدون کلید درخواستی نمی‌رود", "تنظیم نشده" in str(exc), str(exc))

        # --- مسیر تحلیل با API در deep.py (اعتبارسنجی هم اجرا می‌شود)
        import deep
        import llm
        from retrieval import DataStore

        api_llm.API_KEY = "test-key"
        old_ollama_host = llm.OLLAMA_HOST
        llm.OLLAMA_HOST = "http://127.0.0.1:9"  # مطمئن شویم Ollama محلی در دسترس نیست
        store = DataStore(".")
        result = deep.analyze(store, "غلامیان یا تهرانیان؟", provider="api")
        check("تحلیل با API ساخته شد", result["ok"], result["reason"])
        check("برچسب مدل از API می‌آید", result["model"] == "test/model-1", result["model"])
        check("provider در خروجی ثبت شد", result["provider"] == "api")

        # مسیر «تحلیل با مدل» (deep) هم با کلید API، از همان API استفاده می‌کند.
        deep_via_api = deep.analyze(store, "غلامیان یا تهرانیان؟", provider="deep")
        check("تحلیل با مدل از طریق API ساخته شد", deep_via_api["ok"], deep_via_api["reason"])
        check(
            "برچسب مدل در مسیر deep از API می‌آید",
            deep_via_api["model"] == "test/model-1",
            deep_via_api["model"],
        )
        check("provider در مسیر deep حفظ شد", deep_via_api["provider"] == "deep")

        FakeOpenAI.mode = "401"
        failed = deep.analyze(store, "غلامیان یا تهرانیان؟", provider="api")
        check(
            "خطای API به شکست مدل تبدیل شد",
            not failed["ok"] and failed["model_failed"],
            failed["reason"],
        )
        FakeOpenAI.mode = "ok"
    finally:
        (
            api_llm.API_BASE_URL,
            api_llm.API_KEY,
            api_llm.API_MODEL,
            api_llm.CLOUD_API_ENABLED,
        ) = old
        llm.OLLAMA_HOST = old_ollama_host
        deep.UNCENSORED_LOCAL_ONLY = old_local_only
        server.shutdown()


# ---------------------------------------------------------------- 3.95) تحلیل بدون محدودیت کاربری


def test_analysis_has_no_user_limit():
    print("\n[۳.۹۵] تحلیل خودکار بدون محدودیت تعداد")
    import asyncio
    import types

    import api_llm
    import EntekhabVahedBot as bot

    old_api_key = api_llm.API_KEY
    old_cloud_enabled = api_llm.CLOUD_API_ENABLED
    old_run_deep = bot.run_deep
    old_provider = bot.analysis_provider
    api_llm.API_KEY = "test-key"
    api_llm.CLOUD_API_ENABLED = True

    calls = []

    async def fake_run_deep(_store, query, provider="api", user_id=None):
        calls.append(query)
        return "🤖 تحلیل با مدل هوش مصنوعی\n\nتحلیل بدون محدودیت"

    bot.run_deep = fake_run_deep
    bot.analysis_provider = lambda: "api"
    try:
        check("تحلیل خودکار روشن است", bot.AI_ANALYSIS is True)
        check("موتور تحلیل انتخاب شد", bot.analysis_provider() == "api")
        # سه پرسش متوالی ⇒ سه تحلیل؛ هیچ سقفی وجود ندارد.
        for _ in range(3):
            message = FakeMessage("به نظرت برای مبانی آنالیز ریاضی چه استادی بهتر است؟")
            asyncio.run(
                bot.handle_message(
                    types.SimpleNamespace(message=message),
                    types.SimpleNamespace(bot=types.SimpleNamespace(id=1, username="b")),
                )
            )
            check(
                "تحلیل حتی پس از تحلیل قبلی هم اجرا می‌شود",
                message.answers[-1].endswith("تحلیل بدون محدودیت")
                or "تحلیل" in message.answers[-1],
                message.answers[-1][:60],
            )
        check("همه‌ی پرسش‌ها تحلیل شدند", len(calls) == 3, str(len(calls)))
    finally:
        bot.run_deep = old_run_deep
        bot.analysis_provider = old_provider
        api_llm.API_KEY = old_api_key
        api_llm.CLOUD_API_ENABLED = old_cloud_enabled


# ---------------------------------------------------------------- 3.96) مجموعه‌ی طلایی


def test_golden_eval():
    print("\n[۳.۹۶] سنجش کیفیت با مجموعه‌ی طلایی")
    import importlib.util
    import json

    with open("eval/golden.json", encoding="utf-8") as handle:
        cases = json.load(handle)["items"]
    check("مجموعه‌ی طلایی خوانده شد", len(cases) >= 8, str(len(cases)))
    check("هر مورد شناسه و پرسش دارد", all(c.get("id") and c.get("query") for c in cases))
    check(
        "هم پرسش مقایسه‌ای دارد هم استادشناسی",
        any(c["kind"] == "compare" for c in cases) and any(c["kind"] == "prof" for c in cases),
    )

    spec = importlib.util.spec_from_file_location("eval_deep", "scripts/eval_deep.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    ok_result = {
        "ok": True,
        "reason": "ok",
        "elapsed": 1.0,
        "text": "نتیجه: غلامیان بهتر است.\n• دلیل",
    }
    bad_result = {"ok": True, "reason": "ok", "elapsed": 1.0, "text": "غلامیان خوب است"}

    case = {"id": "x", "query": "غلامیان یا تهرانیان؟", "entities": ["غلامیان"]}
    check("پاسخ درست قبول می‌شود", mod.score_case(case, ok_result)["passed"])
    check("پاسخ بدون «نتیجه:» رد می‌شود", not mod.score_case(case, bad_result)["passed"])
    check(
        "نبود موجودیت رد می‌شود",
        not mod.score_case({"id": "y", "entities": ["تهرانیان"]}, ok_result)["passed"],
    )
    check(
        "متن ممنوع رد می‌کند",
        not mod.score_case({"id": "z", "entities": ["غلامیان"], "forbid": ["بهتر است"]}, ok_result)[
            "passed"
        ],
    )


def isolate_environment() -> None:
    """تست‌ها نباید به کلید API واقعی وابسته باشند."""
    os.environ.pop("API_KEY", None)
    os.environ.pop("DAHL_API_KEY", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ["ENABLE_CLOUD_API"] = "0"
    os.environ.pop("GITHUB_TOKEN", None)
    os.environ.pop("GITHUB_REPOSITORY", None)


def test_always_reply_guards():
    """ربات هرگز بی‌پاسخ نمی‌ماند: خطا، پیام کهنه‌ی صف، و retry در polling."""
    print("\n[۶] نگهبان‌های «همیشه جواب بده»")
    import asyncio
    import types
    from datetime import datetime, timedelta

    import EntekhabVahedBot as bot

    old_analysis = bot.AI_ANALYSIS
    old_baseline = bot.PENDING_BASELINE
    old_drop = bot.DROP_PENDING
    old_after = bot.REPLACEMENT_AFTER_SECONDS
    try:
        # تحلیل خاموش برای این تست تا خطاها فقط از مسیر پاسخ‌دهی دیده شوند
        bot.AI_ANALYSIS = False
        ctx = types.SimpleNamespace(bot=types.SimpleNamespace(id=1, username="amoozeshbot"))

        # الف) خطای داخل build_context ⇒ on_error پیام جایگزین می‌فرستد (سکوت = خطا)
        class BrokenStore:
            def build_context(self, query):
                raise RuntimeError("boom")

        real_store = bot.STORE
        bot.STORE = BrokenStore()
        msg = FakeMessage("استاد غلامیان کی هست؟")
        asyncio.run(bot.handle_message(types.SimpleNamespace(message=msg), ctx))
        # پاسخ جایگزین در sent است (در مسیر factی placeholder نیامده که answers از آن جدا شود).
        check("خطای context پاسخ جایگزین داد (سکوت نبود)", bool(msg.sent), str(msg.sent))
        bot.STORE = real_store

        asyncio.run(bot.on_error(types.SimpleNamespace(message=msg), ctx))  # نباید استثنا بدهد
        check("on_error خودش استثنا نمی‌دهد", True)

        # ب) پیام کهنه‌ی صف: با خط مبنا و عمر بالای آستانه ⇒ متن جایگزین
        bot.PENDING_BASELINE = 100
        bot.REPLACEMENT_AFTER_SECONDS = 600
        old = datetime.now().astimezone() - timedelta(seconds=7200)
        msg_old_obj = types.SimpleNamespace(date=old)
        upd_old = types.SimpleNamespace(update_id=50, message=msg_old_obj)
        # update_id پایین‌تر از خط مبنا ولی عمر زیاد ⇒ پیام جایگزین
        check("پیام صف کهنه تشخیص داده شد", bot.is_replacement_update(upd_old, ctx))
        # پیام تازه (عمر کم) ⇒ پردازش عادی
        fresh = datetime.now().astimezone()
        upd_fresh = types.SimpleNamespace(update_id=150, message=types.SimpleNamespace(date=fresh))
        check("پیام تازه عادی پردازش می‌شود", not bot.is_replacement_update(upd_fresh, ctx))
        bot.PENDING_BASELINE = None
        check("بدون خط مبنا پیام کهنه با عمر بررسی می‌شود", bot.is_replacement_update(upd_old, ctx))

        # ج) polling با تلاش دوباره — FakeApplication دو بار خطا می‌دهد بعد تمیز برمی‌گردد
        calls = {"n": 0}

        class Flaky:
            def run_polling(self, **kw):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise RuntimeError("network down")
                return None

        delays_seen = []
        orig_sleep = bot.time.sleep
        bot.time.sleep = lambda s: delays_seen.append(s)
        try:
            bot._run_polling_with_retries(Flaky(), attempts=5)
            check("polling پس از خطا دوباره تلاش کرد", calls["n"] == 3, str(calls))
            check("تاخیر retry اعمال شد", bool(delays_seen), str(delays_seen))
        finally:
            bot.time.sleep = orig_sleep

        # د) DROP_PENDING پیش‌فرض خاموش است
        check("پیش‌فرض: پیام صف دور ریخته نمی‌شود", bot.DROP_PENDING is False)
    finally:
        bot.AI_ANALYSIS = old_analysis
        bot.PENDING_BASELINE = old_baseline
        bot.DROP_PENDING = old_drop
        bot.REPLACEMENT_AFTER_SECONDS = old_after


if __name__ == "__main__":
    isolate_environment()
    test_retrieval()
    test_llm_client()
    test_prompts()
    test_fallback()
    test_deep_mode()
    test_end_to_end()
    test_api_analysis_end_to_end()
    test_api_provider()
    test_analysis_has_no_user_limit()
    test_golden_eval()
    test_workflows()
    test_always_reply_guards()
    print("\n" + ("✅ همه تست‌ها پاس شد." if not FAILS else f"❌ {len(FAILS)} تست ناموفق: {FAILS}"))
    sys.exit(1 if FAILS else 0)
