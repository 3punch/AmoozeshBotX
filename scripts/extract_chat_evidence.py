"""استخراج شواهد نامربی‌شده‌ی استادشناسی از اکسپورت چت — ورودی فاز دانش قطعی.

نسخه‌ی بندمحور (v3 — پس از audit نمونه‌ی v2): پیام به بند تقسیم می‌شود و شاهد
فقط وقتی قبول است که استاد **صریحاً در همان بند** نام برده شده باشد و قطبیت بند
معلوم باشد. انتساب inherited (بندِ بی‌نام ← استاد پیام) در audit تقریباً همیشه
اشتباه بود و حذف شد؛ بند چنداستادی مبهم هم کنار گذاشته می‌شود.
نام خانوادگی «کنی» فقط با نام کامل «کاظم کنی» شمرده می‌شود، چون «می‌کنی/کنیم»
فعل است نه نام (گارد قبلیِ «می کنی» کافی نبود: «تدریس کنی» هم رد می‌شد).

خروجی JSONL با: استاد، قطبیت عددی بند، جنبه‌ها + جنبه‌ی اصلی، نوع شاهد
(direct/hearsay)، متن بندِ ناشناس‌شده، و منبع (message_id/تاریخ/reply_to).
هیچ نام کاربری در خروجی نمی‌آید. خروجی خامِ دانشجویی است؛ مسیر پیش‌فرض data/
است که در .gitignore هست — تصمیم انتشار/ادغام با ایندکس دانش جدا و با
scripts/merge_evidence_into_knowledge.py گرفته می‌شود.

مصرف:
    python scripts/extract_chat_evidence.py --export /path/result.json --out data/evidence.jsonl
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import deep  # noqa: E402
import fallback  # noqa: E402
from knowledge.anonymize import anonymize_text, pseudonym  # noqa: E402
from knowledge.conversation import text_of  # noqa: E402
from retrieval import DataStore, is_link_spam, normalize  # noqa: E402
from scripts.profile_chat_export import _iter_messages  # noqa: E402

ASPECT_WORDS = {
    "exam": ("امتحان", "آزمون"),
    "grading": ("نمره", "تصحیح", "ارفاق"),
    "attendance": ("حضور", "غیاب", "حاضر"),
    "behavior": ("اخلاق", "بداخلاق", "خوش اخلاق", "برخورد", "عصبانی"),
    "teaching": ("تدریس", "توضیح", "درس میده", "درس می‌دهد", "کلاسش", "تسلط"),
    "resources": ("جزوه", "منبع", "کتاب"),
    "schedule": ("ساعت", "زمان کلاس", "تشکیل میشه", "تشکیل می‌شود"),
    "availability": ("مجازی", "آنلاین", "دسترسی", "غایب"),
    "other": ("تکلیف", "تمرین", "پروژه", "سختگیر", "سخت گیر"),
}
ASPECT_PRIORITY = (
    "exam",
    "grading",
    "attendance",
    "behavior",
    "teaching",
    "resources",
    "schedule",
    "availability",
    "other",
)
HEARSAY_MARKERS = ("شنیدم", "شنیده", "میگن", "می گن", "گفته", "ظاهرا", "ظاهراً")

# بند باید دست‌کم یک واژه‌ی ارزیابانه‌ی صریح داشته باشد؛ وگرنه خبر/رویداد است.
EVALUATIVE_WORDS = (
    "خوب",
    "بد",
    "عالی",
    "افتضاح",
    "سخت",
    "راحت",
    "رندوم",
    "منصف",
    "بی سواد",
    "راضی",
    "بهترین",
    "بدترین",
    "محترم",
    "مسئولیت",
    "اخلاق",
    "آرامش",
    "سلامتی",
    "تاس میندازه",
    "تاس میندازد",
    "روانی",
    "بی‌سواد",
    "خوبی",
)


def _aspects(norm: str) -> list[str]:
    toks = set(norm.split())
    found = [a for a, words in ASPECT_WORDS.items() if any(w in toks or w in norm for w in words)]
    # «حضوری» (امتحان حضوری) را با «حضور و غیاب» اشتباه نگیر: حضور فقط توکنی.
    if "حضوری" in toks and "حضور" not in toks and "غیاب" not in toks:
        found = [a for a in found if a != "attendance"]
    return [a for a in ASPECT_PRIORITY if a in found] or ["other"]


def _is_koni_verb_guard(name: str, norm: str, toks: list[str]) -> bool:
    """«می‌کنی» (فعل) نباید نام خانوادگی «کنی» شمرده شود مگر نام کامل آمده باشد."""
    if name != "کاظم کنی" or "کاظم کنی" in norm:
        return False
    return any(tok == "کنی" and i > 0 and toks[i - 1] == "می" for i, tok in enumerate(toks))


GENERIC_SURNAME_TOKENS = {"زاده", "پور", "شهری"}


def _explicit_owners(store, norm: str) -> set[str]:
    """استادهای صریحِ یک بند/پیام با نام‌یابی کامل ریپو + گاردهای audit-v3.

    deep._names_in_query دنباله‌ی واژگانی نام را چک می‌کند، ولی نام خانوادگی
    یکتا را با تک‌توکن هم می‌پذیرد؛ برای پسوندهای عام (زاده/پور/شهری) دو توکن
    آخر باید پشت‌سرهم آمده باشند («تقی زاده» استاد صفایی‌زاده نیست، «شهریه»
    استاد دهقانی کهنه‌شهری نیست). «منصف» صفتِ رایج است و «کم لطفی» اصطلاح است،
    نه نام استاد؛ هر دو فقط با نام کامل/نشانه‌ی کافی شمرده می‌شوند.
    """
    toks = norm.split()
    first_names = {
        normalize(p.name).split()[0] for p in store.professors if normalize(p.name).split()
    }
    owners: set[str] = set()
    for name in deep._names_in_query(store, norm):
        ntoks = normalize(name).split()
        if not ntoks:
            continue
        surname = ntoks[-1]
        # نام کوچکِ شخصِ دیگری چسبیده به همین فامیل («هادی یوسفی»، «احسان رسولی»)
        # یعنی شخص دیگری است، نه این استاد.
        if len(ntoks) >= 2 and any(
            tok == surname and i > 0 and toks[i - 1] in first_names and toks[i - 1] != ntoks[-2]
            for i, tok in enumerate(toks)
        ):
            continue
        if surname == "کنی" and "کاظم کنی" not in norm:
            continue
        if surname == "منصف" and "مرجان منصف" not in norm:
            continue
        if surname == "لطفی" and "کم لطفی" in norm and "حسین زاده" not in norm:
            continue
        if surname in GENERIC_SURNAME_TOKENS and len(ntoks) >= 2:
            pair = ntoks[-2:]
            if not any(toks[i : i + 2] == pair for i in range(len(toks) - 1)):
                continue
        owners.add(name)
    return owners


STRONG_NEGATIVE_WORDS = (
    "بد",
    "افتضاح",
    "سختگیر",
    "سخت گیر",
    "بی سواد",
    "رندوم",
    "برندار",
    "نمیگیر",
    "نمیده",
    "نمیدن",
    "نیست",
    "نبودن",
)


def polarity_label(clause: str, score: int) -> str:
    """برچسب قطبیت قابل‌اعتمادتر از امتیاز خام _sentiment.

    _sentiment در جمله‌های منفی («خوبی نی»، «ارفاق نمیده») واژه‌ی مثبت را
    می‌شمارد و علامت برعکس می‌دهد؛ اگر بند هم‌زمان نشانگر نفی داشت و امتیاز
    مثبت شد، یا منفیِ صریح است یا خنثی (abstain) — هرگز مثبت برچسب نمی‌خورد.
    """
    if score < 0:
        return "negative"
    if score == 0:
        return "neutral"
    if fallback.NEGATED_VALUE_RE.search(clause):
        norm = normalize(clause)
        return "negative" if any(w in norm for w in STRONG_NEGATIVE_WORDS) else "neutral"
    return "positive"


def _matched_course(norm_toks: set[str], course_tokens: dict[str, list[str]]) -> str | None:
    hits = [
        course
        for course, ctoks in course_tokens.items()
        if ctoks and all(t in norm_toks for t in ctoks)
    ]
    return hits[0] if len(hits) == 1 else None


def extract(export: Path, root: Path) -> list[dict]:
    store = DataStore(str(root))
    keys = fallback._name_keys(store)
    course_tokens: dict[str, list[str]] = {}
    if store.courses is not None:
        for course in {str(x).strip() for x in store.courses.get("نام درس", []) if str(x).strip()}:
            course_tokens[course] = normalize(course).split()

    seen: set[str] = set()
    rows: list[dict] = []

    for msg in _iter_messages(export):
        if msg.get("type") != "message":
            continue
        text = (text_of(msg) or "").strip()
        if len(text) < 30 or len(text) > 1500 or is_link_spam(text):
            continue
        msg_norm = normalize(text)
        if not (set(msg_norm.split()) & set(keys)):
            continue  # هیچ نام خانوادگیِ یکتایی در پیام نیست؛ deep بی‌فایده است.
        msg_owners = _explicit_owners(store, msg_norm)
        if not msg_owners:
            continue
        course = _matched_course(set(msg_norm.split()), course_tokens)

        for clause in fallback.CLAUSE_SPLIT.split(text):
            clause = clause.strip()
            if (
                len(clause) < 15
                or fallback._is_question(clause)
                or not fallback._is_opinion(clause)
            ):
                continue
            if clause.rstrip().endswith(":") or "=" in clause:
                continue  # بند ناقصِ مقدمه‌ی جمله‌ی بعد / فرمول شوخی، نه ادعای مستقل.
            if "بپرس" in clause and '"' in clause:
                continue  # قطعه‌ی نقل‌قول آموزشی («شما بپرس "استاد خوبیه"») نظر نویسنده نیست.
            norm_clause = normalize(clause)
            if "حذف شده" in norm_clause or "گیف" in norm_clause or "استیکر" in norm_clause:
                continue  # اقدام ثبت‌نامی/میم، نه ارزیابی استاد.
            if re.search(r"بهتر از|بدتر از|نسبت به|در مقابل|در برابر", norm_clause):
                continue  # مقایسه‌ای است؛ اگر استاد دیگر در store نباشد انتساب قطبیت گمراه است.
            if norm_clause.split()[:1] in (["کی"], ["چرا"], ["چه"]):
                continue  # پرسش بلاغی («کی جز رسولی خوبه») را به‌عنوان نظر مستقیم نگیر.
            score = fallback._sentiment(clause)
            if score == 0:
                continue
            norm = normalize(clause)
            owners = _explicit_owners(store, norm)
            if len(owners) != 1:
                continue  # فقط انتساب صریح؛ inherited در audit تقریباً همیشه غلط بود.
            professor, explicit = next(iter(owners)), True

            digest = hashlib.sha256(f"{professor}|{norm}".encode()).hexdigest()[:16]
            if digest in seen:
                continue
            seen.add(digest)
            aspects = _aspects(norm)
            rows.append(
                {
                    "professor": professor,
                    "polarity": score,
                    "polarity_label": polarity_label(clause, score),
                    "aspects": aspects,
                    "primary_aspect": aspects[0],
                    "evidence_type": "hearsay"
                    if any(w in norm for w in HEARSAY_MARKERS)
                    else "direct",
                    "explicit": explicit,
                    "course": course,
                    "text": anonymize_text(" ".join(clause.split()))[:500],
                    "source": {
                        "message_id": msg.get("id"),
                        "date": str(msg.get("date") or "")[:10],
                        "reply_to": msg.get("reply_to_message_id"),
                        "sender": pseudonym(str(msg.get("actor_id") or "")),
                    },
                }
            )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="استخراج شواهد نامربی‌شده از اکسپورت چت")
    parser.add_argument("--export", required=True, help="مسیر result.json")
    parser.add_argument("--root", default=".", help="ریشه‌ی ریپو (courses.xlsx/professors.txt)")
    parser.add_argument("--out", required=True, help="مسیر خروجی JSONL (مثل data/evidence.jsonl)")
    args = parser.parse_args()

    rows = extract(Path(args.export), Path(args.root))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    per_prof = collections.Counter(r["professor"] for r in rows)
    print(f"✅ {len(rows)} شاهد برای {len(per_prof)} استاد در {out}")
    for name, count in per_prof.most_common(15):
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
