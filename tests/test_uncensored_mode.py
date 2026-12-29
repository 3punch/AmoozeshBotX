from __future__ import annotations

import asyncio
from types import SimpleNamespace

import api_llm
import deep


def test_uncensored_local_mode_never_uses_cloud_fallback(monkeypatch) -> None:
    monkeypatch.setattr(deep, "UNCENSORED_LOCAL_ONLY", True)
    monkeypatch.setattr(api_llm, "enabled", lambda: True)
    monkeypatch.setattr(deep, "_local_ready", lambda: False)

    assert deep._uses_cloud("deep") is False
    assert deep._uses_cloud("local") is False
    assert deep._uses_cloud("api") is True


def test_legacy_deep_provider_can_still_use_cloud_fallback(monkeypatch) -> None:
    monkeypatch.setattr(deep, "UNCENSORED_LOCAL_ONLY", False)
    monkeypatch.setattr(api_llm, "enabled", lambda: True)
    monkeypatch.setattr(deep, "_local_ready", lambda: False)

    assert deep._uses_cloud("deep") is True


def test_startup_without_model_summary_never_touches_ollama(monkeypatch) -> None:
    """پیش‌فرض: پاسخ‌ها از داده ساخته می‌شوند؛ راه‌اندازی نباید سراغ Ollama برود."""
    import EntekhabVahedBot as bot
    import llm

    update_calls = []

    async def no_updates(**kwargs):
        update_calls.append(kwargs)
        return []

    app = SimpleNamespace(bot=SimpleNamespace(get_updates=no_updates))
    monkeypatch.setattr(bot, "MODEL_READY", False)
    monkeypatch.setattr(bot, "MODEL_SUMMARY", False)
    monkeypatch.setattr(bot, "RUN_DURATION_MINUTES", 0)

    def must_not_probe() -> bool:
        raise AssertionError("Ollama must not be probed when MODEL_SUMMARY is off")

    monkeypatch.setattr(llm, "server_reachable", must_not_probe)
    monkeypatch.setattr(api_llm, "enabled", lambda: True)

    asyncio.run(bot.on_startup(app))

    assert bot.MODEL_READY is False
    # offset منفی در بله صف قبلی را پاک می‌کند؛ خط مبنا باید بدون آن خوانده شود.
    assert update_calls and "offset" not in update_calls[0]


def test_startup_marks_model_unready_when_ollama_is_down(monkeypatch) -> None:
    """با MODEL_SUMMARY=1 و نبود Ollama، جمع‌بندی مدل غیرفعال می‌ماند؛ خطا نیست."""
    import EntekhabVahedBot as bot
    import llm

    app = SimpleNamespace(bot=SimpleNamespace(get_updates=lambda **kwargs: []))
    monkeypatch.setattr(bot, "MODEL_READY", False)
    monkeypatch.setattr(bot, "MODEL_SUMMARY", True)
    monkeypatch.setattr(bot, "RUN_DURATION_MINUTES", 0)
    monkeypatch.setattr(llm, "server_reachable", lambda: False)

    asyncio.run(bot.on_startup(app))

    assert bot.MODEL_READY is False
