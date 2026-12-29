from __future__ import annotations

import asyncio
from typing import Any

import EntekhabVahedBot as bot


def test_unexpected_analysis_exception_returns_error(monkeypatch: Any) -> None:
    def fail_analysis(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("temporary provider failure")

    monkeypatch.setattr(bot, "_analyze_serialized", fail_analysis)
    response = asyncio.run(bot.run_deep(store=None, query="test", provider="local", user_id=901))

    assert "موقتاً" in response
    assert "محدودیت" not in response
