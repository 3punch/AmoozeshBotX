"""اجرای دستی پرسش‌های مدل بدون نیاز به توکن یا اتصال به پیام‌رسان."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import deep  # noqa: E402
import fallback  # noqa: E402
import llm  # noqa: E402
from prompts import build_messages  # noqa: E402
from retrieval import DataStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="پرسش از داده‌ها یا مدل محلی هوش مصنوعی")
    parser.add_argument("question", nargs="+", help="متن پرسش")
    parser.add_argument("--deep", action="store_true", help="استفاده از تحلیل کامل مدل")
    parser.add_argument("--json", action="store_true", help="خروجی JSON")
    args = parser.parse_args()
    question = " ".join(args.question).strip()
    store = DataStore(ROOT)

    try:
        if args.deep:
            result = deep.analyze(store, question, provider="local")
            payload = {
                "ok": result.get("ok", False),
                "answer": result.get("text") or "",
                "error": result.get("reason") or "",
                "model": result.get("model") or llm.MODEL_NAME,
                "provider": "local",
            }
        else:
            facts = fallback.answer(store, question) or ""
            if facts:
                payload = {"ok": True, "answer": facts, "error": "", "model": "data"}
            else:
                context, _ = store.build_context(question)
                answer = llm.generate(build_messages(question, context))
                payload = {
                    "ok": True,
                    "answer": answer,
                    "error": "",
                    "model": llm.MODEL_NAME,
                    "provider": "local",
                }
    except Exception as exc:  # گزارش خطا برای workflowهای کیفیت مدل
        payload = {"ok": False, "answer": "", "error": str(exc), "model": llm.MODEL_NAME}

    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    elif payload.get("answer"):
        print(payload["answer"])
    else:
        print(payload.get("error") or "پاسخی ساخته نشد", file=sys.stderr)
        return 1
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
