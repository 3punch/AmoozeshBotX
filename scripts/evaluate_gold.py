#!/usr/bin/env python3
"""مجموعه‌ی طلایی (gold) و ارزیابی مسیر قطعی بدون مدل.

سؤال‌ها از روی داده‌ی خام تولید می‌شوند (ستون‌های courses.xlsx و فهرست
اساتید professors.txt) و پاسخِ درست هم از همان داده‌ی خام خوانده می‌شود،
نه از موتور پاسخ‌گو — پس این ارزیابی چرخه‌ای نیست.

دسته‌ها:
- fact_time / fact_exam / fact_units: زمان کلاس، زمان امتحان، تعداد واحد درس
- opinion_general: «استاد X چطوره؟» باید قطعی جواب بگیرد و نام استاد + چارچوب
  آرشیو را داشته باشد.
- opinion_aspect: «نمره‌دهی X چطوره؟» باید قطعی جواب بگیرد.
- compare: «X یا Y؟» باید مقایسه‌ی قطعی برگرداند.
- residual: گفت‌وگو/سؤال آزاد باید به مدل واگذار شود (None).

خروجی: نرخ پوشش قطعی، دقت هر دسته و میانگین زمان پاسخ قطعی.
"""

from __future__ import annotations

import argparse
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import fallback  # noqa: E402
from retrieval import DataStore, normalize  # noqa: E402

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _norm_numbers(text: str) -> str:
    return normalize(text).translate(FA_DIGITS)


def _surname(name: str) -> str:
    return normalize(name).split()[-1] if normalize(name).split() else name


def _time_tokens(text: str) -> list[str]:
    """روز هفته + همه‌ی ساعت‌های HH:MM متن (قالب چاپی پاسخ ساعت‌ها را نگه می‌دارد)."""
    weekday = normalize(text).split()[0] if normalize(text).split() else ""
    times = re.findall(r"\d{1,2}:\d{2}", text)
    return ([weekday] if weekday else []) + times


def _exam_tokens(text: str) -> list[str]:
    """تاریخ شمسی + ساعت‌های امتحان."""
    date = re.search(r"\d{4}/\d{1,2}/\d{1,2}", text)
    tokens = [date.group(0)] if date else []
    return tokens + re.findall(r"\d{1,2}:\d{2}", text)


def build_gold(store: DataStore, sample: int, seed: int) -> list[dict]:
    rng = random.Random(seed)  # noqa: S311 - نمونه‌برداری gold، نه امنیتی
    gold: list[dict] = []

    rows = store.courses.to_dict("records")
    rng.shuffle(rows)
    seen_courses: set[str] = set()
    for row in rows:
        if len(seen_courses) >= sample:
            break
        course = str(row.get("نام درس") or "").strip()
        professor = str(row.get("استاد") or "").strip()
        if not course or course in seen_courses:
            continue
        seen_courses.add(course)
        timing = str(row.get("زمان\u200cبندی تشکیل کلاس") or "").strip()
        exam = str(row.get("زمان امتحان") or "").strip()
        units = row.get("تعداد واحد نظری")
        practical = row.get("تعداد واحد عملی")
        # سؤال زمان/امتحان با نام استاد مشخص می‌شود تا ابهام نام درس
        # («احتمال ۱» در برابر «مبانی احتمال») gold را خراب نکند؛ این‌ها
        # باید ۱۰۰٪ درست جواب بگیرند.
        if timing and timing != "-" and professor:
            gold.append(
                {
                    "category": "fact_time",
                    "question": f"{course} با {professor} چه زمانی برگزار می‌شود؟",
                    "expect_contains": _time_tokens(timing),
                }
            )
        if exam and exam != "-" and professor:
            gold.append(
                {
                    "category": "fact_exam",
                    "question": f"امتحان {course} با {professor} کی هست؟",
                    "expect_contains": _exam_tokens(exam),
                }
            )

        def _units_value(value) -> float:
            if value is None or str(value) in ("", "-", "nan"):
                return 0.0
            return float(value)

        theory, applied = _units_value(units), _units_value(practical)
        if theory + applied > 0:
            # پاسخ واحد نظری و عملی را جدا می‌گوید؛ دست‌کم بخش اصلی باید باشد.
            expected_units = int(theory) if theory > 0 else int(applied)
            gold.append(
                {
                    "category": "fact_units",
                    "question": f"{course} چند واحده؟",
                    "expect_contains": [f"{expected_units} واحد"],
                }
            )

    professors = [p.name for p in store.professors]
    token_counts: dict[str, int] = {}
    for name in professors:
        for token in set(normalize(name).split()):
            token_counts[token] = token_counts.get(token, 0) + 1

    def ask_name(name: str) -> str:
        # توکنِ مشترک («پور»، «زاده») در نام چند استاد هست ⇒ نام کامل پرسیده شود.
        return name if token_counts.get(_surname(name), 0) > 1 else _surname(name)

    for name in professors:
        gold.append(
            {
                "category": "opinion_general",
                "question": f"استاد {ask_name(name)} چطوره؟",
                "expect_contains": [_surname(name), "آرشیو"],
            }
        )
        gold.append(
            {
                "category": "opinion_aspect",
                "question": f"نمره‌دهی {ask_name(name)} چطوره؟",
                "expect_contains": [_surname(name)],
            }
        )

    rng.shuffle(professors)
    for first, second in zip(professors[::2], professors[1::2], strict=False):
        gold.append(
            {
                "category": "compare",
                "question": f"{ask_name(first)} یا {ask_name(second)}؟",
                "expect_contains": [_surname(first), _surname(second), "مقایسه"],
            }
        )

    residual_questions = (
        "سلام",
        "به نظرت برای ترم بعد چه پیشنهادی داری؟",
        "استاد محمدی چطوره؟",
        "غلامیان رو دیدم امروز",
        "ممنونم از زحمتت",
    )
    gold.extend(
        {"category": "residual", "question": q, "expect_contains": []} for q in residual_questions
    )
    return gold


