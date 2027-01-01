#!/usr/bin/env python3
"""ادغام شواهد استخراج‌شده از چت (خروجی extract_chat_evidence) در claims.jsonl.

سیاست ایمنی: این ادعاها heuristic هستند ⇒ همیشه ``status=unverified`` و
``confidence=0.5``، و قطبیتِ آن‌ها در ایندکس **خنثی** می‌ماند (قطبیت خامی که
استخراج‌کننده داده فقط به‌عنوان متادیتای ``heuristic_polarity`` نگه داشته
می‌شود) تا خطای تفسیر قطبیت به دانشجوی کاربر نرسد. RAG این ادعاها را فقط
به‌عنوان fallback حداکثر دوتایی و با برچسب «تأییدنشده» برمی‌گرداند.

خروجی اتمیک است (temp + rename) و ایندکس با ``knowledge.claims.build_index``
بازسازی می‌شود.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from knowledge.claims import build_index, normalize_claim  # noqa: E402

EXPORT_NAME = "chat_cluster_2024_2026"


def load_claims(path: Path) -> list[dict]:
    claims: list[dict] = []
    if not path.is_file():
        return claims
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                claims.append(json.loads(line))
    return claims


def to_claim(row: dict) -> dict:
    claim_id = hashlib.sha1(  # noqa: S324 - شناسه‌ی کوتاه غیرامنیتی برای ادعا
        f"{row['source']['message_id']}|{row['professor']}|{row['primary_aspect']}|{normalize_claim(row['text'])}".encode()
    ).hexdigest()[:16]
    return {
        "claim_id": claim_id,
        "professor": row["professor"],
        "course": row.get("course"),
        "aspect": row["primary_aspect"],
        "claim": row["text"],
        # قطبیت heuristic قابل اعتماد نیست ⇒ در ایندکس خنثی (abstain).
        "polarity": "neutral",
        "heuristic_polarity": row.get("polarity_label", "neutral"),
        "evidence": row.get("evidence", "other"),
        "confidence": 0.5,
        "status": "unverified",
        "terms": [],
        "source": {
            "export": EXPORT_NAME,
            "message_id": row["source"]["message_id"],
            "date": row["source"]["date"],
        },
        "context_used": bool(row["source"].get("reply_to")),
    }


def merge(claims_path: Path, evidence_path: Path) -> tuple[list[dict], int]:
    claims = load_claims(claims_path)
    seen_ids = {c["claim_id"] for c in claims}
    seen_texts = {(c["professor"], normalize_claim(c["claim"])) for c in claims}
    added = 0
    with evidence_path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            claim = to_claim(row)
            key = (claim["professor"], normalize_claim(claim["claim"]))
            if claim["claim_id"] in seen_ids or key in seen_texts:
                continue
            seen_ids.add(claim["claim_id"])
            seen_texts.add(key)
            claims.append(claim)
            added += 1
    return claims, added


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--claims", type=Path, default=ROOT / "claims.jsonl")
    parser.add_argument("--index", type=Path, default=ROOT / "knowledge_index.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    claims, added = merge(args.claims, args.evidence)
    print(f"ادعای جدید: {added} (مجموع: {len(claims)})")
    if args.dry_run:
        return
    index = build_index(claims, teacher_model="heuristic-chat-extract", export_name=EXPORT_NAME)
    claims_tmp = args.claims.with_suffix(".jsonl.tmp")
    claims_tmp.write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in claims), encoding="utf-8"
    )
    claims_tmp.replace(args.claims)
    index_tmp = args.index.with_suffix(".json.tmp")
    index_tmp.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    index_tmp.replace(args.index)
    print(f"ایندکس بازسازی شد: {index['counts']}")


if __name__ == "__main__":
    main()
