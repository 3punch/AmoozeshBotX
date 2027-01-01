"""ابزارهای ingest اکسپورت چت: پروفایل آماری و استخراج شواهد نامربی‌شده."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.extract_chat_evidence import _aspects, _is_koni_verb_guard, extract
from scripts.profile_chat_export import profile

ROOT = Path(__file__).resolve().parent.parent


def _export(tmp_path: Path, messages: list[dict]) -> Path:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"messages": messages}, ensure_ascii=False), encoding="utf-8")
    return path


def _msg(mid: int, text: str, actor: str = "user1") -> dict:
    return {
        "id": mid,
        "type": "message",
        "date": "2026-01-10T12:00:00",
        "actor_id": actor,
        "actor": "دانشجو",
        "text": text,
        "text_entities": [],
    }


def test_profile_counts_without_leaking_text(tmp_path) -> None:
    path = _export(
        tmp_path,
        [
            _msg(1, "غلامیان خیلی خوب درس میده و نمره‌دهی منصفانه‌ای داره"),
            _msg(2, "سلام به همه", actor="user2"),
            {"id": 3, "type": "service", "date": "2026-01-01T00:00:00", "text": ""},
        ],
    )
    report = profile(path, ROOT)
    assert report["total_messages"] == 3
    assert report["with_text"] == 2
    assert report["unique_actors"] == 2
    assert report["date_min"].startswith("2026-01-01")
    assert "محمد غلامیان" in dict(report["top_professors_by_mention"])


def test_extract_keeps_opinions_and_anonymizes(tmp_path) -> None:
    path = _export(
        tmp_path,
        [
            _msg(
                1,
                "غلامیان خیلی خوب درس میده و نمره‌دهی منصفانه‌ای داره، امتحانش هم از جزوه است",
            ),
            _msg(2, "غلامیان چطور نمره میده؟"),  # سؤال ⇒ حذف
            _msg(
                3,
                "رسولی خیلی سختگیره و اصلا نمره نمیده ali@example.com شماره من 09123456789",
                actor="user9",
            ),
        ],
    )
    rows = extract(path, ROOT)
    by_prof = {r["professor"]: r for r in rows}
    assert "محمد غلامیان" in by_prof
    assert by_prof["محمد غلامیان"]["polarity"] > 0
    assert "grading" in by_prof["محمد غلامیان"]["aspects"]
    assert "محمد رسولی" in by_prof or "حمید رسولی" in by_prof
    joined = " ".join(r["text"] for r in rows)
    assert "ali@example.com" not in joined
    assert "09123456789" not in joined
    assert all(r["source"]["sender"].startswith("user_") for r in rows)


def test_koni_verb_guard() -> None:
    norm_mi = "هر کاری می کنی قبول نمیشی"
    assert _is_koni_verb_guard("کاظم کنی", norm_mi, norm_mi.split()) is True
    norm_name = "دکتر کنی خیلی خوب درس میده"
    assert _is_koni_verb_guard("کاظم کنی", norm_name, norm_name.split()) is False
    norm_full = "کاظم کنی هر کاری می کنی قبول نمیشی"
    assert _is_koni_verb_guard("کاظم کنی", norm_full, norm_full.split()) is False
    assert _aspects("نمره و حضور و غیاب مهم است") == ["grading", "attendance"]
