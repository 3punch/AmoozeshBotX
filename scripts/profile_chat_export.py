"""پروفایل آماری یک اکسپورت چت (تلگرام) بدون افشای متن/هویت — فقط شمارش.

روی فایل خام (مثلاً همان result.json ‏۶۰ مگابایتی گروه علوم کامپیوتر) اجرا می‌شود
و گزارش JSON می‌سازد: تعداد پیام، بازه‌ی تاریخ، تعداد کاربران یکتا (فقط شمارش)،
توزیع استاد/درس‌های پرمنشن، و اینکه چند پیام نظرِ نامزدِ استادشناسی هنوز در
professors.txt نیست. هیچ نام کاربر یا متن پیام در خروجی نمی‌آید.

مصرف:
    python scripts/profile_chat_export.py --export /path/result.json --out /tmp/report.json
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import fallback  # noqa: E402
from knowledge.conversation import text_of  # noqa: E402
from retrieval import DataStore, normalize  # noqa: E402


def _iter_messages(path: Path):
    """پیام‌ها را جریانی می‌خواند؛ اگر ijson نباشد با json.load کامل (فایل‌های تا ~۱۰۰MB)."""
    try:
        import ijson

        with path.open("rb") as handle:
            yield from ijson.items(handle, "messages.item")
    except ImportError:
        data = json.loads(path.read_text(encoding="utf-8"))
        yield from data.get("messages", [])


def profile(export: Path, root: Path) -> dict:
    store = DataStore(str(root))
    course_names = []
    profs_xlsx: list[str] = []
    if store.courses is not None:
        course_names = sorted(
            {str(x).strip() for x in store.courses.get("نام درس", []) if str(x).strip()}
        )
        profs_xlsx = sorted(
            {str(x).strip() for x in store.courses.get("استاد", []) if str(x).strip()}
        )

    surname_map: dict[str, list[str]] = collections.defaultdict(list)
    for name in {p.name for p in store.professors} | set(profs_xlsx):
        toks = normalize(name).split()
        if toks:
            surname_map[toks[-1]].append(name)

    course_tokens = {c: normalize(c).split() for c in course_names}
    token_to_courses: dict[str, list[str]] = collections.defaultdict(list)
    for course, toks in course_tokens.items():
        for tok in set(toks):
            token_to_courses[tok].append(course)

    existing_norm = {normalize(c) for p in store.professors for c in p.comments}

    total = with_text = replies = total_chars = 0
    types: collections.Counter = collections.Counter()
    actors: set[str] = set()
    dates: list[str] = []
    prof_mention: collections.Counter = collections.Counter()
    prof_new: collections.Counter = collections.Counter()
    prof_seen: collections.Counter = collections.Counter()
    course_mention: collections.Counter = collections.Counter()
    candidate_total = 0

    for msg in _iter_messages(export):
        total += 1
        types[msg.get("type", "?")] += 1
        if msg.get("actor_id"):
            actors.add(str(msg["actor_id"]))
        if msg.get("date"):
            dates.append(str(msg["date"]))
        if msg.get("reply_to_message_id"):
            replies += 1
        if msg.get("type") != "message":
            continue
        text = (text_of(msg) or "").strip()
        if not text:
            continue
        with_text += 1
        total_chars += len(text)
        toks = normalize(text).split()
        tokset = set(toks)

        mentioned: set[str] = set()
        for idx, tok in enumerate(toks):
            # «می‌کنی» بعد از نرمال‌سازی می‌شود «می کنی» و نباید نام خانوادگی کنی شود.
            if tok == "کنی" and idx > 0 and toks[idx - 1] == "می":
                continue
            mentioned.update(surname_map.get(tok, ()))
        for name in mentioned:
            prof_mention[name] += 1

        candidates: set[str] = set()
        for tok in tokset:
            candidates.update(token_to_courses.get(tok, ()))
        for course in candidates:
            ctoks = course_tokens[course]
            if len(ctoks) == 1:
                if ctoks[0] in tokset:
                    course_mention[course] += 1
            elif sum(1 for t in ctoks if t in tokset) >= max(2, len(ctoks) - 1):
                course_mention[course] += 1

        if mentioned and fallback._is_opinion(text) and not fallback._is_question(text):
            candidate_total += 1
            target = prof_seen if normalize(text) in existing_norm else prof_new
            for name in mentioned:
                target[name] += 1

    return {
        "total_messages": total,
        "types": dict(types.most_common(10)),
        "with_text": with_text,
        "unique_actors": len(actors),
        "date_min": min(dates) if dates else None,
        "date_max": max(dates) if dates else None,
        "with_reply_to": replies,
        "total_text_chars": total_chars,
        "candidate_opinion_messages_mentioning_professor": candidate_total,
        "already_in_professors_txt_attributions": sum(prof_seen.values()),
        "new_opinion_attributions": sum(prof_new.values()),
        "professors_with_new_candidates": len(prof_new),
        "top_professors_by_mention": prof_mention.most_common(20),
        "top_courses_by_mention": course_mention.most_common(20),
        "top_new_by_professor": prof_new.most_common(15),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="پروفایل آماری اکسپورت چت (بدون افشای متن)")
    parser.add_argument("--export", required=True, help="مسیر result.json")
    parser.add_argument("--root", default=".", help="ریشه‌ی ریپو (courses.xlsx/professors.txt)")
    parser.add_argument("--out", default="", help="مسیر نوشتن گزارش JSON (پیش‌فرض: فقط stdout)")
    args = parser.parse_args()

    report = profile(Path(args.export), Path(args.root))
    rendered = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
