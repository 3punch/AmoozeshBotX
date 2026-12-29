"""بنچمارک کوتاه مدل‌های Ollama روی پرسش‌های مجموعه‌ی طلایی."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import llm  # noqa: E402
from prompts import build_messages  # noqa: E402
from retrieval import DataStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="بنچمارک مدل‌های محلی")
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--report", default="reports/model-bench.md")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()

    with (ROOT / "eval" / "golden.json").open(encoding="utf-8") as handle:
        cases = json.load(handle)["items"][: max(1, args.limit)]
    store = DataStore(ROOT)
    original_model = llm.MODEL_NAME
    rows: list[dict] = []
    try:
        for model in args.models:
            llm.MODEL_NAME = model
            for case in cases:
                started = time.monotonic()
                row = {"model": model, "id": case["id"]}
                try:
                    context, _ = store.build_context(case["query"])
                    answer = llm.generate(build_messages(case["query"], context))
                    row.update(
                        ok=bool(answer.strip()), seconds=round(time.monotonic() - started, 2)
                    )
                except Exception as exc:
                    row.update(
                        ok=False, seconds=round(time.monotonic() - started, 2), error=str(exc)
                    )
                rows.append(row)
                print(
                    f"{model} | {case['id']} | {'OK' if row['ok'] else 'ERROR'} | {row['seconds']}s"
                )
    finally:
        llm.MODEL_NAME = original_model

    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# بنچمارک مدل‌های Ollama", ""]
    for row in rows:
        lines.append(
            f"- `{row['model']}` · `{row['id']}` · {row['seconds']} ثانیه · "
            f"{'موفق' if row['ok'] else 'ناموفق'}"
        )
        if row.get("error"):
            lines.append(f"  - {row['error']}")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if rows and all(row["ok"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
