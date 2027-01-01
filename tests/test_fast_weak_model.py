"""مسیر سریع قطعی (بدون مدل) + حالت slim مدل محلی ضعیف.

قصد: سؤال factی و نظریِ پاسخ‌پذیر فوری و قطعی از داده جواب بگیرد و مدل صدا زده
نشود؛ فقط سؤال آزادِ باقی‌مانده با مدل تحلیل شود، آن هم با زمینه‌ی باریک/
پرامپت ساخت‌یافته و خروجی کوتاه.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import deep
import EntekhabVahedBot as bot
import fallback


class _Placeholder:
    async def delete(self) -> bool:
        return True


class _Message:
    def __init__(self, text: str) -> None:
        self.text = text
        self.sent: list[str] = []
        self.from_user = SimpleNamespace(id=7)

    async def reply_text(self, text: str, **kwargs):
        self.sent.append(text)
        return _Placeholder()

    @property
    def chat(self):
        return SimpleNamespace(type="private", id=100, send_action=lambda *_a, **_k: _done())


async def _done():
    return True


def _context():
    return SimpleNamespace(
        bot=SimpleNamespace(username="amoozeshbot", id=99), user_data={}, args=[]
    )


def _run(query: str):
    message = _Message(query)
    asyncio.run(bot._handle_message_inner(SimpleNamespace(message=message), _context()))
    return message


# ---------------------------------------------------------------- fact bypass


def test_fact_answer_eligibility_without_model() -> None:
    text = fallback.fact_answer(bot.STORE, "بهینه سازی خطی برای ورودی ۱۴۰۴ مجازه؟")
    assert text and "مجاز نیست" in text


def test_fact_answer_opinion_is_not_fact() -> None:
    # لایه‌ی fact برای نظر None می‌دهد، ولی لایه‌ی opinion قطعی جواب دارد.
    assert fallback.fact_answer(bot.STORE, "استاد همامی چطوره؟") is None
    assert fallback.opinion_answer(bot.STORE, "استاد همامی چطوره؟")


def test_fact_answer_comparison_is_not_fact() -> None:
    assert fallback.fact_answer(bot.STORE, "غلامیان یا تهرانیان؟") is None
    assert fallback.opinion_answer(bot.STORE, "غلامیان یا تهرانیان؟")


def test_fact_answer_greeting_goes_to_model() -> None:
    # گفت‌وگوی عادی («سلام») طبق قرارداد قبلی مسیر مدل را می‌رود، نه bypass.
    assert fallback.fact_answer(bot.STORE, "سلام") is None


def test_eligibility_question_never_calls_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)

    def run_deep_must_not_run(*_args, **_kwargs):
        raise AssertionError("fact questions must bypass the model")

    monkeypatch.setattr(bot, "run_deep", run_deep_must_not_run)
    message = _run("بهینه سازی خطی برای ورودی ۱۴۰۴ مجازه؟")
    assert "مجاز نیست" in message.sent[-1]
    assert bot.MODEL_UNAVAILABLE_MESSAGE not in message.sent[-1]


def test_schedule_question_never_calls_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)

    def run_deep_must_not_run(*_args, **_kwargs):
        raise AssertionError("schedule questions must bypass the model")

    monkeypatch.setattr(bot, "run_deep", run_deep_must_not_run)
    text = fallback.fact_answer(bot.STORE, "ساختمان داده با همامی چه زمانی ارائه شده؟")
    assert text and "همامی" in text
    message = _run("ساختمان داده با همامی چه زمانی ارائه شده؟")
    assert "همامی" in message.sent[-1]


def test_opinion_question_uses_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: "local")
    calls: list[str] = []

    async def fake_run_deep(store, query, provider="local", user_id=None):
        calls.append(query)
        return bot.compose_deep_text({"ok": True, "text": "نتیجه: نظرات مثبت است."})

    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    message = _run("استاد همامی چطوره؟")
    assert calls == ["استاد همامی چطوره؟"]
    assert message.sent[-1].startswith(bot.ANALYSIS_HEADER)


def test_comparison_question_uses_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: "local")
    calls: list[str] = []

    async def fake_run_deep(store, query, provider="local", user_id=None):
        calls.append(query)
        return bot.compose_deep_text({"ok": True, "text": "نتیجه: غلامیان بهتر است."})

    monkeypatch.setattr(bot, "run_deep", fake_run_deep)
    message = _run("غلامیان یا تهرانیان؟")
    assert calls == ["غلامیان یا تهرانیان؟"]
    assert message.sent[-1].startswith(bot.ANALYSIS_HEADER)


def test_invalid_model_output_falls_back_to_archive(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: "local")

    async def bad_run_deep(*_args, **_kwargs):
        return bot.compose_deep_text(
            {"ok": False, "text": "", "reason": "نامعتبر", "model_failed": False}
        )

    monkeypatch.setattr(bot, "run_deep", bad_run_deep)
    message = _run("استاد همامی چطوره؟")
    assert "همامی" in message.sent[-1]
    assert bot.NO_VALID_ANALYSIS_MESSAGE not in message.sent[-1]


def test_opinion_about_unknown_professor_needs_model(monkeypatch) -> None:
    monkeypatch.setattr(bot, "analysis_provider", lambda: None)
    message = _run("استاد محمدی چطور استادی است؟")
    assert message.sent[-1] == bot.MODEL_UNAVAILABLE_MESSAGE


def test_aspect_question_uses_verified_claims() -> None:
    text = fallback.opinion_answer(bot.STORE, "نمره‌دهی غلامیان چطوره؟")
    assert text and "غلامیان" in text and "نظر" in text


def test_opinion_answer_abstains_without_opinion_intent() -> None:
    assert fallback.opinion_answer(bot.STORE, "غلامیان رو دیدم امروز") is None
    assert fallback.opinion_answer(bot.STORE, "سلام") is None


def test_partial_name_opinion_questions_are_answered_without_model() -> None:
    # «کاملیا دهقانی» بخشی از نام «کاملیا دهقانی کهنه شهری» است و قبلاً به مدل می‌رفت.
    for query in (
        "کاملیا دهقانی چطوره",
        "کاملیا دهقانی چه جوریه",
        "کاملیا دهقانی چه استادیه",
        "راجب کاملیا دهقانی بگو",
    ):
        text = fallback.opinion_answer(bot.STORE, query)
        assert text and "کاملیا دهقانی کهنه شهری" in text
        # نظرهای اشتباهی که «شهریه» را به فامیل «شهری» چسبانده بودند نباید بیایند.
        assert "شهریه" not in text
        assert "مهندسی شهرسازی" not in text


def test_full_name_detection_accepts_partial_name() -> None:
    assert deep._names_in_query(bot.STORE, "کاملیا دهقانی چطوره") == ["کاملیا دهقانی کهنه شهری"]


def test_suffix_h_does_not_match_common_words() -> None:
    # «شهریه» واژه‌ی «شهری» نیست؛ ولی «غلامیانه» همان «غلامیان» است.
    assert fallback._mentions("شهریه ثابت", "شهری") == -1
    assert fallback._mentions("غلامیانه خوبه", "غلامیان") >= 0


def test_profile_ignores_other_professors_forms() -> None:
    profile = fallback.professor_profile(bot.STORE, "کاملیا دهقانی کهنه شهری")
    assert profile is not None
    # فرم‌های استادشناسی استادهای دیگر (شهرسازی) نباید امتیاز او را بسازند.
    assert "مهندسی شهرسازی" not in " ".join(
        profile.get("warnings", []) + profile.get("strengths", [])
    )
    assert profile["scores"] == {}


# ---------------------------------------------------------------- slim context


GOOD = (
    "نتیجه: بر اساس نظرات ثبت‌شده، تجربهٔ دانشجویان دربارهٔ این استاد "
    "متفاوت است و جزئیات مستند در داده‌ها آمده است."
)


def test_local_analysis_uses_slim_context_and_short_output(monkeypatch) -> None:
    captured: dict = {}

    def fake_generate(messages, **kwargs):
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return GOOD

    monkeypatch.setattr(deep.llm, "generate", fake_generate)
    result = deep.analyze(bot.STORE, "استاد غلامیان چطوره؟", provider="local")

    assert result["ok"], result["reason"]
    assert result["meta"]["slim"] is True
    assert result["meta"]["chars"] <= deep.LOCAL_CONTEXT_CHARS
    # مدل ضعیف: پاسخ کوتاه + دمای پایین + پنجره‌ی کوچک‌تر
    assert captured["kwargs"]["max_tokens"] <= deep.LOCAL_MAX_TOKENS
    assert captured["kwargs"]["temperature"] <= 0.1
    assert captured["kwargs"]["num_ctx"] <= deep.LOCAL_NUM_CTX
    system = captured["messages"][0]["content"]
    assert "عدد را فقط کپی کن" in system
    assert "نتیجه:" in system


def test_slim_context_keeps_structured_facts() -> None:
    ctx, meta = deep.build_deep_context(bot.STORE, "غلامیان یا تهرانیان؟", slim=True)
    assert meta["slim"] is True
    assert len(ctx) <= deep.LOCAL_CONTEXT_CHARS + 30  # + نشانه‌ی بریده‌شدن
    assert "نظر مثبت:" in ctx and "نظر منفی:" in ctx  # خلاصه‌ی عددی
    assert "مبانی آنالیز عددی" in ctx  # ردیف درس این ترم


def test_full_context_still_has_raw_comments() -> None:
    ctx, _meta = deep.build_deep_context(bot.STORE, "غلامیان یا تهرانیان؟")
    gholamian = next(x for x in bot.STORE.professors if "غلامیان" in x.norm_name)
    longest = max(gholamian.comments, key=len)
    assert longest[:80] in ctx


def test_ambiguous_surname_not_assigned_to_one_professor() -> None:
    from knowledge.claims import _canon_entity

    names = {"سهیلا دهقان چناری", "کاملیا دهقانی کهنه شهری"}
    assert _canon_entity("دهقان", names) is None
    assert _canon_entity("دهقان چناری", names) == "سهیلا دهقان چناری"
    assert _canon_entity("کاملیا دهقانی", names) == "کاملیا دهقانی کهنه شهری"


def test_kamlia_context_has_no_daghani_chenari_data() -> None:
    ctx, meta = deep.build_deep_context(
        bot.STORE, "کاملیا دهقانی کهنه شهری چطور استادی است؟", slim=True
    )
    assert meta["professors"] == ["کاملیا دهقانی کهنه شهری"]
    assert "دهقان چناری" not in ctx
    assert "۸ صبح شنبه" not in ctx
    assert "مهربونه" in ctx


def test_other_professor_name_is_rejected_for_single_professor_query() -> None:
    ctx, _ = deep.build_deep_context(
        bot.STORE, "کاملیا دهقانی کهنه شهری چطور استادی است؟", slim=True
    )
    text = "نتیجه: نظرها کم ولی مثبت است.\n• دهقان چناری خیلی خوب است."
    ok, why = deep._assess(text, ctx, bot.STORE, ["کاملیا دهقانی کهنه شهری"])
    assert not ok and "خارج از داده" in why


def test_foreign_professor_is_rejected() -> None:
    ctx, _ = deep.build_deep_context(bot.STORE, "استاد غلامیان چطوره؟", slim=True)
    # استادی را پیدا کن که نام خانوادگی‌اش در این زمینه نیست.
    from retrieval import normalize

    nctx = normalize(ctx)
    foreign = next(
        p.name
        for p in bot.STORE.professors
        if len(normalize(p.name).split()[-1]) >= 4 and normalize(p.name).split()[-1] not in nctx
    )
    surname = normalize(foreign).split()[-1]
    text = f"نتیجه: استاد {surname} بسیار سخت‌گیر است و نمره‌دهی سختی دارد و کلاسش پرسروصداست."
    assert deep._foreign_professor(bot.STORE, text, ctx) == foreign
    ok, why = deep._assess(text, ctx, bot.STORE)
    assert not ok and "خارج از داده" in why


def test_retry_with_short_context_for_weak_model(monkeypatch) -> None:
    seen: list[int] = []

    def fake_generate(provider, messages):
        seen.append(len(messages[0]["content"]))
        if len(seen) == 1:
            return "نتیجه: ساعت ۱۲:۳۴ کلاس است و امتیاز ۱۹ از ۱۰ دارد"
        return GOOD

    monkeypatch.setattr(deep, "_generate", fake_generate)
    result = deep.analyze(bot.STORE, "استاد غلامیان چطوره؟", provider="local")
    assert len(seen) == 2
    assert result["ok"], result.get("reason")
    assert seen[1] < seen[0]
