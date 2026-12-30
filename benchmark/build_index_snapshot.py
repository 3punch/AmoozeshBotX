"""ساخت فهرست دانش از checkpoint بدون فراخوانی مدل (برای بنچمارک قبل/بعد)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge.claims import build_index


def main() -> None:
    checkpoint = ROOT / "claims_checkpoint.jsonl"
    claims = []
    for line in checkpoint.read_text(encoding="utf-8").splitlines():
        try:
            claims.extend(json.loads(line).get("claims", []))
        except ValueError:
            continue
    index = build_index(claims, "qwen3.5:4b", "result.json")
    out = ROOT / "benchmark" / "claim_index_snapshot.json"
    out.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{out} — {index['counts']}")


if __name__ == "__main__":
    main()
