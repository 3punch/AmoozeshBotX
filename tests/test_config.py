"""تست‌های واحد ماژول تنظیمات (config)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from amoozesh_bot.config import BotSettings, load_settings


def test_default_settings_load(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    settings = load_settings()
    assert isinstance(settings, BotSettings)
    assert settings.bale.token == "123:abc"
    assert settings.retrieval.max_context_chars == 4000


def test_missing_token_raises(monkeypatch):
    monkeypatch.delenv("BALE_BOT_TOKEN", raising=False)
    with pytest.raises(ValidationError):
        load_settings()


def test_default_model_is_fast_local(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("MODEL_NAME", raising=False)

    assert load_settings().llm.model_name == "gemma3:4b"


def test_llm_host_trailing_slash_stripped(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434/")
    settings = load_settings()
    assert settings.llm.ollama_host == "http://127.0.0.1:11434"


def test_blank_token_is_rejected(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "   ")
    with pytest.raises(ValidationError):
        load_settings()


def test_runtime_tuning_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("MAX_PROF_BLOCK_CHARS", "700")
    monkeypatch.setenv("AI_ANALYSIS", "0")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = load_settings()

    assert settings.retrieval.max_prof_block_chars == 700
    assert settings.runtime.ai_analysis is False
    assert settings.log_level == "DEBUG"


def test_ai_analysis_is_on_by_default(monkeypatch):
    """تحلیل خودکار با مدل پیش‌فرض روشن است؛ کاربر گزینه‌ای نمی‌بیند."""
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("AI_ANALYSIS", raising=False)

    assert load_settings().runtime.ai_analysis is True