def evaluate(store: DataStore, gold: list[dict]) -> dict:
    stats: dict[str, dict] = {}
    failures: list[dict] = []
    total_time = 0.0
    handled_time = 0.0
    handled_count = 0

    for item in gold:
        start = time.perf_counter()
        answer = fallback.fact_answer(store, item["question"]) or fallback.opinion_answer(
            store, item["question"]
        )
        elapsed = time.perf_counter() - start
        total_time += elapsed

        cat = stats.setdefault(item["category"], {"n": 0, "handled": 0, "correct": 0})
        cat["n"] += 1
        expected = item["expect_contains"]

        if item["category"] == "residual":
            ok = answer is None
            if ok:
                cat["correct"] += 1
            else:
                failures.append({**item, "got": (answer or "")[:120], "why": "باید به مدل می‌رفت"})
            continue

        if answer is None:
            failures.append({**item, "got": "", "why": "بی‌پاسخ ماند (مدل لازم شد)"})
            continue
        cat["handled"] += 1
        handled_count += 1
        handled_time += elapsed
        norm_answer = _norm_numbers(answer)
        missing = [e for e in expected if _norm_numbers(e) not in norm_answer]
        if missing:
            failures.append({**item, "got": answer[:160], "why": f"گمشده: {missing}"})
        else:
            cat["correct"] += 1

    return {
        "stats": stats,
        "failures": failures,
        "avg_ms_all": total_time / max(len(gold), 1) * 1000,
        "avg_ms_handled": handled_time / max(handled_count, 1) * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--sample", type=int, default=40, help="تعداد ردیف درس برای factها")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--show-failures", type=int, default=15)
    args = parser.parse_args()

    store = DataStore(args.root)
    gold = build_gold(store, sample=args.sample, seed=args.seed)
    result = evaluate(store, gold)
    stats = result["stats"]

    print(f"مجموع سؤال‌های gold: {len(gold)}")
    print(f"{'دسته':<18} {'تعداد':>6} {'قطعی':>6} {'درست':>6} {'دقت':>8}")
    for cat in sorted(stats):
        s = stats[cat]
        accuracy = s["correct"] / s["n"] if s["n"] else 0.0
        print(f"{cat:<18} {s['n']:>6} {s['handled']:>6} {s['correct']:>6} {accuracy:>8.1%}")
    total_n = sum(s["n"] for s in stats.values())
    total_correct = sum(s["correct"] for s in stats.values())
    print(
        f"{'همه':<18} {total_n:>6} {'':>6} {total_correct:>6} {total_correct / max(total_n, 1):>8.1%}"
    )
    print(
        f"میانگین زمان پاسخ قطعی: {result['avg_ms_handled']:.1f}ms (همه: {result['avg_ms_all']:.1f}ms)"
    )

    for failure in result["failures"][: args.show_failures]:
        print(f"\n✗ [{failure['category']}] {failure['question']}")
        print(f"  علت: {failure['why']}")
        if failure["got"]:
            print(f"  پاسخ: {failure['got'][:140]}")

    fact_cats = ("fact_time", "fact_exam", "fact_units")
    fact_ok = all(
        stats.get(c, {"n": 1, "correct": 0})["correct"] == stats.get(c, {"n": 0})["n"]
        for c in fact_cats
    )
    if not fact_ok:
        raise SystemExit("سؤال‌های fact باید ۱۰۰٪ درست باشند")
    if result["failures"]:
        print(f"\n⚠️ {len(result['failures'])} شکست در gold (factها سالم‌اند)")


if __name__ == "__main__":
    main()
